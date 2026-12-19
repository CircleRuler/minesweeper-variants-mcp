"""Truth-checked full-corpus simulation for standalone MV1 [A], [H], and [K]."""
import argparse
import hashlib
import json
import traceback
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import ahksolve


def neighbors8(x, y, w, h):
    return ((nx, ny) for ny in range(max(0, y - 1), min(h, y + 2))
            for nx in range(max(0, x - 1), min(w, x + 2))
            if (nx, ny) != (x, y))


def knight_neighbors(x, y, w, h):
    # Independent reference: characterize knight destinations by absolute offsets.
    return ((nx, ny) for ny in range(h) for nx in range(w)
            if sorted((abs(nx - x), abs(ny - y))) == [1, 2])


def rule_clue(variant, x, y, truth, w, h):
    region = knight_neighbors(x, y, w, h) if variant == "K" else neighbors8(x, y, w, h)
    return sum(cell in truth for cell in region)


def validate_rule(variant, name, truth, w, h):
    if variant == "A":
        for x, y in truth:
            for dx, dy in ((1, 2), (1, -2), (2, 1), (2, -1)):
                if (x + dx, y + dy) in truth:
                    raise ValueError(f"{name}: encoded solution violates [A]")
    elif variant == "H":
        if any((x, y + 1) in truth for x, y in truth):
            raise ValueError(f"{name}: encoded solution violates [H]")
    elif variant == "K":
        pass  # [K] is a clue rule and has no additional global mine condition.


def prepare(record):
    name, raw, _summary = record
    match = re.fullmatch(r"\[(A|H|K)\](\d+)x(\d+)-(\d+)-\d+", name)
    if not match:
        raise ValueError(f"expected standalone [A]/[H]/[K] ID, got {name}")
    variant, width, height, total = match.group(1), *map(int, match.groups()[1:])
    w, h = width, height
    if w <= 0 or h <= 0 or len(raw) != w * h:
        raise ValueError(f"{name}: malformed dimensions or payload length")

    # PuzzleGrid stores board data x-major as raw[x * h + y].
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != ID total {total}")
    validate_rule(variant, name, truth, w, h)

    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            value = raw[x * h + y]
            raw_at[(x, y)] = value
            if value.islower():
                continue
            if variant == "K" and value == "X":
                grid[y][x] = str(rule_clue(variant, x, y, truth, w, h))
            elif value == "O":
                grid[y][x] = str(rule_clue(variant, x, y, truth, w, h))
            elif value in "QF":
                grid[y][x] = value
            else:
                raise ValueError(f"{name}: unexpected standalone symbol {value!r}")
    return variant, name, w, h, total, truth, raw_at, grid


def reveal_value(variant, raw, x, y, truth, w, h):
    raw = raw.upper()
    if raw == "O" or (variant == "K" and raw == "X"):
        return str(rule_clue(variant, x, y, truth, w, h))
    if raw.upper() == "Q":
        return "Q"
    raise ValueError(f"unexpected safe reveal value {raw!r}")


