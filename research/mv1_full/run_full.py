"""Offline, append-only, resumable MV1 replay. Shards are zero based. No game imports."""
import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "mv1_survey"
sys.path[:0] = [str(HERE), str(OLD)]
import survey

CORPUS_SHA = "2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5"
SKIP = {("D", "X"), ("Q", "T"), ("Q", "X"), ("T", "X")}
SPECIAL = {("C","D"), ("C","Q"), ("C","T"), ("O","Q"), ("O","T"),
           ("L","M"), ("M","X"), ("N","X"), ("M","N"), ("U","W")}
RETRYABLE = {"stalled", "timeout"}
STATUSES = RETRYABLE | {"solved", "inconsistent", "invalid-moves", "invalid-actions",
                        "unsafe", "accounting-error", "invalid-record", "layout-mismatch",
                        "unsupported", "engine-error"}
COUNTS = ("flags", "reveals", "calls")

@dataclass(frozen=True)
class Record:
    id: str
    pair: tuple
    size: int
    total: int
    raw: str
    digest: str

def inventory(shard, shards, path=survey.CORPUS):
    """Only target rows count toward the modulo. Never sort/partition by difficulty."""
    seen, pairs, records = set(), set(), []
    checksum = hashlib.sha256()
    with path.open("rb") as f:
        for line in f:
            checksum.update(line)
            body = line.rstrip(b"\r\n")
            fields = body.split(b"\t")
            pid = fields[0].decode("utf8")
            tags = re.findall(r"\[([^\]]+)\]", pid)
            pair = tuple(t for t in tags if not t.startswith("@"))
            if len(pair) != 2 or pair in SKIP:
                continue
            m = survey.ID.fullmatch(pid)
            if (not m or tags not in (list(pair), [*pair, "@c"]) or len(fields) != 3
                    or m[2] != m[3] or int(m[2]) not in (5, 6, 7, 8) or pid in seen):
                raise ValueError("invalid inventory entry")
            if len(seen) % shards == shard:
                records.append(Record(pid, pair, int(m[2]), int(m[4]), fields[1].decode("ascii"),
                                      hashlib.sha256(body).hexdigest()))
            seen.add(pid)
            pairs.add(pair)
    if checksum.hexdigest() != CORPUS_SHA or (len(seen), len(pairs)) != (118098, 150):
        raise ValueError("wrong offline corpus")
    return records

def label(pair, optimized):
    if pair in SPECIAL:
        return "full_special.replay_special" if optimized else "special.replay(cuts=True)"
    if optimized:
        return "fast_global_v2.Engine" if pair[0] in ("C", "O", "S") else "fast_local.Engine"
    return "retry_cuts.CutEngine" if pair[0] in ("C", "O") else "survey.PublicSolver"

def backend(optimized):
    import z3
    import clues, layout_local, layout_global, special, retry_cuts
    if special.PAIRS != SPECIAL:
        raise ValueError("special pair inventory changed")
    if optimized:
        import fast_local, fast_global_v2, full_special
        local, glob, spec = fast_local.Engine, fast_global_v2.Engine, full_special.replay_special
    def run(r, budget, board_budget):
        args = (r.pair, r.size, (r.id, r.raw, r.total), budget, board_budget)
        if r.pair in SPECIAL:
            return spec(*args) if optimized else special.replay(*args, cuts=True)
        if optimized:
            engine = glob if r.pair[0] in ("C", "O", "S") else local
        else:
            engine = retry_cuts.CutEngine if r.pair[0] in ("C", "O") else survey.PublicSolver
        return survey.replay(*args, engine_class=engine)
    modules = [survey, clues, layout_local, layout_global, special, retry_cuts]
    if optimized:
        modules += [fast_local, fast_global_v2, full_special]
    files = [Path(m.__file__) for m in modules] + [Path(__file__)]
    # Bind native implementation and binary as well as every Python engine/referee.
    if optimized:
        files.extend(HERE / name for name in ("fast_global_build.ps1", "fastcore_build.ps1"))
        suffix = ".dll" if os.name == "nt" else ".so"
        for stem in ("fastcore", "fast_global_native"):
            files.extend([HERE / (stem + ".c"), HERE / (stem + suffix)])
    hashes = {p.resolve().relative_to(HERE.parents[1]).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in files}
    return run, {"sources": hashes, "python": sys.version, "z3": z3.get_full_version()}

def base(r, cfg):
    return dict(id=r.id, pair=list(r.pair), size=r.size, total=r.total, record_sha256=r.digest,
                engine=label(r.pair, cfg["optimized"]), budget=cfg["budget"], board_budget=cfg["board_budget"])

def result(r, cfg, run):
    row = base(r, cfg)
    start = time.monotonic()
    try:
        out = run(r, row["budget"], row["board_budget"])
        status = out["status"]
        if (status not in STATUSES or any(out[k] != row[k] for k in ("id", "pair", "size"))
                or any(type(out[k]) is not int or out[k] < 0 for k in COUNTS)):
            raise ValueError("invalid replay result")
        # Counters, not moves, cross from the referee into the persistent result.
        row.update({k: out[k] for k in COUNTS})
        if status == "solved" and (row["flags"] != r.raw.count("f") or
                row["reveals"] != sum(c.islower() and c != "f" for c in r.raw)):
            status = "accounting-error"
    except Exception:
        # Never serialize private exception text, locals, payload, tokens or coordinates.
        status = "engine-error"
        row.update(flags=0, reveals=0, calls=0)
    return dict(row, status=status, seconds=round(time.monotonic()-start, 6))

