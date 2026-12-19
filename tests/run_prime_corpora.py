"""Truth-checked complete MV1 corpora for standalone [W'] and [X']."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import wprimesolve
import xprimesolve

RING = wprimesolve.RING


def clue_value(variant, x, y, mines, w, h):
    if variant == "W'":
        bits = [((x + dx, y + dy) in mines) if 0 <= x + dx < w and 0 <= y + dy < h else False
                for dx, dy in RING]
        return str(wprimesolve.longest(bits))
    return str(sum((cx, cy) in mines for cx, cy in xprimesolve.cross_cells(x, y, w, h)))


def load_records(path, variant):
    tag = re.escape(f"[{variant}]")
    pattern = re.compile(tag + r"(\d+)x(\d+)-(\d+)-\d+")
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if fields and pattern.fullmatch(fields[0]):
            if len(fields) != 3:
                raise ValueError(f"expected three fields: {fields[0]}")
            out.append(tuple(fields))
    return out


def prepare(record, variant):
    name, raw, _ = record
    match = re.fullmatch(re.escape(f"[{variant}]") + r"(\d+)x(\d+)-(\d+)-\d+", name)
    if not match:
        raise ValueError(f"not a standalone {variant} puzzle ID: {name}")
    w, h, total = map(int, match.groups())
    if w <= 0 or h <= 0 or len(raw) != w * h:
        raise ValueError(f"{name}: bad dimensions or payload length")
    truth = {(x, y) for x in range(w) for y in range(h) if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: {len(truth)} encoded mines != {total}")
    clue_char = "R" if variant == "W'" else "Y"
    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            value = raw[x * h + y]
            raw_at[(x, y)] = value
            if value in "fq":
                continue
            if value.upper() == clue_char:
                if value == clue_char:
                    grid[y][x] = clue_value(variant, x, y, truth, w, h)
            elif value in "QF":
                grid[y][x] = value
            else:
                raise ValueError(f"{name}: unexpected symbol {value!r}")
    return name, w, h, total, truth, raw_at, grid


def reveal(raw, x, y, truth, w, h, variant):
    clue_char = "R" if variant == "W'" else "Y"
    if raw.upper() == clue_char:
        return clue_value(variant, x, y, truth, w, h)
    return raw.upper()


def solve_record(record, variant, budget, assume_cap):
    name, w, h, total, truth, raw_at, grid = prepare(record, variant)
    solver = wprimesolve if variant == "W'" else xprimesolve
    calls, timed_out = 0, False
    while any(v == "#" for row in grid for v in row):
        mines, safes, status = solver.solve_detailed(grid, w, h, total, budget, assume_cap)
        calls += 1
        timed_out |= status in ("timeout", "partial-timeout")
        unknown = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
        invalid = (set(mines) | set(safes)) - unknown
        if invalid:
            return "invalid-actions", calls, timed_out, {"puzzle": name, "status": status, "invalid": sorted(invalid)}
        wrong_mines, wrong_safes = mines - truth, safes & truth
        if wrong_mines or wrong_safes:
            return "unsafe", calls, timed_out, {"puzzle": name, "status": status,
                                                     "wrong_mines": sorted(wrong_mines),
                                                     "wrong_safes": sorted(wrong_safes),
                                                     "grid": grid}
        if not mines and not safes:
            return status, calls, timed_out, None
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal(raw_at[(x, y)], x, y, truth, w, h, variant)
    return "solved", calls, timed_out, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=("W'", "X'"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--budget", type=float, default=6.0)
    parser.add_argument("--assume-cap", type=int, default=64)
    parser.add_argument("--ids", default="", help="comma-separated puzzle IDs to rerun")
    args = parser.parse_args()
    records = load_records(ROOT / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt", args.variant)
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [record for record in records if record[0] in wanted]
        missing = wanted - {record[0] for record in records}
        if missing:
            raise ValueError(f"unknown IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]
    print(f"Standalone [{args.variant}] records: {len(records)} | budget={args.budget}s", flush=True)
    outcomes, by_size, timed_ids, stalled_ids = Counter(), Counter(), [], []
    calls_total = 0
    started = time.monotonic()
    size_pattern = re.compile(re.escape(f"[{args.variant}]") + r"(\d+x\d+)-")
    for index, record in enumerate(records, 1):
        result, calls, timed_out, detail = solve_record(record, args.variant, args.budget, args.assume_cap)
        outcomes[result] += 1
        by_size[(size_pattern.match(record[0]).group(1), result)] += 1
        if timed_out:
            timed_ids.append(record[0])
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
    print("BY_SIZE", {str(k): v for k, v in sorted(by_size.items())}, flush=True)
    print("TIMED_OUT_IDS", timed_ids, flush=True)
    print("STALLED_IDS", stalled_ids, flush=True)
    print(f"SOLVER_CALLS {calls_total} | elapsed={elapsed:.2f}s", flush=True)
    if any(outcomes[k] for k in ("unsafe", "inconsistent", "invalid-actions")):
        raise SystemExit(2)
    if not records or outcomes["solved"] != len(records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
