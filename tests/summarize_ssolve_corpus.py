"""Audit and compact a standalone [S] attempt journal against the exact corpus."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

import run_ssolve_corpus as runner


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def compact(corpus, journal, final, summary, include_source=()):
    rows = runner.load_records(corpus)
    hashes = {r[0]: sha256("\t".join(r).encode()) for r in rows}
    if not rows or len(hashes) != len(rows):
        raise ValueError("empty corpus or duplicate IDs")
    solver_bytes = Path(runner.ssolve.__file__).read_bytes()
    runner_bytes = Path(runner.__file__).read_bytes()
    source = sha256(solver_bytes + runner_bytes)
    accepted_sources = {source, *include_source}
    best = {}
    attempts = Counter()
    durations = []
    for line_number, line in enumerate(journal.read_text(encoding="utf-8").splitlines(), 1):
        a = json.loads(line)
        if a["source"] not in accepted_sources:
            continue
        pid = a["puzzle_id"]
        if hashes.get(pid) != a["record_hash"]:
            raise ValueError(f"stale record or extra ID at journal line {line_number}: {pid}")
        outcome = a["outcome"]
        if outcome in ("unsafe", "invalid-actions"):
            raise ValueError(f"unsafe attempt must not be masked: line {line_number}")
        durations.append(a["seconds"])
        attempts[outcome] += 1
        if pid not in best or best[pid]["outcome"] != "solved":
            best[pid] = dict(a, journal_line=line_number)
    missing = hashes.keys() - best.keys()
    if missing:
        raise ValueError(f"{len(missing)} IDs missing from source-matched journal")
    by_size = defaultdict(Counter)
    for pid in hashes:
        by_size[pid.split("-")[0][3:]][best[pid]["outcome"]] += 1
    data = dict(corpus_sha256=sha256(corpus.read_bytes()), solver_sha256=sha256(solver_bytes),
                runner_sha256=sha256(runner_bytes), journal_sha256=sha256(journal.read_bytes()),
                current_source=source, accepted_sources=sorted(accepted_sources),
                chosen_by_source=dict(Counter(a["source"] for a in best.values())), unique_ids=len(best), by_size=dict(by_size), attempts=dict(attempts),
                attempt_seconds=round(sum(durations),3), winning_calls=sum(a["calls"] for a in best.values() if a["outcome"]=="solved"))
    for path, content in [(final, "".join(json.dumps(best[pid])+"\n" for pid in hashes)),
                          (summary, json.dumps(data, indent=2)+"\n")]:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8", newline="\n")
        tmp.replace(path)
    return data


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--journal", type=Path, default=runner.ROOT / "logs/s_full_attempts.jsonl")
    ap.add_argument("--final", type=Path, default=runner.ROOT / "logs/s_full_final.jsonl")
    ap.add_argument("--summary", type=Path, default=runner.ROOT / "logs/s_full_summary.json")
    ap.add_argument("--include-source", action="append", default=[],
                    help="also accept this explicitly reviewed prior solver+runner fingerprint")
    args = ap.parse_args()
    result = compact(runner.ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt",
                     args.journal, args.final, args.summary, args.include_source)
    print(json.dumps(result, indent=2))
    raise SystemExit(any(set(v) != {"solved"} for v in result["by_size"].values()))