def encode(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n").encode()

def syncdir(path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

@contextmanager
def locked(path):
    """OS ownership disappears on process death; never remove or steal the lock file."""
    with path.open("a+b") as f:
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("shard already locked") from None
        yield

def manifest(folder, cfg):
    """Atomic first publisher wins even across concurrent *different* shards."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "config.json"
    if not path.exists():
        if any(folder.glob("*.jsonl")) and not path.exists():
            raise ValueError("unmanaged ledger; refusing to adopt")
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(encode(cfg)); f.flush(); os.fsync(f.fileno())
            except BaseException:
                f.close(); tmp.unlink(); raise
        try:
            os.link(tmp, path)
            syncdir(folder)
        except FileExistsError:
            pass
        finally:
            tmp.unlink()
    if path.read_bytes() != encode(cfg):
        raise ValueError("ledger configuration mismatch: use the original command or a new directory")

def valid_row(row, rec, cfg):
    expected = base(rec, cfg)
    return (isinstance(row, dict) and row.keys() == (expected.keys() | set(COUNTS) | {"status", "seconds"})
            and all(row[k] == v and type(row[k]) is type(v) for k,v in expected.items())
            and type(row["status"]) is str and row["status"] in STATUSES
            and all(type(row[k]) is int and row[k] >= 0 for k in COUNTS)
            and type(row["seconds"]) in (int,float) and math.isfinite(row["seconds"]) and row["seconds"] >= 0
            and (row["status"] != "solved" or (row["flags"] == rec.raw.count("f") and
                row["reveals"] == sum(c.islower() and c != "f" for c in rec.raw))))

def checkpoint(f, plan, cfg, writable):
    """A newline commits an attempt. Repair only a torn tail; reject committed corruption."""
    f.seek(0)
    statuses = []
    for line in iter(f.readline, b""):
        idx = len(statuses)
        if not line.endswith(b"\n"):
            if not writable:
                raise ValueError("incomplete first pass: resume it first")
            f.truncate(f.tell()-len(line)); f.flush(); os.fsync(f.fileno())
            break
        try:
            valid = idx < len(plan) and valid_row(row := json.loads(line), plan[idx], cfg)
        except (ValueError, KeyError, TypeError, OverflowError):
            valid = False
        if not valid:
            raise ValueError(f"inconsistent ledger at record {idx+1}; refusing to append")
        statuses.append(row["status"])
    f.seek(0, 2)
    return statuses

def execute(plan, shard, shards, ledgers, budget, board_budget, retry, optimized, run, provenance):
    filename = f"shard-{shards}-{shard}.jsonl"
    cfg = dict(format=1, corpus=CORPUS_SHA, partition="target-source-order-modulo-v1", shards=shards,
               budget=budget, board_budget=board_budget, optimized=optimized, provenance=provenance)
    if retry:
        first = ledgers / "first"
        original = json.loads((first / "config.json").read_bytes())
        if any(original.get(k) != cfg[k] for k in ("format", "corpus", "partition", "shards")):
            raise ValueError("incompatible first-pass manifest")
        with (first / filename).open("rb") as f:
            statuses = checkpoint(f, plan, original, False)
        if len(statuses) != len(plan):
            raise ValueError("first shard incomplete; finish it before retry")
        plan = [r for r, status in zip(plan, statuses) if status in RETRYABLE]
        cfg["first_manifest_sha256"] = hashlib.sha256(encode(original)).hexdigest()
    folder = ledgers / ("retry" if retry else "first")
    manifest(folder, cfg)
    with locked(folder / (filename + ".lock")):
        with (folder / filename).open("a+b") as f:
            syncdir(folder)
            statuses = checkpoint(f, plan, cfg, True)
            tally = Counter(statuses)
            for r in plan[len(statuses):]:
                row = result(r, cfg, run)
                f.write(encode(row)); f.flush(); os.fsync(f.fileno())
                tally[row["status"]] += 1
    return dict(tally)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--shard", type=int, required=True, help="zero-based shard number")
    p.add_argument("--shards", type=int, required=True)
    p.add_argument("--ledgers", type=Path, required=True)
    p.add_argument("--budget", type=float, default=2.0)
    p.add_argument("--board-budget", type=float, default=12.0)
    p.add_argument("--retry", action="store_true")
    p.add_argument("--optimized", action="store_true", help="require all three optimized backends")
    a = p.parse_args()
    if not 0 <= a.shard < a.shards or not all(math.isfinite(b) and b>0 for b in (a.budget,a.board_budget)):
        p.error("invalid shard or time limit")
    plan = inventory(a.shard, a.shards)
    run, provenance = backend(a.optimized)
    counts = execute(plan, a.shard, a.shards, a.ledgers, a.budget, a.board_budget,
                     a.retry, a.optimized, run, provenance)
    print(json.dumps(counts, sort_keys=True), flush=True)

if __name__ == "__main__":
    main()
