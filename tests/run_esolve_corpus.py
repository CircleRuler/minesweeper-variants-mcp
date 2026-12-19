"""Truth-checked full-board simulation for standalone MV1 [E] puzzles."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import esolve


def displayed_clue(x, y, truth, w, h):
    """Reference [E] clue: self plus four safe rays, stopping at mines/edges."""
    count = 1
    for dx, dy in ((-1, 0), (0, -1), (1, 0), (0, 1)):
        nx, ny = x, y
        while True:
            nx += dx
            ny += dy
            if not (0 <= nx < w and 0 <= ny < h) or (nx, ny) in truth:
                break
            count += 1
    return count


def load_records(path):
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        record = tuple(line.split("\t"))
        if not record or not re.fullmatch(r"\[E\]\d+x\d+-\d+-\d+", record[0]):
            continue
        if len(record) != 3:
            raise ValueError(f"expected three fields: {record[0]}")
        records.append(record)
    return records


def prepare(record):
    if len(record) != 3:
        raise ValueError("expected a three-field puzzle record")
    name, raw, _summary = record
    match = re.fullmatch(r"\[E\](\d+)x(\d+)-(\d+)-\d+", name)
    if not match:
        raise ValueError(f"expected a standalone [E] puzzle ID: {name}")
    w, h, total = map(int, match.groups())
    if w <= 0 or h <= 0 or len(raw) != w * h:
        raise ValueError(f"{name}: malformed dimensions or payload length")

    # PuzzleGrid stores the payload x-major (raw[x*h + y]).
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != ID total {total}")

    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            value = raw[x * h + y]
            raw_at[(x, y)] = value
            if value in "fqi":
                continue
            if value == "I":
                grid[y][x] = str(displayed_clue(x, y, truth, w, h))
            elif value in "QF":
                grid[y][x] = value
            else:
                raise ValueError(f"{name}: unexpected standalone [E] symbol {value!r}")
    return name, w, h, total, truth, raw_at, grid


def reveal_value(raw, x, y, truth, w, h):
    if raw in "iI":
        return str(displayed_clue(x, y, truth, w, h))
    if raw in "qQ":
        return "Q"
    return raw.upper()


def solve_record(record, budget, assume_cap):
    name, w, h, total, truth, raw_at, grid = prepare(record)
    calls = 0
    timed_out = False
    while True:
        if all(value != "#" for row in grid for value in row):
            return "solved", calls, timed_out, None
        mines, safes, status = esolve.solve_detailed(
            grid, w, h, total, budget=budget, assume_cap=assume_cap
        )
        calls += 1
        timed_out |= status in ("timeout", "partial-timeout")
        unknown = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
        invalid = (set(mines) | set(safes)) - unknown
        if invalid:
            return "invalid-actions", calls, timed_out, {
                "puzzle": name, "status": status, "invalid_cells": sorted(invalid),
                "grid": [list(row) for row in grid],
            }
        wrong_mines = sorted(mines - truth)
        wrong_safes = sorted(safes & truth)
        if wrong_mines or wrong_safes:
            return "unsafe", calls, timed_out, {
                "puzzle": name, "status": status, "wrong_mines": wrong_mines,
                "wrong_safes": wrong_safes, "grid": [list(row) for row in grid],
            }
        if not mines and not safes:
            return status, calls, timed_out, None
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal_value(raw_at[(x, y)], x, y, truth, w, h)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ids", default="")
    parser.add_argument("--ids-file", default="")
    parser.add_argument("--budget", type=float, default=6.0)
    parser.add_argument("--assume-cap", type=int, default=64)
    args = parser.parse_args()

    path = ROOT / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt"
    records = load_records(path)
    if args.ids or args.ids_file:
        wanted = set(args.ids.split(",")) if args.ids else {
            line.strip() for line in Path(args.ids_file).read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        records = [record for record in records if record[0] in wanted]
        missing = wanted - {record[0] for record in records}
        if missing:
            raise ValueError(f"unknown [E] puzzle IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]

    print(f"Standalone [E] records: {len(records)} | budget={args.budget}s", flush=True)
    outcomes, by_size = Counter(), Counter()
    timeouts, calls_total = Counter(), 0
    timed_out_ids, stalled_ids = [], []
    started = time.monotonic()
    for index, record in enumerate(records, 1):
        result, calls, timed_out, detail = solve_record(record, args.budget, args.assume_cap)
        outcomes[result] += 1
        size = re.match(r"\[E\](\d+x\d+)-", record[0]).group(1)
        by_size[(size, result)] += 1
        timeouts[size] += bool(timed_out)
        if timed_out:
            timed_out_ids.append(record[0])
        if result != "solved":
            stalled_ids.append(record[0])
        calls_total += calls
        if detail:
            print("COUNTEREXAMPLE:", detail, flush=True)
            break
        if index % 100 == 0 or index == len(records):
            print(f"progress {index}/{len(records)} elapsed={time.monotonic()-started:.1f}s outcomes={dict(outcomes)}", flush=True)

    elapsed = time.monotonic() - started
    print("RESULT", dict(outcomes), flush=True)
    print("BY_SIZE", {str(key): value for key, value in sorted(by_size.items())}, flush=True)
    print("PUZZLES_WITH_TIMEOUT", dict(timeouts), flush=True)
    print("PUZZLES_WITH_ANY_TIMEOUT_IDS", timed_out_ids, flush=True)
    print("STALLED_IDS", stalled_ids, flush=True)
    print(f"SOLVER_CALLS {calls_total} | elapsed={elapsed:.2f}s", flush=True)
    if any(outcomes[key] for key in ("unsafe", "inconsistent", "invalid-actions")):
        raise SystemExit(2)
    if not records or outcomes["solved"] != len(records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
