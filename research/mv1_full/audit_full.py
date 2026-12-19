"""Independent offline reconciliation. Never loads a solver, replay driver or historical ledger.

Exit 0 = passed (or valid progress with --partial); 1 = valid but incomplete/failed;
2 = malformed inputs. Run against a quiescent ledger directory, not during a write.
"""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from typing import NamedTuple

CORPUS = Path(__file__).resolve().parents[2] / "game_data/mv1/puzzle/all_puzzles_dedup.txt"
CORPUS_SHA = "2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5"
EXCLUDED = {("D", "X"), ("Q", "T"), ("Q", "X"), ("T", "X")}
SIZES = (5, 6, 7, 8)
TARGET = re.compile(rb"\[([^\]]+)\]\[([^\]]+)\](?:\[@c\])?([5-8])x([5-8])-([0-9]+)-[A-Za-z0-9]+")
RETRYABLE = {"timeout", "stalled"}
HARD = {"unsafe", "accounting-error", "inconsistent", "invalid-actions", "invalid-moves",
        "invalid-record", "layout-mismatch", "unsupported", "engine-error"}
STATUSES = HARD | RETRYABLE | {"solved"}


class Error(ValueError):
    """Diagnostics never include cell contents or untrusted JSON values."""


class Spec(NamedTuple):
    pair: tuple
    size: int
    total: int
    flags: int
    reveals: int
    digest: str


class Run(NamedTuple):
    status: str
    flags: int
    reveals: int
    calls: int
    seconds: float


def inventory(path=CORPUS):
    ids, groups = {}, defaultdict(set)
    excluded, whole = Counter(), sha256()
    with path.open("rb") as stream:
        for n, raw_line in enumerate(stream, 1):
            whole.update(raw_line)   # the pinned file hash INCLUDES original line endings
            record = raw_line.removesuffix(b"\n").removesuffix(b"\r")
            pid, _, _rest = record.partition(b"\t")
            tags = [tag for tag in re.findall(rb"\[([^\]]+)\]", pid) if not tag.startswith(b"@")]
            if len(tags) != 2:
                continue  # file header, single rules and non-pair entries
            m = TARGET.fullmatch(pid)
            if not m or m[3] != m[4] or list(m.groups()[:2]) != tags:
                raise Error(f"source line {n}: malformed two-rule ID")
            pair = (m[1].decode("ascii"), m[2].decode("ascii"))
            if pair in EXCLUDED:
                excluded[pair] += 1
                continue
            fields = record.split(b"\t")
            size, total = int(m[3]), int(m[5])
            if len(fields) != 3:
                raise Error(f"source line {n}: expected three fields")
            cells = fields[1]
            if len(cells) != size * size or not cells.isalpha() or cells.upper().count(b"F") != total:
                raise Error(f"source line {n}: invalid size, cell encoding or mine total")
            key = pid.decode("ascii")
            if key in ids:
                raise Error(f"source line {n}: duplicate target ID")
            flags = cells.count(b"f")
            reveals = sum(97 <= x <= 122 for x in cells) - flags
            ids[key] = Spec(pair, size, total, flags, reveals, sha256(record).hexdigest())
            groups[pair].add(size)
    if whole.hexdigest() != CORPUS_SHA:
        raise Error("unexpected raw source SHA-256")
    if (len(ids) != 118098 or len(groups) != 150 or set(excluded) != EXCLUDED
            or sum(excluded.values()) != 3200 or any(s != set(SIZES) for s in groups.values())):
        raise Error("unexpected source population")
    return ids


def unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise Error("duplicate JSON key")
        result[key] = value
    return result


def reject_constant(_):
    raise Error("non-finite JSON number")


def parse_run(row, ids):
    required = "id pair size total status flags reveals calls seconds budget board_budget record_sha256 engine".split()
    if not isinstance(row, dict) or not all(k in row for k in required):
        raise Error("missing required fields or not a JSON object")
    key = row["id"]
    if not isinstance(key, str) or key not in ids:
        raise Error("ID outside target population")
    spec = ids[key]
    for k in ("size", "total", "flags", "reveals", "calls"):
        if type(row[k]) is not int or row[k] < 0:
            raise Error(f"invalid unsigned integer: {k}")
    for k in ("seconds", "budget", "board_budget"):
        v = row[k]
        if type(v) not in (int, float) or v < 0 or (v == 0 and k != "seconds"):
            raise Error(f"invalid duration: {k}")
        try:
            if not math.isfinite(v):
                raise Error(f"non-finite duration: {k}")
        except OverflowError:
            raise Error(f"duration out of range: {k}") from None
    if (row["pair"] != list(spec.pair) or row["size"] != spec.size or row["total"] != spec.total
            or row["record_sha256"] != spec.digest):
        raise Error("source metadata or record SHA-256 mismatch")
    if not isinstance(row["engine"], str) or not row["engine"].strip():
        raise Error("missing engine label")
    status, f, r, c = (row[k] for k in ("status", "flags", "reveals", "calls"))
    if not isinstance(status, str) or status not in STATUSES:
        raise Error("unknown status")
    if f > spec.flags or r > spec.reveals or (status == "solved" and (f, r) != (spec.flags, spec.reveals)):
        raise Error("action counts incompatible with source or solved claim")
    if (f + r > 0 and c == 0) or c > f + r + int(status != "solved"):
        raise Error("call count incompatible with action count")
    return key, Run(status, f, r, c, row["seconds"])


