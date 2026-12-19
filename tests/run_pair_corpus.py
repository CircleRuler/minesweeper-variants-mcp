"""Fresh, truth-checked replay of exact MV1 pair families.

From the repository root (choose a new ledger name for every invocation):
    python -B tests/run_pair_corpus.py --budget 6 --jsonl logs/pair_full.jsonl

The private record hash covers the three original UTF-8 fields including tab
separators but not the line ending. No board, answer, coordinate, or free-form
solver message is written to the ledger. Status counts describe solver calls;
outcome describes the whole puzzle. A solved puzzle has no unknowns left.
"""
import argparse
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CORPUS = ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt"
PAIRS = ("[D][X]", "[Q][T]")
SUPPORTED = PAIRS + ("[Q][X]", "[T][X]")
ID = re.compile("(" + "|".join(map(re.escape, SUPPORTED)) + r")([0-9]+)x([0-9]+)-([0-9]+)-[0-9]+")
STATUSES = {"complete", "no-forced", "no-unknown", "timeout",
            "inconsistent", "malformed", "no-backend"}


def load_records(path, pairs):
    """Require exactly the declared corpus; never silently run a sample."""
    records, seen, counts = [], set(), Counter()
    with path.open(encoding="utf-8") as source:
        for line in source:
            fields = line.rstrip("\r\n").split("\t")
            name = fields[0]
            m = ID.fullmatch(name)
            if not m or m[1] not in pairs:
                continue
            if name in seen or len(fields) != 3:
                raise ValueError(f"duplicate ID or wrong field count: {name}")
            seen.add(name)
            counts[m[1], m[2], m[3]] += 1
            records.append(tuple(fields))
    expected = {(p, str(n), str(n)): 200 for p in pairs for n in (5, 6, 7, 8)}
    if counts != expected:
        raise ValueError(f"expected 200 unique IDs per pair and size; got {dict(counts)}")
    return records


def valid_truth(pair, mines, w, h):
    if pair == PAIRS[0]:
        return all(sum(n in mines for n in ((x-1, y), (x+1, y), (x, y-1), (x, y+1))) == 1
                   for x, y in mines)
    if pair not in SUPPORTED:
        raise ValueError("unknown pair")
    # QX has no T restriction; TX has no Q restriction.
    if "[Q]" in pair and not all({(x, y), (x+1, y), (x, y+1), (x+1, y+1)} & mines
                                 for y in range(h-1) for x in range(w-1)):
        return False
    if "[T]" in pair and any((x+dx, y+dy) in mines and (x+2*dx, y+2*dy) in mines
                             for x, y in mines for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1))):
        return False
    return True


def prepare(record):
    name, raw, _ = record
    m = ID.fullmatch(name)
    if not m:
        raise ValueError("bad ID")
    pair, w, h, total = m[1], int(m[2]), int(m[3]), int(m[4])
    alphabet = "fqzFQZ" if "[X]" in pair else "fqoFQO"
    if min(w, h) < 1 or len(raw) != w*h or not set(raw) <= set(alphabet):
        raise ValueError("invalid dimensions or payload")
    cells = [(x, y) for x in range(w) for y in range(h)]  # file is x-major
    truth = {p for p, c in zip(cells, raw) if c in "fF"}
    if len(truth) != total or not valid_truth(pair, truth, w, h):
        raise ValueError("invalid truth")
    public = [["#"] * w for _ in range(h)]
    def reveal(x, y):
        # This private renderer never crosses the solver boundary.
        c = raw[x*h+y].upper()
        if c in "FQ":
            return c
        if c == "Z":  # center is known safe; count the clipped orthogonal arms
            return str(sum((x == mx and abs(y-my) <= 2) or
                           (y == my and abs(x-mx) <= 2) for mx, my in truth))
        return str(sum(max(abs(x-mx), abs(y-my)) == 1 for mx, my in truth))
    for (x, y), c in zip(cells, raw):
        if c.isupper():
            public[y][x] = reveal(x, y)
    return pair, w, h, total, truth, public, reveal


def replay(record, solver, budget):
    started = time.perf_counter()
    entry = dict(puzzle_id=record[0], record_sha256=hashlib.sha256(
        "\t".join(record).encode("utf-8")).hexdigest(), budget=budget, calls=0,
        flags=0, reveals=0, solver_statuses={}, outcome="error")
    def end(outcome, reason=None):
        entry.update(outcome=outcome, seconds=round(time.perf_counter()-started, 6))
        if reason:
            entry["reason"] = reason
        return entry
    try:
        pair, w, h, total, truth, grid, reveal = prepare(record)
    except ValueError:
        return end("error", "invalid-record")
    entry.update(pair=pair, width=w, height=h, total=total)
    while True:
        unknown = {(x, y) for y, row in enumerate(grid) for x, c in enumerate(row) if c == "#"}
        entry["remaining"] = len(unknown)
        if not unknown:
            return end("solved")
        entry["calls"] += 1
        try:
            # A fresh public snapshot: mutation cannot tamper with the referee.
            mines, safes, status = solver([row[:] for row in grid], w, h, total, pair, budget=budget)
        except TimeoutError:
            return end("timeout", "solver-timeout-exception")
        except Exception:
            return end("error", "solver-exception-or-bad-return")
        if type(status) is not str or status not in STATUSES:
            return end("error", "unknown-status")
        counts = entry["solver_statuses"]
        counts[status] = counts.get(status, 0) + 1
        if not all(isinstance(s, (set, frozenset)) for s in (mines, safes)):
            return end("invalid-actions", "expected-coordinate-sets")
        moves = mines | safes
        if any(type(p) is not tuple or len(p) != 2 or any(type(v) is not int for v in p)
               for p in moves):
            return end("invalid-actions", "bad-coordinate")
        if mines & safes or not moves <= unknown:
            return end("invalid-actions", "overlap-or-not-unknown")
        if mines - truth or safes & truth:
            return end("unsafe", "truth-mismatch")
        if bool(moves) != (status == "complete") or status == "no-unknown":
            return end("error", "status-action-mismatch")
        if not moves:
            return end({"no-forced": "stalled", "timeout": "timeout"}.get(status, "error"), status)
        # No part of a batch is applied until the entire batch passes.
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal(x, y)
        entry["flags"] += len(mines)
        entry["reveals"] += len(safes)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", choices=SUPPORTED, help="default: historical DX and QT only")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--budget", type=float, default=6.0, help="seconds per solver call")
    parser.add_argument("--jsonl", type=Path, required=True, help="new ledger, never appended/overwritten")
    args = parser.parse_args(argv)
    if not math.isfinite(args.budget) or args.budget <= 0:
        parser.error("--budget must be finite and positive")
    records = load_records(args.corpus, (args.pair,) if args.pair else PAIRS)
    sys.path.insert(0, str(ROOT / "solvers"))
    from pairsolve import solve_detailed
    outcomes = Counter()
    with args.jsonl.open("x", encoding="utf-8") as ledger, open(os.devnull, "w") as silent:
        for i, rec in enumerate(records, 1):
            with redirect_stdout(silent), redirect_stderr(silent):
                entry = replay(rec, solve_detailed, args.budget)
            print(json.dumps(entry, sort_keys=True), file=ledger, flush=True)
            outcomes[entry["outcome"]] += 1
            if i % 50 == 0 or i == len(records):
                print(f"{i}/{len(records)} {dict(outcomes)}", flush=True)
    if any(k not in ("solved", "stalled", "timeout") for k in outcomes):
        return 2
    return int(outcomes["solved"] != len(records))


if __name__ == "__main__":
    raise SystemExit(main())
