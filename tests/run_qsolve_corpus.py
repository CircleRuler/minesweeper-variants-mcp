"""Truth-checked end-to-end simulation for the standalone MV1 [Q] corpus."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import qsolve


def neighbors8(x, y, w, h):
    return ((nx, ny) for ny in range(max(0, y - 1), min(h, y + 2))
            for nx in range(max(0, x - 1), min(w, x + 2))
            if (nx, ny) != (x, y))


def square_rule_holds(truth, w, h):
    return all(any((x, y) in truth
                   for x in (bx, bx + 1)
                   for y in (by, by + 1))
               for by in range(h - 1) for bx in range(w - 1))


def load_records(path):
    records = []
    pattern = re.compile(r"^\[Q\](\d+)x(\d+)-(\d+)-\d+$")
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = tuple(line.split("\t"))
        if not fields or not pattern.fullmatch(fields[0]):
            continue
        if len(fields) != 3:
            raise ValueError(f"expected three fields: {fields[0]}")
        records.append(fields)
    return records


def prepare(record):
    name, raw, _summary = record
    match = re.fullmatch(r"\[Q\](\d+)x(\d+)-(\d+)-\d+", name)
    if not match:
        raise ValueError(f"expected a standalone [Q] puzzle ID: {name}")
    w, h, total = map(int, match.groups())
    if w <= 0 or h <= 0 or len(raw) != w * h:
        raise ValueError(f"{name}: malformed dimensions or payload length")

    # PuzzleGrid stores payload x-major: raw[x * h + y].
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != ID total {total}")
    if not square_rule_holds(truth, w, h):
        raise ValueError(f"{name}: encoded solution violates [Q] 2x2 rule")

    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            value = raw[x * h + y]
            raw_at[(x, y)] = value
            if value.islower():
                continue
            if value == "O":
                grid[y][x] = str(sum(cell in truth for cell in neighbors8(x, y, w, h)))
            elif value in "QF":
                grid[y][x] = value
            else:
                raise ValueError(f"{name}: unexpected standalone [Q] symbol {value!r}")
    return name, w, h, total, truth, raw_at, grid


def reveal_value(raw, x, y, truth, w, h):
    if raw.upper() == "O":
        return str(sum(cell in truth for cell in neighbors8(x, y, w, h)))
    return raw.upper()


def solve_record(record):
    name, w, h, total, truth, raw_at, grid = prepare(record)
    calls = 0
    while True:
        if all(value != "#" for row in grid for value in row):
            return "solved", calls, None
        mines, safes = qsolve.solve(grid, w, h, total, True)
        calls += 1
        unknown = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
        invalid = (set(mines) | set(safes)) - unknown
        wrong_mines = set(mines) - truth
        wrong_safes = set(safes) & truth
        if invalid or wrong_mines or wrong_safes:
            return "invalid-actions" if invalid else "unsafe", calls, {
                "puzzle": name, "invalid": sorted(invalid),
                "wrong_mines": sorted(wrong_mines),
                "wrong_safes": sorted(wrong_safes),
                "grid": ["".join(row) for row in grid],
            }
        if not mines and not safes:
            return "stalled", calls, {"puzzle": name, "grid": ["".join(row) for row in grid]}
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal_value(raw_at[(x, y)], x, y, truth, w, h)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="")
    args = ap.parse_args()

    path = ROOT / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt"
    records = load_records(path)
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [record for record in records if record[0] in wanted]
        missing = wanted - {record[0] for record in records}
        if missing:
            raise ValueError(f"unknown [Q] puzzle IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]

    print(f"Standalone [Q] records: {len(records)}", flush=True)
    outcomes, by_size = Counter(), Counter()
    calls_total = 0
    started = time.monotonic()
    for index, record in enumerate(records, 1):
        result, calls, detail = solve_record(record)
        outcomes[result] += 1
        size = re.match(r"\[Q\](\d+x\d+)-", record[0]).group(1)
        by_size[(size, result)] += 1
        calls_total += calls
        if detail and result != "solved":
            print("COUNTEREXAMPLE:", detail, flush=True)
        if index % 100 == 0 or index == len(records):
            print(f"progress {index}/{len(records)} elapsed={time.monotonic()-started:.1f}s outcomes={dict(outcomes)}", flush=True)

    elapsed = time.monotonic() - started
    print("RESULT", dict(outcomes), flush=True)
    print("BY_SIZE", {str(key): value for key, value in sorted(by_size.items())}, flush=True)
    print(f"SOLVER_CALLS {calls_total} | elapsed={elapsed:.2f}s", flush=True)
    if any(outcomes[key] for key in ("unsafe", "invalid-actions")):
        raise SystemExit(2)
    if records and outcomes["solved"] != len(records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
