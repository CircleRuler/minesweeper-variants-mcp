"""Read-only audit of the original and fresh 0.8 -> 2 second [S] runs."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "logs"
PERF = LOG / "perf_s"
OLD = "3a12589c129eb2c0c48d4a35ad6d9c77a5563d6e8b5673cc9eaf221cd48a5c58"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def entries(path):
    data = path.read_bytes()
    if not data.endswith(b"\n"):
        raise ValueError(f"possibly torn last record: {path}")
    return [(i, json.loads(line)) for i, line in enumerate(data.splitlines(), 1)]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def stats(rows, expected_ids, hashes, hidden):
    grouped = defaultdict(list)
    for row in rows:
        key = row["puzzle_id"]
        require(row["record_hash"] == hashes[key], f"record hash mismatch: {key}")
        grouped[key].append(row)
    require(set(grouped) == expected_ids, "missing/extra puzzle IDs")
    for key, seq in grouped.items():
        budgets = [r["budget"] for r in seq]
        require(budgets == ([0.8, 2] if seq[0]["outcome"] == "timeout" else [0.8]),
                f"skipped/repeated attempt or invalid retry on {key}: {budgets}")
    passes = []
    for budget in (0.8, 2):
        selected = [r for r in rows if r["budget"] == budget]
        passes.append(dict(budget=budget, attempts=len(selected),
                           outcomes=dict(Counter(r["outcome"] for r in selected)),
                           calls=sum(r["calls"] or 0 for r in selected),
                           seconds=round(sum(r["seconds"] for r in selected), 3)))
    finals = [seq[-1] for seq in grouped.values()]
    solved = [r["puzzle_id"] for r in finals if r["outcome"] == "solved"]
    # A completed runner replay visits each initially hidden cell exactly once.
    return dict(unique_ids=len(grouped), passes=passes,
                final=dict(Counter(r["outcome"] for r in finals)),
                action_counts_on_solved=dict(flag=sum(hidden[k][0] for k in solved),
                                             reveal=sum(hidden[k][1] for k in solved)),
                failures=[dict(puzzle_id=r["puzzle_id"], outcome=r["outcome"])
                          for r in finals if r["outcome"] != "solved"])


def audit(scope):
    corpus = (ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt").read_bytes()
    hashes, hidden = {}, {}
    for line in corpus.decode("utf8").splitlines():
        fields = line.split("\t")
        if not re.fullmatch(r"\[S\]\d+x\d+-\d+-\d+", fields[0]):
            continue
        pid, payload, _ = fields
        require(pid not in hashes, f"duplicate corpus ID: {pid}")
        hashes[pid] = sha(line.encode())
        hidden[pid] = payload.count("f"), payload.count("o") + payload.count("q")
    require(len(hashes) == 1176, "standalone corpus changed")
    old_path = LOG / "s_full_attempts.jsonl"
    old = [(n,r) for n,r in entries(old_path) if r["source"] == OLD and r["budget"] in (0.8, 2)]
    hard = [dict(puzzle_id=r["puzzle_id"], record_hash=r["record_hash"], line=n)
            for n,r in old if r["budget"] == 2 and r["outcome"] == "timeout"]
    hard_ids = {r["puzzle_id"] for r in hard}
    require(len(hard) == len(hard_ids) == 32, "ambiguous historical selection")
    require(hard == json.loads((PERF / "historical_32.json").read_text(encoding="utf8")),
            "historical ID manifest differs from source journal")
    solver = (ROOT / "solvers/ssolve.py").read_bytes()
    runner = (ROOT / "tests/run_ssolve_corpus.py").read_bytes()
    source = sha(solver + runner)
    fresh_path = PERF / (scope + ".jsonl")
    fresh = [r for _,r in entries(fresh_path)]
    require(all(r["source"] == source for r in fresh), "fresh journal source differs")
    result = dict(corpus_sha256=sha(corpus), old_journal_sha256=sha(old_path.read_bytes()),
                  old_source=OLD, source=source, solver_sha256=sha(solver),
                  runner_sha256=sha(runner), fresh_journal_sha256=sha(fresh_path.read_bytes()),
                  old_all=stats([r for _,r in old],set(hashes),hashes,hidden),
                  old_hard=stats([r for _,r in old if r["puzzle_id"] in hard_ids],hard_ids,hashes,hidden),
                  fresh=stats(fresh, hard_ids if scope == "baseline32" else set(hashes), hashes, hidden))
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("scope", choices=("baseline32", "full1176"))
    result = audit(ap.parse_args().scope)
    print(json.dumps(result, indent=2))
    raise SystemExit(int(bool(result["fresh"]["failures"])))
