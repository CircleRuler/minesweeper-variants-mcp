"""Truth-checked end-to-end simulation for the standalone MV1 [C] corpus.

The [C] rule is ordinary eight-neighbour clue counting plus the global
condition that all mines form one eight-connected component.
"""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import csolve9


def neighbors8(x, y, w, h):
    return ((nx, ny)
            for ny in range(max(0, y - 1), min(h, y + 2))
            for nx in range(max(0, x - 1), min(w, x + 2))
            if (nx, ny) != (x, y))


def displayed_clue(x, y, truth, w, h):
    return sum((nx, ny) in truth for nx, ny in neighbors8(x, y, w, h))


def connected8(cells):
    if not cells:
        return True
    seen = {next(iter(cells))}
    todo = list(seen)
    while todo:
        x, y = todo.pop()
        for nx, ny in neighbors8(x, y, max(x + 2, 1), max(y + 2, 1)):
            # The helper above needs board bounds; use direct offsets here.
            if (nx, ny) in cells and (nx, ny) not in seen:
                seen.add((nx, ny))
                todo.append((nx, ny))
    return seen == cells


def connected8_bounded(cells, w, h):
    if not cells:
        return True
    first = next(iter(cells))
    seen = {first}
    todo = [first]
    while todo:
        x, y = todo.pop()
        for nx, ny in neighbors8(x, y, w, h):
            if (nx, ny) in cells and (nx, ny) not in seen:
                seen.add((nx, ny))
                todo.append((nx, ny))
    return seen == cells


def load_records(path):
    records = []
    pattern = re.compile(r"\[C\](\d+)x(\d+)-(\d+)-[^\s-]+$")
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
    match = re.fullmatch(r"\[C\](\d+)x(\d+)-(\d+)-[^\s-]+", name)
    if not match:
        raise ValueError(f"expected standalone [C] puzzle ID: {name}")
    w, h, total = map(int, match.groups())
    if len(raw) != w * h:
        raise ValueError(f"{name}: board length {len(raw)} != {w}x{h}")

    # PuzzleGrid stores the payload in x-major order.
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != ID total {total}")
    if not connected8_bounded(truth, w, h):
        raise ValueError(f"{name}: encoded mines violate [C] connectivity")

    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            value = raw[x * h + y]
            raw_at[(x, y)] = value
            if value.islower():
                continue
            if value == "O":
                grid[y][x] = str(displayed_clue(x, y, truth, w, h))
            elif value in "QF":
                grid[y][x] = value
            else:
                raise ValueError(f"{name}: unexpected standalone [C] symbol {value!r}")
    return name, w, h, total, truth, raw_at, grid


def reveal_value(raw, x, y, truth, w, h):
    value = raw.upper()
    if value == "O":
        return str(displayed_clue(x, y, truth, w, h))
    if value == "Q":
        return "Q"
    raise ValueError(f"unexpected safe reveal value {raw!r} at {(x, y)}")


def solve_record(record, max_rounds=100):
    name, w, h, total, truth, raw_at, grid = prepare(record)
    calls = 0
    while True:
        if all(value != "#" for row in grid for value in row):
            return "solved", calls, None
        if calls >= max_rounds:
            return "stalled", calls, {"puzzle": name, "reason": "round-limit"}
        mines, safes = csolve9.solve(grid, w, h, total)
        calls += 1
        unknown = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
        invalid = (mines | safes) - unknown
        wrong_mines = mines - truth
        wrong_safes = safes & truth
        if invalid or wrong_mines or wrong_safes:
            return ("invalid-actions" if invalid else "unsafe", calls, {
                "puzzle": name, "invalid": sorted(invalid),
                "wrong_mines": sorted(wrong_mines),
                "wrong_safes": sorted(wrong_safes),
                "grid": ["".join(row) for row in grid],
            })
        if not mines and not safes:
            return "stalled", calls, {"puzzle": name, "reason": "no-progress"}
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal_value(raw_at[(x, y)], x, y, truth, w, h)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ids", default="")
    parser.add_argument("--ids-file", default="")
    parser.add_argument("--max-rounds", type=int, default=100)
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
            raise ValueError(f"unknown standalone [C] puzzle IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]

    print(f"Standalone [C] records: {len(records)}", flush=True)
    outcomes = Counter()
    by_size = Counter()
    stalled_ids = []
    calls_total = 0
    started = time.monotonic()
    for index, record in enumerate(records, 1):
        result, calls, detail = solve_record(record, args.max_rounds)
        outcomes[result] += 1
        size = re.match(r"\[C\](\d+x\d+)-", record[0]).group(1)
        by_size[(size, result)] += 1
        calls_total += calls
        if result != "solved":
            stalled_ids.append(record[0])
        if detail and result in ("unsafe", "invalid-actions"):
            print("COUNTEREXAMPLE:", detail, flush=True)
        if index % 100 == 0 or index == len(records):
            print(f"progress {index}/{len(records)} elapsed={time.monotonic()-started:.1f}s outcomes={dict(outcomes)}", flush=True)

    print("RESULT", dict(outcomes), flush=True)
    print("BY_SIZE", {str(key): value for key, value in sorted(by_size.items())}, flush=True)
    print("STALLED_IDS", stalled_ids, flush=True)
    print(f"SOLVER_CALLS {calls_total} | elapsed={time.monotonic()-started:.2f}s", flush=True)
    if outcomes["unsafe"] or outcomes["invalid-actions"]:
        raise SystemExit(2)
    if records and outcomes["solved"] != len(records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
