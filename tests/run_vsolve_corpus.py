"""Truth-checked end-to-end simulation for standalone MV1 [V]."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import vsolve


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def clue(x, y, truth, w, h):
    return sum(cell in truth for cell in neighbors8(x, y, w, h))


def load_records(path):
    out = []
    pattern = re.compile(r"\[V\](\d+)x(\d+)-(\d+)-\d+$")
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if fields and pattern.fullmatch(fields[0]):
            if len(fields) != 3:
                raise ValueError(f"expected three fields: {fields[0]}")
            out.append(tuple(fields))
    return out


def prepare(record):
    name, raw, _ = record
    match = re.fullmatch(r"\[V\](\d+)x(\d+)-(\d+)-\d+", name)
    if not match:
        raise ValueError(f"expected standalone [V] ID: {name}")
    w, h, total = map(int, match.groups())
    if len(raw) != w * h:
        raise ValueError(f"{name}: payload length mismatch")
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != {total}")
    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            c = raw[x * h + y]
            raw_at[(x, y)] = c
            if c in "fq":
                continue
            if c == "O":
                grid[y][x] = str(clue(x, y, truth, w, h))
            elif c in "QF":
                grid[y][x] = c
            elif c == "o":
                continue
            else:
                raise ValueError(f"{name}: unexpected symbol {c!r}")
    return name, w, h, total, truth, raw_at, grid


def reveal(raw, x, y, truth, w, h):
    if raw.upper() == "O":
        return str(clue(x, y, truth, w, h))
    if raw.upper() == "Q":
        return "Q"
    if raw.upper() == "F":
        return "F"
    return "_"


def solve_record(record, budget, assume_cap):
    name, w, h, total, truth, raw_at, grid = prepare(record)
    calls = 0
    timed_out = False
    while any(c == "#" for row in grid for c in row):
        mines, safes, status = vsolve.solve_detailed(
            grid, w, h, total, budget=budget, assume_cap=assume_cap
        )
        calls += 1
        timed_out |= status in ("timeout", "partial-timeout")
        unknown = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
        invalid = (mines | safes) - unknown
        wrong_mines = mines - truth
        wrong_safes = safes & truth
        if invalid or wrong_mines or wrong_safes:
            return ("invalid-actions" if invalid else "unsafe", calls, timed_out,
                    {"puzzle": name, "status": status, "invalid": sorted(invalid),
                     "wrong_mines": sorted(wrong_mines), "wrong_safes": sorted(wrong_safes)})
        if not mines and not safes:
            return status, calls, timed_out, None
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal(raw_at[(x, y)], x, y, truth, w, h)
    return "solved", calls, timed_out, None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="")
    ap.add_argument("--budget", type=float, default=6.0)
    ap.add_argument("--assume-cap", type=int, default=64)
    args = ap.parse_args()
    records = load_records(ROOT / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt")
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [r for r in records if r[0] in wanted]
        missing = wanted - {r[0] for r in records}
        if missing:
            raise ValueError(f"unknown IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]
    print(f"Standalone [V] records: {len(records)} | budget={args.budget}s", flush=True)
    outcomes, by_size = Counter(), Counter()
    started = time.monotonic()
    failures = []
    calls_total = 0
    for i, rec in enumerate(records, 1):
        result, calls, timed, detail = solve_record(rec, args.budget, args.assume_cap)
        outcomes[result] += 1
        calls_total += calls
        size = re.match(r"\[V\](\d+x\d+)-", rec[0]).group(1)
        by_size[(size, result)] += 1
        if result != "solved":
            failures.append((rec[0], result, detail, timed))
        if detail:
            print("COUNTEREXAMPLE:", detail, flush=True)
        if i % 100 == 0 or i == len(records):
            print(f"progress {i}/{len(records)} elapsed={time.monotonic()-started:.1f}s outcomes={dict(outcomes)}", flush=True)
    print("RESULT", dict(outcomes), flush=True)
    print("BY_SIZE", {str(k): v for k, v in sorted(by_size.items())}, flush=True)
    print("FAILURES", failures, flush=True)
    print(f"SOLVER_CALLS {calls_total} | elapsed={time.monotonic()-started:.2f}s", flush=True)
    if not records or outcomes["solved"] != len(records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
