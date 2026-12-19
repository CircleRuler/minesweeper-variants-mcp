"""Truth-checked offline runner for standalone [O] connection puzzles."""

import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import osolve


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def clue(x, y, truth, w, h):
    return sum((nx, ny) in truth for nx, ny in neighbors8(x, y, w, h))


def load_records(path):
    pattern = re.compile(r"\[O\][0-9]+x[0-9]+-[0-9]+-[0-9A-Za-z]+$")
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if fields and pattern.fullmatch(fields[0]):
            if len(fields) != 3:
                raise ValueError(f"expected three fields: {fields[0]}")
            records.append(tuple(fields))
    return records


def prepare(record):
    name, raw, _summary = record
    match = re.fullmatch(r"\[O\]([0-9]+)x([0-9]+)-([0-9]+)-[0-9A-Za-z]+", name)
    if not match:
        raise ValueError(f"not a standalone [O] ID: {name}")
    w, h, total = map(int, match.groups())
    if len(raw) != w * h:
        raise ValueError(f"{name}: payload length mismatch")
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != {total}")
    if osolve.violates(truth, w, h) is not None:
        raise ValueError(f"{name}: encoded truth violates [O]")
    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            c = raw[x * h + y]
            raw_at[(x, y)] = c
            if c == "F":
                grid[y][x] = "F"
            elif c == "O":
                grid[y][x] = str(clue(x, y, truth, w, h))
            elif c == "Q":
                grid[y][x] = "Q"
            elif c in "foq":
                continue
            else:
                raise ValueError(f"{name}: unexpected symbol {c!r}")
    return name, w, h, total, truth, raw_at, grid


def reveal(raw, x, y, truth, w, h):
    if raw.upper() == "F":
        return "F"
    if raw.upper() == "Q":
        return "Q"
    if raw.upper() == "O":
        return str(clue(x, y, truth, w, h))
    return "_"


def solve_record(record, budget=6.0, total_budget=None, per_cell=1.0):
    name, w, h, total, truth, raw_at, grid = prepare(record)
    if total_budget is None:
        total_budget = budget * 3
    calls = 0
    while any(c == "#" for row in grid for c in row):
        mines, safes = osolve.solve(
            grid, w, h, total, budget=budget,
            total_budget=total_budget, per_cell=per_cell)
        calls += 1
        unknown = {(x, y) for y in range(h) for x in range(w)
                   if grid[y][x] == "#"}
        invalid = (set(mines) | set(safes)) - unknown
        wrong_mines = set(mines) - truth
        wrong_safes = set(safes) & truth
        if invalid or wrong_mines or wrong_safes:
            return "invalid-actions" if invalid else "unsafe", calls, {
                "puzzle": name, "invalid": sorted(invalid),
                "wrong_mines": sorted(wrong_mines),
                "wrong_safes": sorted(wrong_safes)}
        if not mines and not safes:
            return "stalled", calls, {"puzzle": name}
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal(raw_at[(x, y)], x, y, truth, w, h)
    return "solved", calls, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ids", default="")
    parser.add_argument("--budget", type=float, default=6.0)
    parser.add_argument("--total-budget", type=float, default=None)
    parser.add_argument("--per-cell", type=float, default=1.0)
    args = parser.parse_args()
    records = load_records(ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt")
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [r for r in records if r[0] in wanted]
    elif args.limit:
        records = records[:args.limit]
    print(f"Standalone [O] records: {len(records)}", flush=True)
    outcomes, failures = Counter(), []
    started = time.monotonic()
    calls = 0
    for i, record in enumerate(records, 1):
        result, count, detail = solve_record(
            record, args.budget, args.total_budget, args.per_cell)
        outcomes[result] += 1
        calls += count
        if result != "solved":
            failures.append((record[0], result, detail))
            print("COUNTEREXAMPLE:", failures[-1], flush=True)
            break
        if i % 100 == 0 or i == len(records):
            print(f"progress {i}/{len(records)} elapsed={time.monotonic()-started:.1f}s outcomes={dict(outcomes)}", flush=True)
    print("RESULT", dict(outcomes), flush=True)
    print("FAILURES", failures, flush=True)
    print(f"SOLVER_CALLS {calls} | elapsed={time.monotonic()-started:.2f}s", flush=True)
    if records and outcomes["solved"] != len(records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
