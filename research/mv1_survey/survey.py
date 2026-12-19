"""Offline only. One ID per size selected before solving; never replay a live game."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "game_data/mv1/puzzle/all_puzzles_dedup.txt"
HERE = Path(__file__).resolve().parent
LAYOUTS = ("A", "B", "C", "D", "D'", "H", "O", "Q", "S", "T", "T'")
CLUES = ("M", "L", "W", "N", "X", "P", "E", "X'", "E'", "W'", "K", "#", "#'")
OLD = {("D", "X"), ("Q", "T")}
ID = re.compile(r"((?:\[[^\]]+\])+)([0-9]+)x([0-9]+)-([0-9]+)-[0-9A-Za-z]+")


def catalog(path=CORPUS):
    grouped = defaultdict(lambda: defaultdict(list))
    seen = set()
    with path.open(encoding="utf8") as fp:
        for line in fp:
            pid, *rest = line.rstrip("\r\n").split("\t")
            tags = re.findall(r"\[([^\]]+)\]", pid)
            pair = tuple(t for t in tags if not t.startswith("@"))
            if len(pair) != 2 or pair in OLD:
                continue
            m = ID.fullmatch(pid)
            if (not m or len(rest) != 2 or m[2] != m[3] or int(m[2]) not in (5,6,7,8)
                    or pid in seen or tags not in (list(pair), [*pair, "@c"])):
                raise ValueError("invalid corpus ID or field count: " + pid)
            seen.add(pid)
            grouped[pair][int(m[2])].append((pid, rest[0], int(m[4])))
    if len(grouped) != 152 or len(seen) != 119698 or any(set(x) != {5,6,7,8} for x in grouped.values()):
        raise ValueError("Unexpected corpus version; review the inventory before re-running.")
    return grouped


def select(rows):
    return min(rows, key=lambda r: (sha256(r[0].encode()).digest(), r[0]))


class PublicSolver:
    """Persistent public constraints. Receives only exposed cells, not the puzzle ID or payload."""
    def __init__(self, pair, w, total, budget):
        import z3
        import clues
        import layout_global, layout_local
        self.z, self.clues = z3, clues
        self.tag, self.w, self.budget = pair[1], w, budget
        self.s = z3.Solver()
        self.v = {(x,y):z3.Bool(f"m{x}_{y}") for y in range(w) for x in range(w)}
        self.unknown = set(self.v)
        self.s.add(z3.PbEq([(v,1) for v in self.v.values()], total))
        mod = layout_global if pair[0] in ("C", "O", "S") else layout_local
        mod.add(pair[0], self.s, z3, self.v, w, w, total)

    def expose(self, p, kind, token=None):
        self.unknown.remove(p)
        self.s.add(self.v[p] if kind == "flag" else self.z.Not(self.v[p]))
        if kind == "clue":
            self.clues.add(self.tag, token, *p, self.s, self.z, self.v, self.w, self.w)

    def step(self, board_deadline):
        z, s = self.z, self.s
        deadline = min(board_deadline, time.monotonic() + self.budget)
        def check(*assume):
            left = deadline - time.monotonic()
            if left <= 0:
                return z.unknown
            s.set(timeout=max(1,int(1000*left)))
            return s.check(*assume)
        res = check()
        if res != z.sat:
            return ("inconsistent" if res == z.unsat else "timeout"), set(), set()
        model = s.model()
        fixed = {p:z.is_true(model.eval(self.v[p],model_completion=True)) for p in sorted(self.unknown)}
        while fixed:
            flip = {p:(z.Not(self.v[p]) if b else self.v[p]) for p,b in fixed.items()}
            res = check(z.Or(list(flip.values())))
            if res == z.unsat:
                return "move", {p for p,b in fixed.items() if b}, {p for p,b in fixed.items() if not b}
            if res != z.sat:
                return "timeout", set(), set()
            model = s.model()
            fixed = {p:b for p,b in fixed.items() if not z.is_true(model.eval(flip[p],model_completion=True))}
        return "stalled", set(), set()


def replay(pair,w,rec,budget,board_budget,engine_class=PublicSolver):
    import clues
    import layout_global, layout_local
    pid, raw, total = rec
    start = time.monotonic()
    row = dict(id=pid, pair=list(pair), size=w, flags=0, reveals=0, calls=0)
    def end(status):
        return dict(row, status=status, seconds=round(time.monotonic()-start,4))
    if len(raw) != w*w or not (raw.isascii() and raw.isalpha()):
        return end("invalid-record")
    coords = [(x,y) for x in range(w) for y in range(w)]
    truth = {p for p,c in zip(coords,raw) if c.upper() == "F"}
    if len(truth) != total:
        return end("invalid-record")
    mod = layout_global if pair[0] in ("C", "O", "S") else layout_local
    try:
        if not mod.valid(pair[0],truth,w,w,total):
            return end("layout-mismatch")
        engine = engine_class(pair,w,total,budget)
        def expose(p):
            x,y = p
            code = raw[x*w+y].upper()
            if code in ("Q","F"):
                engine.expose(p, "flag" if code == "F" else "safe")
            else:
                engine.expose(p, "clue", clues.render(pair[1],code,x,y,truth,w,w))
        for p,c in zip(coords,raw):
            if c.isupper():
                expose(p)
        while engine.unknown:
            row["calls"] += 1
            status, mines, safes = engine.step(start + board_budget)
            if status != "move":
                return end(status)
            if not (mines or safes) or mines & safes or not (mines | safes) <= engine.unknown:
                return end("invalid-moves")
            if mines - truth or safes & truth:
                return end("unsafe")
            for p in sorted(mines | safes):
                expose(p)
            row["flags"] += len(mines)
            row["reveals"] += len(safes)
        if row["flags"] != raw.count("f") or row["reveals"] != sum(c.islower() and c!="f" for c in raw):
            return end("accounting-error")
        return end("solved")
    except NotImplementedError:
        return end("unsupported")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--layouts", nargs="+", choices=LAYOUTS, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--budget", type=float, default=1.5)
    ap.add_argument("--board-budget", type=float, default=8.0)
    args = ap.parse_args()
    data = catalog()
    with args.output.open("x", encoding="utf8", newline="\n") as f:
        for pair,sizes in sorted(data.items()):
            if pair[0] not in args.layouts or pair[1] not in CLUES:
                continue
            outcomes = []
            for w,rows in sorted(sizes.items()):
                row = replay(pair,w,select(rows),args.budget,args.board_budget)
                print(json.dumps(row,sort_keys=True),file=f,flush=True)
                outcomes.append(row["status"])
            print(pair,outcomes,flush=True)


if __name__ == "__main__":
    main()