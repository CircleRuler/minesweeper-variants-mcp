"""Offline truth-checked simulation for standalone [W]; [S] uses run_ssolve_corpus."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import wsolve


def load_records(path, variant):
    pattern = re.compile(rf"\[{re.escape(variant)}\](\d+)x(\d+)-(\d+)-[^\s-]+$")
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if fields and pattern.fullmatch(fields[0]):
            if len(fields) != 3:
                raise ValueError(f"expected three fields: {fields[0]}")
            out.append(tuple(fields))
    return out


def ring_clue(variant, x, y, truth, w, h):
    cells = wsolve.ring_cells(y, x, w, h)
    # wsolve.ring_cells returns (row, col); corpus truth uses (x, y).
    ring = [(cell[1], cell[0]) in truth if cell is not None else False
            for cell in cells]
    runs = wsolve.runs_of(ring)
    if variant == "W":
        return " ".join(str(v) for v in runs)
    if variant == "S":
        return str(len(runs))
    if variant == "R":
        return str(max(runs) if runs else 0)
    raise ValueError(variant)


def ordinary_clue(x, y, truth, w, h):
    return sum((nx, ny) in truth
               for ny in range(max(0, y - 1), min(h, y + 2))
               for nx in range(max(0, x - 1), min(w, x + 2))
               if (nx, ny) != (x, y))


def prepare(record, variant):
    name, raw, _summary = record
    match = re.fullmatch(rf"\[{re.escape(variant)}\](\d+)x(\d+)-(\d+)-[^\s-]+", name)
    if not match:
        raise ValueError(f"expected standalone [{variant}] ID: {name}")
    w, h, total = map(int, match.groups())
    if len(raw) != w * h:
        raise ValueError(f"{name}: payload length mismatch")
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != {total}")
    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    clues = {}
    marker = {"W": "T", "S": "S", "R": "R"}[variant]
    for x in range(w):
        for y in range(h):
            c = raw[x * h + y]
            raw_at[(x, y)] = c
            if c == "F":
                grid[y][x] = "F"
            elif c == "Q":
                grid[y][x] = "Q"
            elif c == marker or (variant in ("S", "R") and c == "O"):
                if c == marker:
                    grid[y][x] = marker
                    clues[f"{x},{y}"] = ring_clue(variant, x, y, truth, w, h)
                else:
                    grid[y][x] = str(ordinary_clue(x, y, truth, w, h))
            elif c.islower():
                continue
            else:
                raise ValueError(f"{name}: unexpected symbol {c!r}")
    return name, w, h, total, truth, raw_at, grid, clues


def reveal_value(variant, raw):
    c = raw.upper()
    if c == "F":
        return "F"
    if c == "Q":
        return "Q"
    if variant == "W" and raw == "t":
        return "T"
    if variant == "S" and raw == "s":
        return "S"
    if variant == "R" and raw == "r":
        return "R"
    if variant in ("S", "R") and raw == "o":
        return "O"
    return "_"


def solve_record(record, variant):
    name, w, h, total, truth, raw_at, grid, clues = prepare(record, variant)
    calls = 0
    while any(c == "#" for row in grid for c in row):
        mines, safes = wsolve.solve(grid, w, h, total, clues)
        calls += 1
        unknown = {(x, y) for y in range(h) for x in range(w)
                   if grid[y][x] == "#"}
        invalid = (set(mines) | set(safes)) - unknown
        wrong_mines = set(mines) - truth
        wrong_safes = set(safes) & truth
        if invalid or wrong_mines or wrong_safes:
            return ("invalid-actions" if invalid else "unsafe", calls,
                    {"puzzle": name, "invalid": sorted(invalid),
                     "wrong_mines": sorted(wrong_mines),
                     "wrong_safes": sorted(wrong_safes)})
        if not mines and not safes:
            return "stalled", calls, {"puzzle": name,
                                       "grid": ["".join(row) for row in grid]}
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            raw = raw_at[(x, y)]
            value = reveal_value(variant, raw)
            if value in ("T", "S", "R"):
                grid[y][x] = value
                clues[f"{x},{y}"] = ring_clue(variant, x, y, truth, w, h)
            elif value == "O":
                grid[y][x] = str(ordinary_clue(x, y, truth, w, h))
            else:
                grid[y][x] = value
    return "solved", calls, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("variant", choices=("W",), help="S and R are ring clue characters, not ring puzzle IDs")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ids", default="")
    args = parser.parse_args()
    records = load_records(ROOT / "game_data" / "mv1" / "puzzle" /
                           "all_puzzles_dedup.txt", args.variant)
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [r for r in records if r[0] in wanted]
        missing = wanted - {r[0] for r in records}
        if missing:
            raise ValueError(f"unknown IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]
    print(f"Standalone [{args.variant}] records: {len(records)}", flush=True)
    outcomes = Counter()
    calls_total = 0
    started = time.monotonic()
    for i, record in enumerate(records, 1):
        result, calls, detail = solve_record(record, args.variant)
        outcomes[result] += 1
        calls_total += calls
        if detail:
            print("COUNTEREXAMPLE:", detail, flush=True)
            break
        if i % 100 == 0 or i == len(records):
            print(f"progress {i}/{len(records)} elapsed={time.monotonic()-started:.1f}s outcomes={dict(outcomes)}", flush=True)
    print("RESULT", dict(outcomes), flush=True)
    print(f"SOLVER_CALLS {calls_total} | elapsed={time.monotonic()-started:.2f}s", flush=True)
    if records and outcomes["solved"] != len(records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
