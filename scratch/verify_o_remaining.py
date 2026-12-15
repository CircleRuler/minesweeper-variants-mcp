"""Validate the O corpus remaining after the verified 120-case baseline.

Run: python -B scratch/verify_o_remaining.py --workers 4
Results and solver/input hashes are flushed to logs after every completed case.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import time
import traceback

import verify_o_offline as verify

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = [ROOT / "solvers/osolve.py", ROOT / "solvers/sat.py",
                ROOT / "scratch/verify_o_offline.py", Path(__file__)]


def hashes():
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in SOURCE_FILES + [verify.PUZZLE_FILE]}


def run_case(case):
    pid, w, h, total, body = case
    started = time.perf_counter()
    try:
        result = verify.play_one(body, w, h, total, budget=60.0, total_budget=200.0)
    except Exception as exc:
        result = {"error": f"{type(exc).__name__}: {exc}",
                  "traceback": traceback.format_exc()}
    status = ("error" if result.get("error") else "timeout" if result.get("timeout")
              else "stuck" if result.get("stuck") else "won" if result.get("won")
              else "error")
    if status == "error" and not result.get("error"):
        result["error"] = "Unexpected regression result"
    return {"puzzle": pid, "width": w, "height": h, "status": status,
            "elapsed": time.perf_counter() - started, "result": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--baseline", type=Path,
                        default=ROOT / "logs/o_2026-12-15_120_retry.log")
    parser.add_argument("--output-prefix", type=Path,
                        default=ROOT / "logs/o_2026-12-15_remaining1080")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    corpus = verify.load_puzzles(300)
    all_ids = {case[0] for case in corpus}
    assert len(corpus) == len(all_ids) == 1200, "Expected 1,200 unique O cases"
    assert Counter((c[1], c[2]) for c in corpus) == {(n, n): 300 for n in (5, 6, 7, 8)}
    baseline_text = args.baseline.read_text(encoding="utf-8-sig")
    baseline_ids = re.findall(r"^✅ (\[O\]\d+x\d+-\d+-\d+):", baseline_text, re.MULTILINE)
    assert len(baseline_ids) == len(set(baseline_ids)) == 120
    assert set(baseline_ids) <= all_ids
    assert set(baseline_ids) == {case[0] for case in verify.load_puzzles(30)}
    assert "通关 120   卡住 0   超时 0   误判 0" in baseline_text
    remaining = [case for case in corpus if case[0] not in set(baseline_ids)]
    assert len(remaining) == 1080

    # Interleave sizes so slow 8x8 cases start early while short cases keep moving.
    groups = defaultdict(list)
    for case in remaining:
        groups[case[1]].append(case)
    remaining = [groups[size][index] for index in range(270)
                 for size in (8, 7, 6, 5)]
    prefix = args.output_prefix.resolve()
    prefix.parent.mkdir(parents=True, exist_ok=True)
    paths = {name: Path(str(prefix) + suffix) for name, suffix in
             (("manifest", ".manifest.json"), ("records", ".jsonl"),
              ("log", ".log"), ("summary", ".summary.json"))}
    fingerprint = hashes()
    manifest = {"format_version": 1, "source_sha256": fingerprint,
                "baseline": str(args.baseline.resolve()),
                "baseline_sha256": hashlib.sha256(args.baseline.read_bytes()).hexdigest(),
                "baseline_ids": baseline_ids, "remaining_ids": [case[0] for case in remaining],
                "per_case_budget_seconds": 200, "solver_budget_seconds": 60,
                "workers": args.workers}
    records = {}
    if args.resume:
        previous = json.loads(paths["manifest"].read_text(encoding="utf-8"))
        previous.pop("started_at", None)
        assert previous == manifest, "Resume inputs or solver differ from manifest"
        for line in paths["records"].read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            assert record["puzzle"] not in records
            records[record["puzzle"]] = record
        assert set(records) <= set(manifest["remaining_ids"])
        assert not any(r["status"] == "error" for r in records.values())
    else:
        assert not any(path.exists() for path in paths.values()), "Use a new prefix or --resume"
        manifest["started_at"] = datetime.now().astimezone().isoformat()
        # Timestamp is descriptive; the input identity used for resume is stable.
        paths["manifest"].write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    started = time.perf_counter()
    stop_on_error = False
    log_mode = "a" if args.resume else "w"
    with paths["log"].open(log_mode, encoding="utf-8", buffering=1) as log, \
            paths["records"].open(log_mode, encoding="utf-8", buffering=1) as output:
        def emit(text):
            print(text, flush=True)
            log.write(text + "\n")

        emit(f"O corpus: baseline=120, remaining=1080, workers={args.workers}, budget=200s/case")
        cases = [case for case in remaining if case[0] not in records]
        executor = ProcessPoolExecutor(max_workers=args.workers)
        pending = {executor.submit(run_case, case): case[0] for case in cases}
        last_heartbeat = time.perf_counter()
        try:
            while pending:
                done, _ = wait(pending, timeout=10, return_when=FIRST_COMPLETED)
                if not done and time.perf_counter() - last_heartbeat >= 30:
                    counts = Counter(r["status"] for r in records.values())
                    emit(f"Running: {len(records)}/1080 complete; {dict(counts)}; wall={time.perf_counter()-started:.0f}s")
                    last_heartbeat = time.perf_counter()
                for future in done:
                    pid = pending.pop(future)
                    record = future.result()
                    assert record["puzzle"] == pid and pid not in records
                    records[pid] = record
                    output.write(json.dumps(record, ensure_ascii=False) + "\n")
                    result = record["result"]
                    emit(f"[{len(records)}/1080] {record['status'].upper()} {pid} "
                         f"rounds={result.get('rounds', '?')} left={result.get('left', 0)} "
                         f"t={record['elapsed']:.3f}s")
                    if record["status"] == "error":
                        emit(json.dumps(record, ensure_ascii=False))
                        stop_on_error = True
                        break
                if stop_on_error:
                    for future in pending:
                        future.cancel()
                    executor.terminate_workers()
                    break
        finally:
            if not stop_on_error:
                executor.shutdown(wait=True, cancel_futures=True)

        counts = Counter(r["status"] for r in records.values())
        per_size = {}
        for size in (5, 6, 7, 8):
            group = Counter(r["status"] for r in records.values() if r["width"] == size)
            per_size[f"{size}x{size}"] = {"baseline_won": 30, "remaining": dict(group),
                                         "combined_won": 30 + group["won"]}
        summary = {"baseline_won": 120, "remaining_total": 1080,
                   "remaining_tested": len(records), "remaining_results": dict(counts),
                   "combined_tested": 120 + len(records), "combined_won": 120 + counts["won"],
                   "wall_seconds_this_run": time.perf_counter() - started,
                   "case_seconds": sum(r["elapsed"] for r in records.values()),
                   "per_size": per_size, "source_unchanged": hashes() == fingerprint,
                   "failures": [r for r in records.values() if r["status"] != "won"],
                   "slowest": sorted(records.values(), key=lambda r: r["elapsed"], reverse=True)[:10]}
        paths["summary"].write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        emit("SUMMARY " + json.dumps({k: v for k, v in summary.items() if k not in ("slowest", "failures")}, ensure_ascii=False))
    if stop_on_error or not summary["source_unchanged"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