SPECIAL = {("C", "D"), ("C", "Q"), ("C", "T"), ("O", "Q"), ("O", "T"),
           ("L", "M"), ("M", "X"), ("N", "X"), ("M", "N"), ("U", "W")}


RETRY_DUAL_LAYOUT = {("C", "D"), ("C", "Q"), ("C", "T"), ("O", "Q"), ("O", "T")}
RETRY_SOURCES = {"retry_native.py", "special_retry_native.py", "global_retry.py", "local_retry_z3.py"}
RETRY_LOCAL = {"A", "B", "D", "D'", "H", "Q", "T", "T'"}


def expected_engine(pair, optimized, version=1):
    if version == 2:
        if pair in RETRY_DUAL_LAYOUT:
            return "special_retry_native.replay_special"
        if pair not in SPECIAL and pair[0] in {"C", "O", "S"}:
            return "global_retry.Engine"
        if pair not in SPECIAL and pair[0] in RETRY_LOCAL:
            return "local_retry_z3.Engine"
    if pair in SPECIAL:
        return "full_special.replay_special" if optimized else "special.replay(cuts=True)"
    if optimized:
        return "fast_global_v2.Engine" if pair[0] in {"C", "O", "S"} else "fast_local.Engine"
    return "retry_cuts.CutEngine" if pair[0] in {"C", "O"} else "survey.PublicSolver"


def check_config(raw, stage, first_cfg, first_digest):
    try:
        cfg = json.loads(raw.decode("utf8"), object_pairs_hook=unique_keys, parse_constant=reject_constant)
        encoded = (json.dumps(cfg, sort_keys=True, ensure_ascii=True, allow_nan=False,
                              separators=(",", ":")) + "\n").encode("ascii")
    except (ValueError, RecursionError):
        raise Error("invalid configuration JSON") from None
    keys = {"format", "corpus", "partition", "shards", "budget", "board_budget", "optimized", "provenance"}
    if stage == "retry":
        keys.add("first_manifest_sha256")
    if (not isinstance(cfg, dict) or set(cfg) != keys or encoded != raw
            or type(cfg["format"]) is not int or cfg["format"] not in ((1, 2) if stage == "retry" else (1,))
            or cfg["corpus"] != CORPUS_SHA
            or cfg["partition"] != "target-source-order-modulo-v1" or type(cfg["optimized"]) is not bool
            or type(cfg["shards"]) is not int or cfg["shards"] < 1):
        raise Error("configuration schema, canonical encoding or inventory mismatch")
    for k in ("budget", "board_budget"):
        if type(cfg[k]) is not float or not math.isfinite(cfg[k]) or cfg[k] <= 0:
            raise Error(f"invalid configuration {k}")
    p = cfg["provenance"]
    if (not isinstance(p, dict) or set(p) != {"python", "z3", "sources"}
            or any(not isinstance(p[k], str) or not p[k].strip() for k in ("python", "z3"))
            or not isinstance(p["sources"], dict) or not p["sources"]
            or any(not re.fullmatch(r"research/[A-Za-z0-9_]+/[A-Za-z0-9_]+[.](?:py|c|dll|so|ps1)", k)
                   or not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v)
                   for k, v in p["sources"].items())):
        raise Error("invalid configuration provenance")
    required_sources = {"research/mv1_survey/" + name + ".py" for name in
                        ("clues", "layout_global", "layout_local", "special", "survey", "retry_cuts")}
    required_sources.add("research/mv1_full/run_full.py")
    if cfg["optimized"]:
        required_sources.update("research/mv1_full/" + name for name in ("fast_local.py", "fast_global_v2.py",
                                "fast_global_native.c", "full_special.py", "fastcore.c",
                                "fast_global_build.ps1", "fastcore_build.ps1"))
        suffix = ".so" if "research/mv1_full/fastcore.so" in p["sources"] else ".dll"
        required_sources.update("research/mv1_full/" + stem + suffix for stem in ("fastcore", "fast_global_native"))
    if cfg["format"] == 2:
        if not (cfg["optimized"] and first_cfg and first_cfg["optimized"]):
            raise Error("native retry requires an optimized first and retry stage")
        frozen = first_cfg["provenance"]
        if (any(p[k] != frozen[k] for k in ("python", "z3"))
                or any(p["sources"].get(k) != digest for k, digest in frozen["sources"].items())):
            raise Error("native retry changed frozen first-pass provenance")
        required_sources.update("research/mv1_full/" + name for name in RETRY_SOURCES)
    if required_sources != p["sources"].keys():
        raise Error("unexpected configuration source provenance set")
    if stage == "retry" and (not first_cfg or first_digest is None or cfg["shards"] != first_cfg["shards"]
                             or cfg["first_manifest_sha256"] != first_digest):
        raise Error("retry configuration is not bound to the first manifest")
    return cfg


