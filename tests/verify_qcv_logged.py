"""Independently match final MV1 Q/C/V JSONL results against the deduplicated corpus."""
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt"

def main():
    names = [s.split("\t",1)[0] for s in CORPUS.read_text(encoding="utf8").splitlines()]
    for rule in "QCV":
        pattern = re.compile(r"\["+rule+r"\](\d+x\d+)-\d+-[^\s-]+")
        expected = [name for name in names if pattern.fullmatch(name)]
        f = ROOT / f"logs/{rule.lower()}_2026-12-20.jsonl"
        records = [json.loads(line) for line in f.read_text(encoding="utf8").splitlines()]
        actual = [r["puzzle_id"] for r in records]
        assert len(set(expected)) == len(expected) and expected == actual, rule
        attempts = f.with_suffix(".portfolio.attempts.jsonl")
        lines = [json.loads(s) for s in attempts.read_text(encoding="utf8").splitlines()]
        latest = {r["puzzle_id"]: r for r in lines}
        assert len(latest) == len(expected) and records == [latest[i] for i in expected], rule
        assert all(r["outcome"] == "solved" and r["detail"] is None and r["calls"] > 0 and
                   pattern.fullmatch(r["puzzle_id"])[1] == r["size"] for r in records), rule
        print(rule, len(records), sorted(Counter(r["size"] for r in records).items()),
              "calls",sum(r["calls"] for r in records),
              "sum_elapsed_s",round(sum(r["elapsed_s"] for r in records),3))

if __name__ == "__main__":
    main()
