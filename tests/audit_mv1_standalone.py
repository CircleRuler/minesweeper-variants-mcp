"""Reconcile standalone MV1 puzzle IDs with historical totals and final JSONL runs.

Usage: python -B tests/audit_mv1_standalone.py [--output report.json] [results.jsonl ...]
Accept only one final row per puzzle. Intermediate retries must be merged explicitly.
A nonzero exit means at least one puzzle is missing or unsolved.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt"
LOG = ROOT / "logs"
HISTORICAL_DB_SHA256 = "2e729c6287bd1e4c421692c63dea1dc5f2c67543511cea2bf830cc03bc808fa5"
PUZZLE = re.compile(r"(?P<tags>(?:\[[^\]]+\])+)(?P<size>[0-9]+x[0-9]+)-[0-9]+-[0-9]+")

# Historical evidence is a reported total, not a newly executed per-ID check.
HISTORY = {
    "[B]": ("b_2026-12-16_corpus.summary.json", "outcomes.solved"),
    "[M][@c]": ("m_2026-12-16_corpus.summary.json", "outcomes.solved"),
    "[N][@c]": ("n_2026-12-17_corpus.summary.json", "outcomes.solved"),
    "[L]": ("l_2026-12-16_corpus.summary.json", "outcomes.solved"),
    "[O]": ("o_2026-12-18_remaining1080_current.summary.json", "combined_won"),
    "[D]": ("d_2026-12-16_corpus_regression.md", r"after targeted reruns: ([\d,]+)/[\d,]+ completed"),
    "[P]": ("p_2026-12-17_corpus_regression.md", r"结果：([\d,]+)/[\d,]+ 推到底"),
    "[X]": ("x_2026-12-17_corpus_regression.md", r"结果：([\d,]+)/[\d,]+ 推到底"),
    "[E]": ("e_2026-12-17_corpus_regression.md", r"结果：([\d,]+)/[\d,]+ 推到底"),
    "[W']": ("w_2026-12-18_z3.log", r"RESULT \{'solved': (\d+)\}"),
    "[X']": ("x_2026-12-18_z3.log", r"RESULT \{'solved': (\d+)\}"),
    "[#][@c]": ("rainbow_2026-12-18_hash_z3_full.log", r"RESULT \{'solved': (\d+)\}"),
    "[#'][@c]": ("rainbow_2026-12-18_hash_prime_z3_full.log", r"RESULT \{'solved': (\d+)\}"),
}

def inventory(db):
    groups = defaultdict(dict)
    for line in db.read_text(encoding="utf-8").splitlines():
        name = line.split("\t", 1)[0]
        m = PUZZLE.fullmatch(name)
        if not m:
            if name.startswith("[") and name.count("[") - name.count("[@") == 1:
                raise ValueError(f"unexpected standalone ID format: {name}")
            continue
        tag = m["tags"]
        if tag.count("[") - tag.count("[@") != 1:
            continue
        if name in groups[tag]:
            raise ValueError(f"duplicate puzzle in source: {name}")
        groups[tag][name] = m["size"]
    return dict(groups)

def historical_count(file, key):
    text = (LOG / file).read_text(encoding="utf-8")
    if file.endswith(".json"):
        value = json.loads(text)
        for k in key.split("."):
            value = value[k]
        return int(value)
    match = re.search(key, text)
    if not match:
        raise ValueError(f"missing result in {file}")
    return int(match[1].replace(",", ""))

def reconcile(files):
    fingerprint = hashlib.sha256(DB.read_bytes()).hexdigest()
    if fingerprint != HISTORICAL_DB_SHA256:
        raise ValueError("corpus changed; verify historical aggregate evidence before reusing it")
    groups = inventory(DB)
    owners = {p: t for t, group in groups.items() for p in group}
    final = defaultdict(dict)
    sources = defaultdict(set)
    for path in files:
        for idx, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            row = json.loads(line)
            p = row.get("puzzle_id") or row.get("puzzle") or row.get("id")
            outcome = row.get("outcome") or row.get("status") or row.get("result")
            if not isinstance(outcome, str) or not outcome or p not in owners:
                raise ValueError(f"invalid ID or outcome at {path}:{idx}: {p!r}, {outcome!r}")
            tag = owners[p]
            if tag in HISTORY or p in final[tag]:
                raise ValueError(f"overlapping final evidence: {p}")
            final[tag][p] = outcome
            source = path.resolve()
            sources[tag].add(source.relative_to(LOG).as_posix() if source.is_relative_to(LOG) else str(source))
    result = {}
    for t, group in sorted(groups.items()):
        n = len(group)
        if t in HISTORY:
            file, key = HISTORY[t]
            won = historical_count(file, key)
            if won != n:
                raise ValueError(f"{t} historical total {won} != inventory {n}")
            row = dict(evidence="historical aggregate", sources=[file], attempted=n, solved=won)
        else:
            outcomes = final[t]
            failures = {p: v for p, v in outcomes.items() if v not in {"solved", "won"}}
            row = dict(evidence="per-ID run", sources=sorted(sources[t]), attempted=len(outcomes),
                       solved=len(outcomes)-len(failures), failures=failures,
                       missing_ids=sorted(group.keys()-outcomes.keys()))
        result[t] = dict(puzzles=n, sizes=dict(sorted(Counter(group.values()).items())), **row)
    totals = {key: sum(r[key] for r in result.values()) for key in ("puzzles", "attempted", "solved")}
    return dict(corpus_sha256=fingerprint, totals=totals, rules=result)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--manifest", type=Path, help="JSON list of final JSONL paths relative to the manifest")
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()
    if args.manifest:
        refs = json.loads(args.manifest.read_text(encoding="utf-8"))
        if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
            ap.error("manifest must be a JSON array of strings")
        args.files.extend(args.manifest.parent / ref for ref in refs)
    report = reconcile(args.files)
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    print(report["totals"])
    for t, r in report["rules"].items():
        print(t, r["solved"], "/", r["puzzles"], r["evidence"])
    return int(report["totals"]["solved"] != report["totals"]["puzzles"])

if __name__ == "__main__":
    raise SystemExit(main())
