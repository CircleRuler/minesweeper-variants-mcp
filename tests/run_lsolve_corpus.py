"""Truth-checked end-to-end simulation for the standalone MV1 [L] corpus."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import lsolve


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def displayed_clue(raw, x, y, truth, w, h):
    """Independently reproduce each raw G/L clue's visible number."""
    count = sum((nx, ny) in truth for nx, ny in neighbors8(x, y, w, h))
    if raw.upper() == "G":
        return count + 1
    if raw.upper() == "L":
        return abs(count - 1)
    raise ValueError(f"expected raw G/L clue, got {raw!r}")


def load_records(path):
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not re.match(r"^\[L\]\d+x\d+-", line):
            continue
        record = tuple(line.split("\t"))
        if len(record) != 3:
            raise ValueError(f"expected three fields: {record[0]}")
        records.append(record)
    return records


def prepare(record):
    name, raw, _summary = record
    match = re.fullmatch(r"\[L\](\d+)x(\d+)-(\d+)-[^\s-]+", name)
    if not match:
        raise ValueError(f"expected a standalone [L] puzzle ID: {name}")
    w, h, total = map(int, match.groups())
    if w <= 0 or h <= 0:
        raise ValueError(f"{name}: board dimensions must be positive")
    if len(raw) != w * h:
        raise ValueError(f"{name}: board length {len(raw)} != {w}x{h}")

    # PuzzleGrid decodes content x-major. Use that exact mapping here.
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != ID total {total}")
    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            c = raw[x * h + y]
            raw_at[(x, y)] = c
            if c in "fglq":
                continue
            if c in "GL":
                grid[y][x] = str(displayed_clue(c, x, y, truth, w, h))
            elif c in "QF":
                grid[y][x] = c
            else:
                raise ValueError(f"{name}: unexpected standalone [L] symbol {c!r}")
    return name, w, h, total, truth, raw_at, grid


def reveal_value(raw, x, y, truth, w, h):
    c = raw.upper()
    if c in "GL":
        return str(displayed_clue(c, x, y, truth, w, h))
    return c


def solve_record(record, budget, assume_cap):
    name, w, h, total, truth, raw_at, grid = prepare(record)
    calls = 0
    timed_out = False
    while True:
        if all(c != "#" for row in grid for c in row):
            return "solved", calls, timed_out, None
        mines, safes, status = lsolve.solve_detailed(
            grid, w, h, total, budget=budget, assume_cap=assume_cap
        )
        calls += 1
        timed_out |= status in ("timeout", "partial-timeout")
        unknown = {(x, y) for y in range(h) for x in range(w)
                   if grid[y][x] == "#"}
        invalid = (set(mines) | set(safes)) - unknown
        if invalid:
            return "invalid-actions", calls, timed_out, {
                "puzzle": name, "status": status,
                "invalid_cells": sorted(invalid),
                "grid": [list(row) for row in grid],
            }
        wrong_mines = sorted(mines - truth)
        wrong_safes = sorted(safes & truth)
        if wrong_mines or wrong_safes:
            return "unsafe", calls, timed_out, {
                "puzzle": name, "status": status,
                "wrong_mines": wrong_mines, "wrong_safes": wrong_safes,
                "grid": [list(row) for row in grid],
            }
        if not mines and not safes:
            return status, calls, timed_out, None
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal_value(raw_at[(x, y)], x, y, truth, w, h)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=0, help="test only first N records")
    ap.add_argument("--ids", default="", help="comma-separated puzzle IDs to test")
    ap.add_argument("--budget", type=float, default=6.0, help="SAT budget per deduction pass")
    ap.add_argument("--assume-cap", type=int, default=64)
    args = ap.parse_args()

    path = ROOT / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt"
    records = load_records(path)
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [record for record in records if record[0] in wanted]
        missing = wanted - {record[0] for record in records}
        if missing:
            raise ValueError(f"unknown [L] puzzle IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]

    print(f"Standalone [L] records: {len(records)} | budget={args.budget}s", flush=True)
    outcomes = Counter()
    by_size = Counter()
    by_size_timeout = Counter()
    calls_total = 0
    timed_out_puzzles = []
    started = time.monotonic()
    for i, record in enumerate(records, 1):
        result, calls, timed_out, detail = solve_record(record, args.budget, args.assume_cap)
        outcomes[result] += 1
        by_size[(record[0].split("]")[-1].split("-")[0], result)] += 1
        by_size_timeout[record[0].split("]")[-1].split("-")[0]] += bool(timed_out)
        if timed_out:
            timed_out_puzzles.append(record[0])
        calls_total += calls
        if detail:
            print("COUNTEREXAMPLE:", detail, flush=True)
            break
        if i % 100 == 0 or i == len(records):
            print(f"progress {i}/{len(records)} elapsed={time.monotonic()-started:.1f}s outcomes={dict(outcomes)}", flush=True)
    elapsed = time.monotonic() - started
    print("RESULT", dict(outcomes), flush=True)
    print("BY_SIZE", {str(k): v for k, v in sorted(by_size.items())}, flush=True)
    print("PUZZLES_WITH_TIMEOUT", dict(by_size_timeout), flush=True)
    print("TIMEOUT_IDS", timed_out_puzzles, flush=True)
    print(f"SOLVER_CALLS {calls_total} | elapsed={elapsed:.2f}s", flush=True)
    if outcomes["unsafe"] or outcomes["inconsistent"] or outcomes["invalid-actions"]:
        raise SystemExit(2)
    if not records or outcomes["solved"] != len(records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