def read_ledgers(base, ids):
    if not base.is_dir():
        raise Error("ledger directory does not exist")
    stages, hashes, configs = {}, {}, {}
    source_order = list(ids)
    for stage in ("first", "retry"):
        runs = stages[stage] = {}
        folder = base / stage
        if folder.exists() and not folder.is_dir():
            raise Error(f"{stage} is not a directory")
        paths = sorted(folder.glob("*.jsonl"))
        config_path = folder / "config.json"
        config_key = f"{stage}/config.json"
        raw = config_path.read_bytes() if config_path.exists() else None
        if raw is not None:
            hashes[config_key] = sha256(raw).hexdigest()
        for path in paths:
            digest = sha256()
            with path.open("rb") as stream:
                for n, line in enumerate(stream, 1):
                    digest.update(line)
                    try:
                        if not line.endswith(b"\n"):
                            raise Error("uncommitted JSONL tail: missing final newline")
                        if n == 1:
                            if raw is None:
                                raise Error("missing stage config.json")
                            if stage not in configs:
                                configs[stage] = check_config(raw, stage, configs.get("first"),
                                                              hashes.get("first/config.json"))
                            cfg = configs[stage]
                            m = re.fullmatch(r"shard-([1-9][0-9]*)-(0|[1-9][0-9]*)[.]jsonl", path.name)
                            if not m or int(m[1]) != cfg["shards"] or int(m[2]) >= cfg["shards"]:
                                raise Error("invalid shard filename or modulus")
                            plan = source_order[int(m[2])::cfg["shards"]]
                            if stage == "retry":
                                if not all(k in stages["first"] for k in plan):
                                    raise Error("incomplete first shard before retry")
                                plan = [k for k in plan if stages["first"][k].status in RETRYABLE]
                        row = json.loads(line.decode("utf8"), object_pairs_hook=unique_keys, parse_constant=reject_constant)
                        key, run = parse_run(row, ids)
                        if key in runs:
                            raise Error("duplicate attempt in the same stage")
                        if stage == "retry" and (key not in stages["first"] or stages["first"][key].status not in RETRYABLE):
                            raise Error("retry requires first-pass timeout or stalled; failures cannot be erased")
                        if n > len(plan) or key != plan[n-1]:
                            raise Error("row outside expected shard or source-order prefix")
                        if (row["engine"] != expected_engine(ids[key].pair, cfg["optimized"], cfg["format"]) or any(
                                type(row[k]) is not type(cfg[k]) or row[k] != cfg[k] for k in ("budget", "board_budget"))):
                            raise Error("engine or budgets do not match stage configuration")
                        runs[key] = run
                    except (ValueError, RecursionError) as exc:
                        why = str(exc) if isinstance(exc, Error) else "invalid UTF-8 or JSON"
                        raise Error(f"{stage}/{path.name}:{n}: {why}") from None
            hashes[f"{stage}/{path.name}"] = digest.hexdigest()
    return stages["first"], stages["retry"], hashes, configs


def stats(ids, first, retry):
    stages = {k: Counter() for k in ("first", "retry", "final")}
    moves = {k: Counter(flags=0, reveals=0, calls=0) for k in stages}
    for key in ids:
        if key not in first:
            continue
        f, r = first[key], retry.get(key)
        for stage, run in (("first", f), ("retry", r), ("final", r or f)):
            if run is None:
                continue
            stages[stage][run.status] += 1
            for k in moves[stage]:
                moves[stage][k] += getattr(run, k)
    attempted = sum(stages["first"].values())
    solved = stages["final"]["solved"]
    missing = len(ids) - attempted
    return dict(expected=len(ids), attempted=attempted, not_run=missing, solved=solved,
                failed=attempted-solved, retested=sum(stages["retry"].values()),
                hard_failures=sum(stages["final"][s] for s in HARD),
                unsafe_attempts=stages["first"]["unsafe"] + stages["retry"]["unsafe"],
                coverage_complete=(missing == 0), passed=(missing == 0 and solved == len(ids)),
                statuses=stages, actions=moves)


