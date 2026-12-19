"""Truth-checked end-to-end simulation for the standalone MV1 [D] corpus."""
import argparse
from collections import Counter
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import dsolve


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def neighbors4(x, y, w, h):
    for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h:
            yield nx, ny


def prepare(record):
    name, raw, _summary = record
    dimensions, mine_count, _serial = name.rsplit("-", 2)
    w, h = map(int, dimensions[-3:].split("x"))
    total = int(mine_count)
    if len(raw) != w * h:
        raise ValueError(f"{name}: board length {len(raw)} != {w}x{h}")

    # PuzzleGrid decodes content x-major. Use that exact mapping here.
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != ID total {total}")
    if any(sum(p in truth for p in neighbors4(x, y, w, h)) != 1
           for x, y in truth):
        raise ValueError(f"{name}: encoded solution violates the [D] domino rule")

    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            c = raw[x * h + y]
            raw_at[(x, y)] = c
            if c.islower():
                continue
            if c == "O":
                grid[y][x] = str(sum(p in truth for p in neighbors8(x, y, w, h)))
            elif c in "QF":
                grid[y][x] = c
            else:
                raise ValueError(f"{name}: unexpected standalone [D] symbol {c!r}")
    return name, w, h, total, truth, raw_at, grid


def reveal_value(raw, x, y, truth, w, h):
    c = raw.upper()
    if c == "O":
        return str(sum(p in truth for p in neighbors8(x, y, w, h)))
    return c


def solve_record(record, budget, assume_cap):
    name, w, h, total, truth, raw_at, grid = prepare(record)
    calls = 0
    timed_out = False
    while True:
        if all(c != "#" for row in grid for c in row):
            return "solved", calls, timed_out, None
        mines, safes, status = dsolve.solve_detailed(
            grid, w, h, total, budget=budget, assume_cap=assume_cap
        )
        calls += 1
        timed_out |= status in ("timeout", "partial-timeout")
        mines = {p for p in mines if grid[p[1]][p[0]] == "#"}
        safes = {p for p in safes if grid[p[1]][p[0]] == "#"}
        wrong_mines = sorted(mines - truth)
        wrong_safes = sorted(safes & truth)
        if wrong_mines or wrong_safes:
            return "unsafe", calls, timed_out, {
                "puzzle": name, "status": status,
                "wrong_mines": wrong_mines, "wrong_safes": wrong_safes,
                "grid": ["".join(row) for row in grid],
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
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("[D]") or not line[3].isdigit():
            continue
        record = tuple(line.split("\t"))
        if len(record) != 3:
            raise ValueError(f"expected three fields: {record[0]}")
        records.append(record)
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [record for record in records if record[0] in wanted]
        missing = wanted - {record[0] for record in records}
        if missing:
            raise ValueError(f"unknown [D] puzzle IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]

    print(f"Standalone [D] records: {len(records)} | budget={args.budget}s", flush=True)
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
    if outcomes["unsafe"] or outcomes["inconsistent"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
