"""Cross-check full MV1 journals against the local corpus (default: historical DX + QT)."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
FAMILIES = ("[D][X]", "[Q][T]")
SUPPORTED = FAMILIES + ("[Q][X]", "[T][X]")
PATTERN = re.compile("(" + "|".join(map(re.escape, SUPPORTED)) + r")([0-9]+)x([0-9]+)-([0-9]+)-[0-9]+")


def require(test, msg):
    if not test:
        raise ValueError(msg)


def audit(corpus, journals, families=FAMILIES):
    require(families and set(families) <= set(SUPPORTED) and len(families) == len(set(families)),
            "invalid family selection")
    expected = {}
    data = corpus.read_bytes()
    for line in data.splitlines():
        pid, sep, rest = line.partition(b"\t")
        pid = pid.decode("utf-8")
        m = PATTERN.fullmatch(pid)
        if not m or m[1] not in families:
            continue
        require(sep and pid not in expected and m[2] == m[3], "invalid corpus ID: " + pid)
        payload, _ = rest.split(b"\t")
        expected[pid] = (m[1], int(m[2]), int(m[4]), sha256(line).hexdigest(),
                         payload.count(b"f"), sum(97 <= c <= 122 for c in payload) - payload.count(b"f"))
    required = Counter({(p, w): 200 for p in families for w in range(5, 9)})
    require(Counter(v[:2] for v in expected.values()) == required, "unexpected corpus distribution")
    result = {p: Counter() for p in families}
    seen, budgets, journal_hashes = set(), set(), {}
    for path in journals:
        raw = path.read_bytes()
        require(raw.endswith(b"\n"), "truncated journal: " + str(path))
        require(path.name not in journal_hashes, "ambiguous journal filename")
        journal_hashes[path.name] = sha256(raw).hexdigest()
        for line in raw.splitlines():
            r = json.loads(line)
            pid = r["puzzle_id"]
            require(pid in expected and pid not in seen, "missing or duplicate source ID: " + pid)
            seen.add(pid)
            family, width, total, digest, flags, reveals = expected[pid]
            require(all(type(r[k]) is int for k in ("width", "height", "total", "remaining",
                                                      "flags", "reveals", "calls")), "invalid count: " + pid)
            require((r["pair"], r["width"], r["height"], r["total"], r["record_sha256"]) ==
                    (family, width, width, total, digest), "source mismatch: " + pid)
            require((r["outcome"], r["remaining"], r["flags"], r["reveals"]) ==
                    ("solved", 0, flags, reveals), "incomplete or incorrect action totals: " + pid)
            require(0 < r["calls"] <= flags + reveals and r["solver_statuses"] == {"complete": r["calls"]}
                    and type(r["solver_statuses"]["complete"]) is int,
                    "unproved batch or bad call count: " + pid)
            require(all(type(r[k]) in (int, float) and math.isfinite(r[k]) for k in ("seconds", "budget"))
                    and r["seconds"] >= 0 and r["budget"] > 0,
                    "invalid timing: " + pid)
            if family not in FAMILIES:
                require(r["budget"] == 6, "new family requires 6-second call budget: " + pid)
            budgets.add(r["budget"])
            result[family].update(puzzles=1, flags=flags, reveals=reveals, calls=r["calls"], seconds=r["seconds"])
    require(seen == expected.keys() and len(budgets) == 1, "missing IDs or inconsistent budgets")
    for stats in result.values():
        stats["seconds"] = round(stats["seconds"], 3)
    return dict(budget=budgets.pop(), corpus_sha256=sha256(data).hexdigest(),
                journal_sha256=journal_hashes, families=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journals", type=Path, nargs="+")
    parser.add_argument("--pair", choices=SUPPORTED, action="append",
                        help="exact family to audit (repeatable); default: historical DX and QT only")
    parser.add_argument("--corpus", type=Path,
                        default=ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt")
    args = parser.parse_args()
    print(json.dumps(audit(args.corpus, args.journals, args.pair or FAMILIES), ensure_ascii=False, indent=2))
