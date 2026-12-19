"""Serial per-puzzle truth verification for standalone MV1 Q/C/V. Rerun to resume."""
import argparse
import json
import os
import time
import traceback
from pathlib import Path
from collections import Counter
import run_qsolve_corpus as q
import run_csolve_corpus as c
import run_vsolve_corpus as v

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt"

def run(rule, tag):
    module = {"Q": q, "C": c, "V": v}[rule]
    records = module.load_records(CORPUS)
    assert records and len(records) == len({r[0] for r in records})
    base = ROOT / "logs" / f"{rule.lower()}_2026-12-20"
    journal = base.with_suffix(f".{tag}.attempts.jsonl" if tag else ".attempts.jsonl")
    latest = {}
    if journal.exists():
        for line in journal.read_text(encoding="utf8").splitlines():
            obj = json.loads(line)
            latest[obj["puzzle_id"]] = obj
    with journal.open("a", encoding="utf8", buffering=1) as f:
        for i, rec in enumerate(records, 1):
            name = rec[0]
            if latest.get(name, {}).get("outcome") == "solved":
                continue
            t = time.perf_counter()
            try:
                if rule == "V":
                    status, calls, timed, detail = v.solve_record(rec, 6, 64)
                else:
                    status, calls, detail = module.solve_record(rec)
                    timed = None
            except Exception:
                status, calls, timed, detail = "error", None, None, traceback.format_exc()
            obj = dict(puzzle_id=name, size=name[3:].split("-")[0], outcome=status, calls=calls,
                       elapsed_s=round(time.perf_counter()-t, 5), timed_out=timed, detail=detail)
            print(json.dumps(obj), file=f, flush=True)
            latest[name] = obj
            if i % 100 == 0 or status != "solved":
                print(rule, i, name, status, flush=True)
    dest = base.with_suffix(".jsonl")
    tmp = dest.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(latest[r[0]])+"\n" for r in records), encoding="utf8")
    os.replace(tmp, dest)
    counts = Counter((latest[r[0]]["size"],latest[r[0]]["outcome"]) for r in records)
    print(rule, counts, flush=True)
    return all(latest[r[0]]["outcome"] == "solved" for r in records)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rules", nargs="+", choices=["V", "Q", "C"])
    parser.add_argument("--tag", default="", help="use an independent resume journal for a new build")
    args = parser.parse_args()
    raise SystemExit(0 if all([run(rule, args.tag) for rule in args.rules]) else 1)
