"""Cross-check final standalone A/H/K journals against the independent MV1 ID roster."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def main():
    with (ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt").open(encoding="utf-8") as f:
        roster = {}
        for line in f:
            line = line.rstrip("\r\n")
            pid = line.split("\t", 1)[0]
            match = re.fullmatch(r"\[([AHK])\](\d+x\d+)-\d+-\d+", pid)
            if match:
                if pid in roster:
                    raise ValueError(f"duplicate corpus ID: {pid}")
                roster[pid] = (match[1], match[2], hashlib.sha256(line.encode()).hexdigest())
    expected_source = hashlib.sha256(b"".join((ROOT / p).read_bytes() for p in (
        "tests/run_ahksolve_corpus.py", "solvers/ahksolve.py",
        "solvers/sat.py", "solvers/variant_sat_utils.py"))).hexdigest()
    for tag in "AHK":
        file = ROOT / f"logs/ahk_{tag}_full.jsonl"
        rows = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]
        ids = {r["puzzle_id"] for r in rows}
        expected = {pid for pid, (v, _, _) in roster.items() if v == tag}
        if ids != expected or len(ids) != len(rows):
            raise ValueError(f"{tag}: roster mismatch or duplicate row")
        sizes = Counter()
        for r in rows:
            pid = r["puzzle_id"]
            v, size, h = roster[pid]
            if not (r["outcome"] == "solved" and r["detail"] is None and r["calls"] > 0
                    and size == r["size"] and h == r["record_hash"] and r["source"] == expected_source):
                raise ValueError(f"{pid}: invalid evidence")
            sizes[size] += 1
        summary = json.loads(file.with_suffix(".summary.json").read_text(encoding="utf-8"))
        if not (sizes == {f"{n}x{n}": 200 for n in range(5, 9)}
                and summary["by_size"] == {s:{"solved": n} for s, n in sizes.items()}
                and summary["records"] == summary["expected"] == len(ids)
                and summary["outcomes"] == {"solved": len(ids)} and not summary["not_solved_ids"]
                and summary["total_calls"] == sum(r["calls"] for r in rows)
                and summary["source"] == expected_source
                and set(summary["any_timeout_ids"]) == {r["puzzle_id"] for r in rows if r["any_timeout"]}):
            raise ValueError(f"{tag}: summary/size evidence mismatch")
        print(f"[{tag}] {len(ids)} unique truth-checked solved; sizes={dict(sorted(sizes.items()))}; "
              f"calls={summary['total_calls']}; timeouts={len(summary['any_timeout_ids'])}; "
              f"seconds={summary['solve_seconds']}")
    print(f"PASS: {len(roster)} records matched independent corpus roster and current source files.")


if __name__ == "__main__":
    main()
