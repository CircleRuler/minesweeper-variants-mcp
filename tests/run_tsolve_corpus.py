"""Truth-checked offline runner for standalone [T] no-three-in-a-row puzzles."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import tsolve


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


def no_triple_holds(truth, w, h):
    for y in range(h):
        for x in range(w):
            for dx, dy in ((0, 1), (1, 0), (1, 1), (1, -1)):
                a, c = (x - dx, y - dy), (x + dx, y + dy)
                if 0 <= a[0] < w and 0 <= a[1] < h and 0 <= c[0] < w and 0 <= c[1] < h:
                    if a in truth and (x, y) in truth and c in truth:
                        return False
    return True


def load_records(path):
    pattern = re.compile(r"[0-9]+x[0-9]+-[0-9]+-[0-9]+$")
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split("	")
        if fields and fields[0].startswith("[T]") and pattern.fullmatch(fields[0][3:]):
            if len(fields) != 3:
                raise ValueError(f"expected three fields: {fields[0]}")
            records.append(tuple(fields))
    return records


def prepare(record):
    name, raw, _summary = record
    w, h, total = map(int, name[3:].split("-")[0].split("x") + name[3:].split("-")[1:2])
    if len(raw) != w * h:
        raise ValueError(f"{name}: payload length mismatch")
    truth = {(x, y) for x in range(w) for y in range(h) if raw[x * h + y].upper() == "F"}
    if len(truth) != total or not no_triple_holds(truth, w, h):
        raise ValueError(f"{name}: invalid encoded truth")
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
            elif c.islower():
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


def solve_record(record, *, deadline=None, budget=6.0):
    name, w, h, total, truth, raw_at, grid = prepare(record)
    calls = 0
    while any(c == "#" for row in grid for c in row):
        opts = {}
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return "timeout", calls, {"puzzle": name}
            opts = dict(budget=min(budget, remaining), total_budget=remaining)
        mines, safes = tsolve.solve(grid, w, h, total, **opts)
        calls += 1
        unknown = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
        invalid = (mines | safes) - unknown
        wrong_mines = mines - truth
        wrong_safes = safes & truth
        if invalid or wrong_mines or wrong_safes:
            return "invalid-actions" if invalid else "unsafe", calls, {
                "puzzle": name, "invalid": sorted(invalid),
                "wrong_mines": sorted(wrong_mines), "wrong_safes": sorted(wrong_safes),
                "grid": ["".join(r) for r in grid]}
        if not mines and not safes:
            return "stalled", calls, {"puzzle": name, "grid": ["".join(r) for r in grid]}
        for x, y in mines:
            grid[y][x] = "F"
        for x, y in safes:
            grid[y][x] = reveal(raw_at[(x, y)], x, y, truth, w, h)
    return "solved", calls, None


def record_hash(rec):
    return hashlib.sha256("\t".join(rec).encode()).hexdigest()


def verified_entries(paths, records):
    """Only reuse successes for the same exact ID and payload."""
    digests = {r[0]: record_hash(r) for r in records}
    entries = {}
    for path in paths:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    if not line.endswith("\n"):  # interrupted final write
                        continue
                    raise
                pid = item["puzzle_id"]
                if (pid in digests and item["outcome"] == "solved" and
                        item.get("record_sha256") == digests[pid]):
                    entries[pid] = item
    return entries


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="")
    ap.add_argument("--jsonl", type=Path, help="exclusive-create a flushed per-puzzle ledger")
    ap.add_argument("--reuse", type=Path, action="append", default=[],
                    help="reuse verified successes in an existing T ledger")
    ap.add_argument("--budget", type=float, default=6.0)
    ap.add_argument("--timeout", type=float, default=45.0)
    args = ap.parse_args()
    records = load_records(ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt")
    if args.ids:
        wanted = set(args.ids.split(","))
        records = [r for r in records if r[0] in wanted]
    elif args.limit:
        records = records[:args.limit]
    print(f"Standalone [T] records: {len(records)}", flush=True)
    outcomes, failures = Counter(), []
    started = time.monotonic()
    calls = 0
    if not records or len({r[0] for r in records}) != len(records):
        raise ValueError("empty selection or duplicate IDs")
    saved = verified_entries(args.reuse, records)
    ledger = args.jsonl.open("x", encoding="utf-8", buffering=1) if args.jsonl else None
    for i, rec in enumerate(records, 1):
        if rec[0] in saved:
            entry = saved[rec[0]]
            outcomes["solved"] += 1
            calls += entry["calls"]
            if ledger:
                print(json.dumps(entry), file=ledger, flush=True)
            continue
        before = time.monotonic()
        try:
            result, count, detail = solve_record(rec, deadline=before + args.timeout, budget=args.budget)
        except Exception as exc:
            result, count, detail = "error", 0, repr(exc)
        if ledger:
            entry = dict(puzzle_id=rec[0], outcome=result, calls=count,
                         seconds=round(time.monotonic() - before, 4),
                         record_sha256=record_hash(rec))
            if detail:
                entry["detail"] = detail
            print(json.dumps(entry), file=ledger, flush=True)
        outcomes[result] += 1
        calls += count
        if result != "solved":
            failures.append((rec[0], result, detail))
            print("COUNTEREXAMPLE:", failures[-1], flush=True)
        if i % 100 == 0 or i == len(records):
            print(f"progress {i}/{len(records)} elapsed={time.monotonic()-started:.1f}s outcomes={dict(outcomes)}", flush=True)
    if ledger:
        ledger.close()
    print("RESULT", dict(outcomes), flush=True)
    print("FAILURES", failures, flush=True)
    print(f"SOLVER_CALLS {calls} | elapsed={time.monotonic()-started:.2f}s", flush=True)
    if records and outcomes["solved"] != len(records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
