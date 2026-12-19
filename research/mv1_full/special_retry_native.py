"""Retry-only C/O + D/Q/T backend. No IDs or private records in Engine."""
from pathlib import Path
import sys
import time

SURVEY = Path(__file__).resolve().parent.parent / "mv1_survey"
if str(SURVEY) not in sys.path:
    sys.path.insert(0, str(SURVEY))

import special
import fast_local
import fast_global_v2

LABEL = "special-native-v2"
PAIRS = frozenset(special.LAY)


class Engine(fast_global_v2.Engine):
    """The native graph and second layout constrain *the same* mine bits."""
    def __init__(self, pair, w, total, budget):
        pair = tuple(pair)
        if pair not in PAIRS:
            raise NotImplementedError(pair)
        # Superclass sets the graph type from pair[0]; only V clues are public.
        super().__init__((pair[0], "V"), w, total, budget)
        tables, counts, lines, clauses = fast_local.layout(pair[1], w, total)
        # No mutated cached layout lists. D/Q/T have only the shared total
        # as a count; retaining both identical totals is harmless.
        self.t = self.t + tables
        self.k = self.k + counts
        self.l = self.l + lines
        self.c = self.c + clauses
        self.dirty = True


def replay_special(pair, w, rec, budget, board_budget):
    """Private referee; incompatible records fail closed, no output payloads."""
    start = time.monotonic()
    pid, raw, total = rec
    pair = tuple(pair)
    row = dict(id=pid, pair=list(pair), size=w, flags=0, reveals=0, calls=0)
    def end(status):
        return dict(row, status=status, seconds=round(time.monotonic()-start,4))
    if pair not in PAIRS:
        return end("unsupported")
    if (not 1 <= w <= 8 or not isinstance(raw,str) or not raw.isascii()
            or len(raw) != w*w or set(raw.upper()) - set("FQO")):
        return end("invalid-record")
    coords = tuple(divmod(i,w) for i in range(w*w))
    truth = {p for p,c in zip(coords,raw) if c.upper() == "F"}
    if len(truth) != total:
        return end("invalid-record")
    if not all(special.layout_mod(k).valid(k,truth,w,w,total) for k in pair):
        return end("layout-mismatch")
    engine = Engine(pair,w,total,budget)
    unknown = set(coords)
    def expose(p):
        code = raw[p[0]*w+p[1]].upper()
        if code == "O":
            engine.expose(p,"clue",special.render(pair,code,p,truth))
        else:
            engine.expose(p,"flag" if code == "F" else "safe")
        unknown.remove(p)
    for p,c in zip(coords,raw):
        if c.isupper():
            expose(p)
    while unknown:
        row["calls"] += 1
        status, flags, opens = engine.step(start+board_budget)
        if status != "move":
            return end(status)
        if not (flags or opens) or flags & opens or not (flags | opens) <= unknown:
            return end("invalid-actions")
        if flags-truth or opens & truth:
            return end("unsafe")
        for p in sorted(flags | opens):
            expose(p)
        row["flags"] += len(flags)
        row["reveals"] += len(opens)
    if row["flags"] != raw.count("f") or row["reveals"] != sum(c.islower() and c!="f" for c in raw):
        return end("accounting-error")
    return end("solved")
