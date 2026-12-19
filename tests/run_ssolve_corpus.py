"""Truth-checked offline runner for standalone [S] snake puzzles."""
import argparse
import hashlib
import json
import os
from collections import Counter, deque
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import ssolve


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def clue(x, y, truth, w, h):
    return sum(p in truth for p in neighbors8(x, y, w, h))


def load_records(path):
    out = []
    pattern = re.compile(r"\[S\](\d+)x(\d+)-(\d+)-(\d+)$")
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if fields and pattern.fullmatch(fields[0]):
            if len(fields) != 3:
                raise ValueError(f"expected three fields: {fields[0]}")
            out.append(tuple(fields))
    return out


def is_snake(truth, w, h):
    """Independently check that mines form one simple four-neighbour path."""
    if len(truth) < 2:
        return False
    degrees = {
        cell: sum((cell[0] + dx, cell[1] + dy) in truth
                  for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        for cell in truth
    }
    if any(degree not in (1, 2) for degree in degrees.values()):
        return False
    if sum(degree == 1 for degree in degrees.values()) != 2:
        return False
    seen = set()
    first = next(iter(truth))
    queue = deque([first])
    seen.add(first)
    while queue:
        x, y = queue.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            neighbor = (x + dx, y + dy)
            if neighbor in truth and neighbor not in seen:
                seen.add(neighbor)
                queue.append(neighbor)
    return seen == truth


def prepare(record):
    name, raw, _ = record
    match = re.fullmatch(r"\[S\](\d+)x(\d+)-(\d+)-(\d+)", name)
    if not match:
        raise ValueError(f"expected standalone [S] puzzle ID: {name}")
    w, h, total, _puzzle_number = map(int, match.groups())
    if w <= 0 or h <= 0 or len(raw) != w * h:
        raise ValueError(f"{name}: malformed dimensions or payload length")
    truth = {(x, y) for x in range(w) for y in range(h)
             if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mines {len(truth)} != {total}")
    if not is_snake(truth, w, h):
        raise ValueError(f"{name}: encoded mines do not form one simple snake path")
    grid = [["#"] * w for _ in range(h)]
    raw_at = {}
    for x in range(w):
        for y in range(h):
            c = raw[x * h + y]
            raw_at[(x, y)] = c
            if c == "F":
                grid[y][x] = "F"
            elif c == "Q":
                grid[y][x] = "Q"
            elif c == "O":
                grid[y][x] = str(clue(x, y, truth, w, h))
            elif c in "fqo":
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


def solve_record(record, budget, assume_cap):
    name, w, h, total, truth, raw_at, grid = prepare(record)
    calls = 0
    while any(c == "#" for row in grid for c in row):
        mines, safes, status = ssolve.solve_detailed(
            grid, w, h, total, budget=budget, assume_cap=assume_cap)
        calls += 1
        unknown = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
        invalid = (mines | safes) - unknown
        wrong_mines = mines - truth
        wrong_safes = safes & truth
        if invalid or wrong_mines or wrong_safes:
            return "invalid-actions" if invalid else "unsafe", calls, {
                "puzzle": name, "status": status, "invalid": sorted(invalid),
                "wrong_mines": sorted(wrong_mines), "wrong_safes": sorted(wrong_safes),
                "grid": ["".join(r) for r in grid]}
        if not mines and not safes:
            return status, calls, {"puzzle": name, "grid": ["".join(r) for r in grid]}
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal(raw_at[(x, y)], x, y, truth, w, h)
    return "solved", calls, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--journal", type=Path, default=ROOT / "logs/s_full_attempts.jsonl")
    ap.add_argument("--retry-budget", type=float, default=12)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="")
    ap.add_argument("--budget", type=float, default=6.0)
    ap.add_argument("--assume-cap", type=int, default=64)
    args = ap.parse_args()
    records = load_records(ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt")
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [r for r in records if r[0] in wanted]
        missing = wanted - {r[0] for r in records}
        if missing:
            raise ValueError(f"unknown standalone [S] IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]
    started = time.monotonic()
    source = hashlib.sha256(Path(ssolve.__file__).read_bytes() + Path(__file__).read_bytes()).hexdigest()
    def digest(rec):
        return hashlib.sha256("\t".join(rec).encode()).hexdigest()
    done = set()
    args.journal.parent.mkdir(parents=True, exist_ok=True)
    if args.journal.exists():
        with args.journal.open("rb+") as f:
            while True:
                pos = f.tell()
                line = f.readline()
                if not line:
                    break
                if not line.endswith(b"\n"):
                    f.truncate(pos)  # torn final append
                    break
                row = json.loads(line)
                if row["outcome"] == "solved" and row["source"] == source:
                    done.add((row["puzzle_id"], row["record_hash"]))
    outcomes = Counter()
    with args.journal.open("a", encoding="utf-8") as journal:
        for i, rec in enumerate(records, 1):
            key = rec[0], digest(rec)
            if key in done:
                outcomes["solved"] += 1
                continue
            for budget in dict.fromkeys([args.budget, args.retry_budget]):
                t = time.monotonic()
                try:
                    result, calls, detail = solve_record(rec, budget, args.assume_cap)
                except Exception as exc:
                    result, calls, detail = "error", None, repr(exc)
                row = dict(puzzle_id=key[0], record_hash=key[1], source=source, outcome=result,
                           calls=calls, budget=budget, seconds=round(time.monotonic()-t,3), detail=detail)
                journal.write(json.dumps(row) + "\n")
                journal.flush()
                os.fsync(journal.fileno())
                if result != "timeout" or args.retry_budget <= budget:
                    break
            outcomes[result] += 1
            if result != "solved" or i % 25 == 0 or i == len(records):
                print(f"{i}/{len(records)} {rec[0]} {result} {dict(outcomes)} elapsed={time.monotonic()-started:.1f}s", flush=True)
    print("RESULT", dict(outcomes), flush=True)
    return int(outcomes["solved"] != len(records))


if __name__ == "__main__":
    raise SystemExit(main())
