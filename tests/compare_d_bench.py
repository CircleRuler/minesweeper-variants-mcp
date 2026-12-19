"""Verify and summarize equal-budget D benchmark journals against the local corpus."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]


def summarize(path, backend, expected, budget):
    rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    ids = [row["id"] for row in rows]
    if ids != expected or len(ids) != len(set(ids)):
        raise ValueError(f"{path}: missing, extra, reordered or duplicate puzzle")
    fingerprints = {r["solver_sha256"] for r in rows}
    if len(fingerprints) != 1 or any(r["backend"] != backend or r["budget"] != budget for r in rows):
        raise ValueError(f"{path}: mixed configuration or source version")
    if any(r["outcome"] not in {"solved", "timeout", "partial-timeout"} or r["detail"] is not None
           or not 0 <= r["timeouts"] <= r["calls"] or r["calls"] <= 0 for r in rows):
        raise ValueError(f"{path}: invalid outcome, actions or diagnostic")
    times = sorted(r["seconds"] for r in rows)
    worst = max(rows, key=lambda r: r["seconds"])
    return dict(counts=dict(Counter(r["outcome"] for r in rows)), budget=budget,
                solver_sha256=fingerprints.pop(), calls=sum(r["calls"] for r in rows),
                timeout_calls=sum(r["timeouts"] for r in rows),
                timeout_ids=[r["id"] for r in rows if r["timeouts"]],
                seconds=round(sum(times), 3), median=round(median(times), 4),
                p95=round(times[(len(rows)*95+99)//100-1], 4),
                worst_puzzle=worst["id"], worst_seconds=worst["seconds"],
                worst_call=max(r["slowest_call"] for r in rows))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--legacy", type=Path, required=True)
    ap.add_argument("--native", type=Path, required=True)
    ap.add_argument("--budget", type=float, default=6.0)
    args = ap.parse_args()
    raw = (ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt").read_bytes()
    ids = [s.split("\t", 1)[0] for s in raw.decode("utf8").splitlines()
           if s.startswith("[D]") and s[3].isdigit()]
    if len(ids) != 1200 or len(set(ids)) != len(ids):
        raise ValueError("unexpected corpus roster")
    results = {backend: summarize(getattr(args, backend), backend, ids, args.budget)
               for backend in ("legacy", "native")}
    print(json.dumps(dict(corpus_sha256=hashlib.sha256(raw).hexdigest(), **results), indent=2))
    return int(results["native"]["counts"] != {"solved": len(ids)} or bool(results["native"]["timeout_ids"]))


if __name__ == "__main__":
    raise SystemExit(main())
