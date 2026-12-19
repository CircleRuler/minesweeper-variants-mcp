"""Single-pass, per-ID MV1 domino benchmark; use a fresh output path per run."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import time

from run_dsolve_corpus import ROOT, dsolve, solve_record


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--backend", required=True, choices=("legacy", "native"))
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--budget", type=float, default=6.0)
    ap.add_argument("--ids", nargs="+")
    args = ap.parse_args()
    if args.backend == "native":
        from variant_sat_utils import _load_z3
        if os.environ.get("MV1_DISABLE_Z3") or _load_z3() is None or not hasattr(dsolve, "_solve_legacy"):
            ap.error("native D backend / Z3 unavailable")
    else:
        os.environ["MV1_DISABLE_Z3"] = "1"
    original = dsolve.solve_detailed
    db = ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt"
    records = [line.split("\t") for line in db.read_text(encoding="utf8").splitlines()
               if line.startswith("[D]") and line[3].isdigit()]
    names = {r[0] for r in records}
    if len(names) != 1200 or len(records) != 1200:
        ap.error("unexpected standalone D inventory")
    if args.ids:
        wanted = set(args.ids)
        if not wanted <= names:
            ap.error("unknown puzzle IDs")
        records = [r for r in records if r[0] in wanted]
    calls = []
    def measured(grid, w, h, total, **kwargs):
        start = time.perf_counter()
        mines, safes, status = original(grid, w, h, total, **kwargs)
        calls.append((time.perf_counter() - start, status))
        for x, y in mines | safes:
            if not (0 <= x < w and 0 <= y < h and grid[y][x] == "#") or mines & safes:
                raise ValueError("invalid action")
        return mines, safes, status
    dsolve.solve_detailed = measured
    args.output.parent.mkdir(parents=True, exist_ok=True)
    version = hashlib.sha256(Path(dsolve.__file__).read_bytes()).hexdigest()
    counts = Counter()
    with args.output.open("x", encoding="utf8", newline="\n") as f:
        for rec in records:
            calls.clear()
            start = time.perf_counter()
            try:
                status, _, _, detail = solve_record(rec, args.budget, 64)
            except Exception as exc:
                status, detail = "error", repr(exc)
            row = dict(id=rec[0], outcome=status, detail=detail, calls=len(calls),
                       backend=args.backend, budget=args.budget, solver_sha256=version,
                       seconds=round(time.perf_counter()-start, 6),
                       slowest_call=round(max((t for t, _ in calls), default=0), 6),
                       timeouts=sum(s in {"timeout", "partial-timeout"} for _, s in calls))
            print(json.dumps(row), file=f, flush=True)
            counts[status] += 1
    print(dict(counts))
    return int(counts["solved"] != len(records))


if __name__ == "__main__":
    raise SystemExit(main())