def summarize(ids, first, retry):
    by = defaultdict(lambda: defaultdict(list))
    for key, spec in ids.items():
        by[spec.pair][spec.size].append(key)
    pairs = []
    for pair, buckets in sorted(by.items()):
        group = stats([key for b in buckets.values() for key in b], first, retry)
        group["pair"] = list(pair)
        group["sizes"] = {str(w): stats(keys, first, retry) for w, keys in sorted(buckets.items())}
        pairs.append(group)
    return dict(schema_version=1, corpus_sha256=CORPUS_SHA, excluded_pairs=sorted(EXCLUDED),
                expected_pairs=len(by), passed_pairs=sum(p["passed"] for p in pairs),
                **stats(ids, first, retry), pairs=pairs)


def csv_rows(report):
    for g in report["pairs"]:
        row = dict(规则一=g["pair"][0], 规则二=g["pair"][1], 全库=g["expected"],
                   初考=g["attempted"], 初考通过=g["statuses"]["first"].get("solved", 0),
                   复考=g["retested"], 复考通过=g["statuses"]["retry"].get("solved", 0),
                   最终通过=g["solved"], 已跑未过=g["failed"], 尚未跑=g["not_run"],
                   不安全尝试=g["unsafe_attempts"], 严重失败题=g["hard_failures"],
                   有效末次标雷=g["actions"]["final"]["flags"], 有效末次翻格=g["actions"]["final"]["reveals"])
        for w, s in g["sizes"].items():
            for label, value in (("库存", s["expected"]), ("初考", s["attempted"]),
                    ("初考通过", s["statuses"]["first"].get("solved", 0)), ("复考", s["retested"]),
                    ("复考通过", s["statuses"]["retry"].get("solved", 0)), ("最终通过", s["solved"]),
                    ("已跑未过", s["failed"]), ("尚未跑", s["not_run"])):
                row[f"{w}×{w}{label}"] = value
        yield row


def atomic_text(path, encoding, writer):
    with NamedTemporaryFile(mode="w", encoding=encoding, newline="", dir=path.parent,
                           delete=False) as tmp:
        try:
            writer(tmp)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)


def publish(report, out):
    out.mkdir(parents=True, exist_ok=True)
    rows = list(csv_rows(report))
    def matrix(fp):
        writer = csv.DictWriter(fp, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    atomic_text(out / "matrix.csv", "utf-8-sig", matrix)
    atomic_text(out / "summary.json", "utf-8", lambda fp: json.dump(
        report, fp, ensure_ascii=False, indent=2, allow_nan=False))


def verify_current_sources(configs, repo=None):
    """Compare the declared source digests to raw bytes, after validating the closed path sets."""
    repo = Path(__file__).resolve().parents[2] if repo is None else repo
    actual = {}
    for stage, cfg in configs.items():
        for name, expected in cfg["provenance"]["sources"].items():
            if name not in actual:
                actual[name] = sha256((repo / name).read_bytes()).hexdigest()
            if actual[name] != expected:
                raise Error(f"{stage}: current frozen source SHA-256 mismatch: {name}")
    return dict(sorted(actual.items()))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ledgers", type=Path, required=True, help="directory containing first/ and retry/")
    p.add_argument("--output", type=Path, required=True, help="directory for matrix.csv and summary.json")
    p.add_argument("--partial", action="store_true", help="valid partial results return 0; never waives row checks")
    args = p.parse_args(argv)
    try:
        ids = inventory()
        first, retry, hashes, configs = read_ledgers(args.ledgers, ids)
        current_sources = verify_current_sources(configs)
        report = summarize(ids, first, retry)
        report["verified_source_sha256"] = current_sources
        report["input_sha256"] = hashes
        report["stage_configs"] = configs
        report["partial_mode"] = args.partial
        publish(report, args.output)
    except (Error, OSError) as exc:
        print(f"audit error: {exc}", file=sys.stderr)
        return 2
    print("expected={expected} solved={solved} failed={failed} not_run={not_run} passed={passed}".format(**report))
    return 0 if report["passed"] or args.partial else 1


if __name__ == "__main__":
    sys.exit(main())