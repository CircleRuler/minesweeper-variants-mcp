"""Truth-checked corpus simulation for the per-clue [#] and [#'] rules."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import rainbowsolve

RING = rainbowsolve.RING
KNIGHT = rainbowsolve.KNIGHT
BASE_TAGS = rainbowsolve.CLUE_TAGS
EXTRA_TAGS = rainbowsolve.CLUE_TAGS_EXTRA


def _neighbors(x, y, w, h):
    return [(nx, ny) for ny in range(max(0, y - 1), min(h, y + 2))
            for nx in range(max(0, x - 1), min(w, x + 2)) if (nx, ny) != (x, y)]


def _cross(x, y, w, h, large=False):
    ds = (1, 2) if large else (1,)
    return [(x + dx, y + dy) for d in ds for dx, dy in
            ((-d, 0), (d, 0), (0, -d), (0, d))
            if 0 <= x + dx < w and 0 <= y + dy < h]


def _display(code, x, y, truth, w, h):
    tag = (EXTRA_TAGS if code in EXTRA_TAGS else BASE_TAGS)[code]
    color = lambda cell: (cell[0] + cell[1]) % 2
    if tag in ("[V]", "[M]", "[L]", "[N]", "[M][N]", "[L][M]"):
        cells = _neighbors(x, y, w, h)
    elif tag in ("[X]", "[M][X]", "[N][X]"):
        cells = _cross(x, y, w, h, large=True)
    elif tag == "[X']":
        cells = _cross(x, y, w, h)
    elif tag == "[K]":
        cells = [(x + dx, y + dy) for dx, dy in KNIGHT
                 if 0 <= x + dx < w and 0 <= y + dy < h]
    elif tag in ("[W]", "[P]", "[W']"):
        bits = [((x + dx, y + dy) in truth) if 0 <= x + dx < w and 0 <= y + dy < h else False
                for dx, dy in RING]
        runs = rainbowsolve._runs(bits)
        if tag == "[W]":
            return " ".join(map(str, runs or [0]))
        if tag == "[P]":
            return str(len(runs))
        return str(max(runs, default=0))
    elif tag in ("[E]", "[E']"):
        horizontal = vertical = 1
        rays = ((-1, 0, 1), (1, 0, 1), (0, -1, -1), (0, 1, -1))
        for dx, dy, sign in rays:
            nx, ny = x, y
            while 0 <= nx + dx < w and 0 <= ny + dy < h:
                nx += dx
                ny += dy
                if (nx, ny) in truth:
                    break
                if tag == "[E]":
                    horizontal += 1 if dx else 0
                    vertical += 1 if dy else 0
                elif sign > 0:
                    horizontal += 1
                else:
                    vertical += 1
        return str(horizontal + vertical - 1 if tag == "[E]" else horizontal - vertical)
    else:
        raise ValueError(f"no reference for clue {code!r} ({tag})")

    mines = [cell for cell in cells if cell in truth]
    count = len(mines)
    weighted = sum(1 + color(cell) for cell in mines)
    signed_n = sum((1 - 2 * color(cell)) for cell in mines)
    signed_mn = sum((1 - 3 * color(cell)) for cell in mines)
    if tag == "[V]" or tag in ("[X]", "[X']", "[K]"):
        result = count
    elif tag == "[M]":
        result = weighted
    elif tag == "[L]":
        result = count + 1 if code == "G" else abs(count - 1)
    elif tag == "[N]" or tag == "[N][X]":
        result = abs(signed_n)
    elif tag == "[M][N]":
        result = abs(signed_mn)
    elif tag == "[M][X]":
        result = weighted
    elif tag == "[L][M]":
        result = weighted + 1 if code == "D" else abs(weighted - 1)
    else:
        raise ValueError(f"no scalar reference for clue {code!r} ({tag})")
    return str(result)


def _load(variant):
    tag = "[#]" if variant == "#" else "[#']"
    pattern = re.compile(re.escape(tag) + r"\[@c\](\d+)x(\d+)-(\d+)-\d+$")
    path = ROOT / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt"
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if fields and pattern.fullmatch(fields[0]):
            if len(fields) != 3:
                raise ValueError(f"bad corpus record {fields[0]}")
            out.append(tuple(fields))
    return tag, out


def _prepare(record, tag):
    name, raw, _ = record
    match = re.fullmatch(re.escape(tag) + r"\[@c\](\d+)x(\d+)-(\d+)-\d+", name)
    w, h, total = map(int, match.groups())
    if len(raw) != w * h:
        raise ValueError(f"{name}: payload size mismatch")
    # Lowercase `f` is a hidden mine in the encoded board; uppercase `F` is
    # an already flagged mine.  Both represent mines in the truth set.
    truth = {(x, y) for x in range(w) for y in range(h) if raw[x * h + y].upper() == "F"}
    if len(truth) != total:
        raise ValueError(f"{name}: encoded mine total mismatch")
    clue_tags = EXTRA_TAGS if tag == "[#']" else BASE_TAGS
    grid = [["#"] * w for _ in range(h)]
    rules, values = {}, {}
    raw_at = {}
    for x in range(w):
        for y in range(h):
            c = raw[x * h + y]
            raw_at[(x, y)] = c
            if c == "F":
                grid[y][x] = "F"
            elif c == "Q":
                grid[y][x] = "Q"
            elif c.isupper() and c in clue_tags:
                rules[(x, y)] = (clue_tags[c], c)
                values[(x, y)] = _display(c, x, y, truth, w, h)
                grid[y][x] = values[(x, y)]
            elif c.islower():
                continue
            else:
                raise ValueError(f"{name}: unexpected symbol {c!r}")
    return name, w, h, total, truth, raw_at, grid, rules, values, clue_tags


def _run(record, tag, budget):
    name, w, h, total, truth, raw_at, grid, rules, values, clue_tags = _prepare(record, tag)
    calls = 0
    while any(value == "#" for row in grid for value in row):
        mines, safes, status = rainbowsolve.solve_detailed(
            grid, w, h, total, rules, values, budget=budget)
        calls += 1
        unknown = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
        if (mines | safes) - unknown:
            return "invalid-actions", calls, (name, status)
        if mines - truth or safes & truth:
            return "unsafe", calls, (name, status, sorted(mines - truth), sorted(safes & truth))
        if not mines and not safes:
            return status, calls, None
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            raw = raw_at[(x, y)]
            if raw == "f":
                grid[y][x] = "_"
            elif raw.upper() == "Q":
                grid[y][x] = "Q"
            elif raw.upper() in clue_tags:
                code = raw.upper()
                rules[(x, y)] = (clue_tags[code], code)
                values[(x, y)] = _display(code, x, y, truth, w, h)
                grid[y][x] = values[(x, y)]
            else:
                return "invalid-reveal", calls, (name, raw)
    return "solved", calls, None


def _worker(args):
    record, tag, budget = args
    return record[0], _run(record, tag, budget)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=("#", "#'"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--budget", type=float, default=6.0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--ids", default="")
    args = parser.parse_args()
    tag, records = _load(args.variant)
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [record for record in records if record[0] in wanted]
        missing = wanted - {record[0] for record in records}
        if missing:
            raise ValueError(f"unknown IDs: {sorted(missing)}")
    elif args.limit:
        records = records[:args.limit]
    work = [(record, tag, args.budget) for record in records]
    started = time.monotonic()
    if args.workers > 1:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            results = list(pool.map(_worker, work, chunksize=1))
    else:
        results = [_worker(item) for item in work]
    outcomes = Counter()
    calls = 0
    failures = []
    for index, (name, (status, num_calls, detail)) in enumerate(results, 1):
        outcomes[status] += 1
        calls += num_calls
        if status != "solved":
            failures.append((name, status, detail))
        if index % 100 == 0 or index == len(results):
            print(f"progress {index}/{len(results)} outcomes={dict(outcomes)} elapsed={time.monotonic()-started:.1f}s", flush=True)
    print("RESULT", dict(outcomes), "calls", calls, "elapsed", round(time.monotonic()-started, 2))
    print("FAILURES", failures)
    if not results or outcomes["solved"] != len(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