def solve_record(record, budget, assume_cap):
    variant, name, w, h, total, truth, raw_at, grid = prepare(record)
    calls = 0
    timed_out = False
    while any(value == "#" for row in grid for value in row):
        mines, safes, status = ahksolve.solve_detailed(
            grid, w, h, total, variant, budget=budget, assume_cap=assume_cap
        )
        calls += 1
        timed_out |= status in ("timeout", "partial-timeout")
        unknown = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
        invalid = (mines | safes) - unknown
        wrong_mines = mines - truth
        wrong_safes = safes & truth
        if invalid or wrong_mines or wrong_safes:
            return "invalid-actions" if invalid else "unsafe", calls, timed_out, {
                "puzzle": name, "status": status, "invalid": sorted(invalid),
                "wrong_mines": sorted(wrong_mines), "wrong_safes": sorted(wrong_safes),
                "grid": ["".join(row) for row in grid],
            }
        if not mines and not safes:
            return status, calls, timed_out, None
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal_value(variant, raw_at[(x, y)], x, y, truth, w, h)
    return "solved", calls, timed_out, None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--variant", choices=("A", "H", "K"), required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="")
    ap.add_argument("--budget", type=float, default=6.0)
    ap.add_argument("--assume-cap", type=int, default=64)
    ap.add_argument("--output", type=Path, help="final JSONL path; appends checksummed per-puzzle checkpoints next to it")
    args = ap.parse_args()

    path = ROOT / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt"
    prefix = re.compile(rf"^\[{args.variant}\]\d+x\d+-\d+-\d+$")
    records = [tuple(line.split("\t")) for line in path.read_text(encoding="utf-8").splitlines()
               if prefix.fullmatch(line.split("\t", 1)[0])]
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [r for r in records if r[0] in wanted]
        if wanted != {r[0] for r in records}:
            raise ValueError("unknown standalone ID")
    elif args.limit:
        records = records[:args.limit]
    if not records or len({r[0] for r in records}) != len(records):
        raise ValueError("empty corpus or duplicate IDs")
    rows = {}
    def digest(data):
        return hashlib.sha256(data).hexdigest()
    version = digest(b"".join(p.read_bytes() for p in (Path(__file__), Path(ahksolve.__file__), ROOT / "solvers" / "sat.py", ROOT / "solvers" / "variant_sat_utils.py")))
    key = {r[0]:digest("\t".join(r).encode()) for r in records}
    journal = args.output.with_suffix(".journal.jsonl") if args.output else None
    if journal:
        journal.parent.mkdir(parents=True, exist_ok=True)
        if journal.exists():
            for line in journal.read_text(encoding="utf-8").splitlines():
                try:
                    item = json.loads(line)
                except ValueError:
                    continue  # interrupted final write
                if (item.get("outcome") == "solved" and item.get("source") == version
                        and key.get(item["puzzle_id"]) == item.get("record_hash")):
                    rows[item["puzzle_id"]] = item
    print(f"Standalone [{args.variant}]: {len(records)} records, reusing {len(rows)}", flush=True)
    if journal and journal.exists() and journal.stat().st_size:
        with journal.open("ab+") as f:
            f.seek(-1, 2)
            if f.read(1) != b"\n":
                f.write(b"\n")
    start = time.monotonic()
    for n, rec in enumerate(records, 1):
        pid = rec[0]
        if pid in rows:
            continue
        t = time.monotonic()
        try:
            result, calls, timed, detail = solve_record(rec, args.budget, args.assume_cap)
        except Exception:
            result, calls, timed, detail = "error", None, False, traceback.format_exc()
        row = dict(puzzle_id=pid, size=pid.split("-")[0][3:], outcome=result, calls=calls,
                   any_timeout=timed, seconds=round(time.monotonic()-t, 5), detail=detail,
                   source=version, record_hash=key[pid], budget=args.budget, assume_cap=args.assume_cap)
        rows[pid] = row
        if journal:
            with journal.open("a", encoding="utf-8") as f:
                print(json.dumps(row, ensure_ascii=True), file=f)
        if n % 50 == 0 or n == len(records) or result != "solved":
            print(f"{n}/{len(records)} {pid} {result} elapsed={time.monotonic()-start:.1f}s", flush=True)
    ordered = [rows[r[0]] for r in records]
    by_size = {}
    for row in ordered:
        by_size.setdefault(row["size"], Counter())[row["outcome"]] += 1
    summary = dict(variant=args.variant, expected=len(records), records=len(rows), by_size=by_size,
                   outcomes=Counter(i["outcome"] for i in ordered),
                   any_timeout_ids=[i["puzzle_id"] for i in ordered if i["any_timeout"]],
                   not_solved_ids=[i["puzzle_id"] for i in ordered if i["outcome"] != "solved"],
                   total_calls=sum(i["calls"] or 0 for i in ordered),
                   solve_seconds=round(sum(i["seconds"] for i in ordered), 3), source=version)
    if args.output:
        temp = args.output.with_suffix(".tmp")
        temp.write_text("".join(json.dumps(i) + "\n" for i in ordered), encoding="utf-8")
        temp.replace(args.output)
        args.output.with_suffix(".summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary), flush=True)
    return int(bool(summary["not_solved_ids"]))


if __name__ == "__main__":
    raise SystemExit(main())
