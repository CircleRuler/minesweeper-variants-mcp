"""Run all standalone [W] boards, persist every outcome, continue after failure."""
from collections import Counter
import json
from pathlib import Path
import time
import traceback
from run_ring_corpus import ROOT, load_records, solve_record


def main():
    records = load_records(ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt", "W")
    ids = [r[0] for r in records]
    if len(ids) != 800 or len(set(ids)) != len(ids):
        raise ValueError("unexpected standalone W inventory")
    output = ROOT / "logs/w_2026-12-20_full.jsonl"
    temp = output.with_suffix(".run.jsonl")
    counts = Counter()
    with temp.open("w", encoding="utf8") as stream:
        for name, payload, metadata in records:
            start = time.monotonic()
            try:
                outcome, calls, detail = solve_record((name, payload, metadata), "W")
            except Exception:
                outcome, calls, detail = "error", None, traceback.format_exc()
            row = dict(puzzle_id=name, outcome=outcome, calls=calls, detail=detail,
                       seconds=round(time.monotonic()-start, 4))
            print(json.dumps(row), file=stream, flush=True)
            counts[outcome] += 1
    temp.replace(output)
    print(dict(counts), flush=True)
    return int(counts["solved"] != len(ids))


if __name__ == "__main__":
    raise SystemExit(main())
