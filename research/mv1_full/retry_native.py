"""Single native second attempt, only for timeout/stalled in a finished first shard."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
import math
import os
import time
from pathlib import Path

import run_full as d

LAYOUT_PAIRS = frozenset({("C", "D"), ("C", "Q"), ("C", "T"), ("O", "Q"), ("O", "T")})

LOCAL = frozenset({"A", "B", "D", "D'", "H", "Q", "T", "T'"})

def label(pair):
    if pair in LAYOUT_PAIRS:
        return "special_retry_native.replay_special"
    if pair not in d.SPECIAL and pair[0] in ("C", "O", "S"):
        return "global_retry.Engine"
    if pair in d.SPECIAL:
        return d.label(pair, True)
    if pair[0] in LOCAL:
        return "local_retry_z3.Engine"
    raise ValueError("unrecognized ordinary layout")

def backend():
    old_run, frozen = d.backend(True)
    import global_retry
    import special_retry_native
    import local_retry_z3
    if LAYOUT_PAIRS != special_retry_native.PAIRS:
        raise ValueError("unexpected special retry families")
    def run(r, budget, board_budget):
        args = (r.pair, r.size, (r.id, r.raw, r.total), budget, board_budget)
        if r.pair in LAYOUT_PAIRS:
            return special_retry_native.replay_special(*args)
        if r.pair not in d.SPECIAL and r.pair[0] in ("C", "O", "S"):
            return d.survey.replay(*args, engine_class=global_retry.Engine)
        if r.pair in d.SPECIAL:
            return old_run(r, budget, board_budget)
        if r.pair[0] in LOCAL:
            return d.survey.replay(*args, engine_class=local_retry_z3.Engine)
        raise ValueError("unrecognized ordinary layout")
    paths = [Path(__file__), Path(global_retry.__file__), Path(special_retry_native.__file__),
             Path(local_retry_z3.__file__)]
    sources = {**frozen["sources"], **{p.resolve().relative_to(d.HERE.parents[1]).as_posix():
                                      sha256(p.read_bytes()).hexdigest() for p in paths}}
    return run, frozen, {**frozen, "sources": sources}

def header(r, cfg):
    return dict(id=r.id, pair=list(r.pair), size=r.size, total=r.total, record_sha256=r.digest,
                engine=label(r.pair), budget=cfg["budget"], board_budget=cfg["board_budget"])

def replay_row(r, cfg, run):
    row = header(r, cfg)
    start = time.monotonic()
    try:
        data = run(r, cfg["budget"], cfg["board_budget"])
        status = data["status"]
        if (status not in d.STATUSES or any(data[k] != row[k] for k in ("id", "pair", "size")) or
                any(type(data[k]) is not int or data[k] < 0 for k in d.COUNTS)):
            raise ValueError("invalid referee output")
        row.update({k:data[k] for k in d.COUNTS})
        if status == "solved" and not accounted(row, r):
            status = "accounting-error"
    except Exception:
        status = "engine-error"
        row.update(flags=0, reveals=0, calls=0)
    return dict(row, status=status, seconds=round(time.monotonic()-start, 6))

def accounted(row, r):
    return (row["flags"] == r.raw.count("f") and
            row["reveals"] == sum(c.islower() and c != "f" for c in r.raw))

def valid_retry_row(row, r, cfg):
    base = header(r, cfg)
    return (isinstance(row, dict) and row.keys() == (base.keys() | set(d.COUNTS) | {"seconds", "status"})
            and all(type(row[k]) is type(v) and row[k] == v for k, v in base.items())
            and row["status"] in d.STATUSES and all(type(row[k]) is int and row[k] >= 0 for k in d.COUNTS)
            and type(row["seconds"]) in (float,int) and math.isfinite(row["seconds"]) and row["seconds"] >= 0
            and (row["status"] != "solved" or accounted(row, r)))

def scan_retry(f, plan, cfg):
    f.seek(0)
    tally = Counter()
    count = 0
    for line in iter(f.readline, b""):
        if not line.endswith(b"\n"):
            f.truncate(f.tell() - len(line)); f.flush(); os.fsync(f.fileno())
            break
        try:
            valid = count < len(plan) and valid_retry_row(row := json.loads(line), plan[count], cfg)
        except (ValueError, KeyError, TypeError, OverflowError):
            valid = False
        if not valid:
            raise ValueError(f"invalid committed retry at position {count+1}")
        tally[row["status"]] += 1
        count += 1
    f.seek(0, 2)
    return count, tally

def execute(plan, shard, shards, root, budget, board_budget, run, frozen, provenance):
    name = f"shard-{shards}-{shard}.jsonl"
    first = root / "first"
    raw = (first / "config.json").read_bytes()
    original = json.loads(raw)
    if (raw != d.encode(original) or original.get("format") != 1 or original.get("optimized") is not True
            or original.get("shards") != shards or original.get("corpus") != d.CORPUS_SHA
            or original.get("partition") != "target-source-order-modulo-v1"
            or original.get("provenance") != frozen):
        raise ValueError("first configuration or frozen source/runtime fingerprints mismatch")
    with (first / name).open("rb") as f:
        statuses = d.checkpoint(f, plan, original, False)
    if len(statuses) != len(plan):
        raise ValueError("incomplete first shard: finish it before retry")
    plan = [r for r, s in zip(plan, statuses) if s in d.RETRYABLE]
    cfg = {**original, "format":2, "first_manifest_sha256": sha256(raw).hexdigest(),
           "budget":budget, "board_budget":board_budget, "provenance":provenance}
    folder = root / "retry"
    d.manifest(folder, cfg)
    with d.locked(folder / (name + ".lock")):
        with (folder / name).open("a+b") as f:
            d.syncdir(folder)
            count, tally = scan_retry(f, plan, cfg)
            for r in plan[count:]:
                row = replay_row(r, cfg, run)
                if not valid_retry_row(row, r, cfg):
                    raise ValueError("invalid second attempt result")
                f.write(d.encode(row)); f.flush(); os.fsync(f.fileno())
                tally[row["status"]] += 1
    return dict(tally)

def one(args):
    i, n, root, budget, board_budget = args
    plan = d.inventory(i, n)
    run, frozen, provenance = backend()
    return i, execute(plan, i, n, root, budget, board_budget, run, frozen, provenance)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--jobs", type=int, help="process all original shards with this many workers")
    g.add_argument("--shard", type=int, help="process just this original shard (zero based)")
    ap.add_argument("--shards", type=int, required=True)
    ap.add_argument("--ledgers", type=Path, required=True)
    ap.add_argument("--budget", type=float, required=True)
    ap.add_argument("--board-budget", type=float, required=True)
    a = ap.parse_args()
    if a.shards < 1 or (a.jobs is not None and not 1 <= a.jobs <= min(61, a.shards)) or (
            a.shard is not None and not 0 <= a.shard < a.shards) or not all(
            math.isfinite(x) and x > 0 for x in (a.budget, a.board_budget)):
        ap.error("invalid shard, worker count or budget")
    work = [(i, a.shards, a.ledgers, a.budget, a.board_budget) for i in (
            range(a.shards) if a.shard is None else [a.shard])]
    if a.jobs is None or a.jobs == 1:
        for arg in work:
            i, tally = one(arg); print(json.dumps({"shard":i, "counts":tally}), flush=True)
    else:
        with ProcessPoolExecutor(max_workers=a.jobs) as pool:
            for i, tally in pool.map(one, work):
                print(json.dumps({"shard":i, "counts":tally}), flush=True)

if __name__ == "__main__":
    main()
