"""Offline, public-only proofs for the ten exceptional MV1 pairs. No file I/O."""
from functools import lru_cache
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mv1_survey"))
import special as sp
import clues

PAIRS = frozenset(sp.PAIRS)
ORTH = ((1, 0), (-1, 0), (0, 1), (0, -1))


@lru_cache(maxsize=4096)
def _pattern(kind, value, weights, slots):
    """Bit m of table is 1 iff local assignment m gives the public display."""
    table = 0
    for mask in range(1 << len(slots)):
        if kind == "W":
            ring = sum(1 << s for i, s in enumerate(slots) if mask >> i & 1)
            ok = clues._ring_value("W", ring) == value
        elif kind == "D":
            ok = not mask & 1 or (mask >> 1).bit_count() == 1
        elif kind == "Q":
            ok = mask != 0
        elif kind in ("T", "U"):
            ok = mask != (1 << len(slots)) - 1
        elif kind == "O":
            ok = mask not in (6, 9)  # row-major 2x2 alternating colors
        else:
            score = sum(n for i, n in enumerate(weights) if mask >> i & 1)
            if kind == "L+M":
                ok = abs(score - value) == 1
            else:
                ok = abs(score) == value
        if ok:
            table |= 1 << mask
    return table


@lru_cache(maxsize=9)
def _columns(n):
    return tuple(sum(1 << m for m in range(1 << n) if m >> j & 1) for j in range(n))


@lru_cache(maxsize=1024)
def _scope(kind, p, w):
    x, y = p
    if kind == "W":
        ring = [(i, (x+a, y+b)) for i, (a,b) in enumerate(clues.RING)
                if 0 <= x+a < w and 0 <= y+b < w]
        return tuple(q for i,q in ring), (), tuple(i for i,q in ring)
    cells = tuple(clues._cells(kind, x, y, w, w))
    return cells, tuple(clues._weight(kind,q) for q in cells), tuple(range(len(cells)))


@lru_cache(maxsize=128)
def _layout(pair, w):
    result = []
    def add(tag, cells):
        cells = tuple(cells)
        bits = tuple(1 << (x*w+y) for x,y in cells)
        result.append((bits, _columns(len(bits)), _pattern(tag, None, (), tuple(range(len(bits))))))
    for x in range(w):
        for y in range(w):
            if pair == sp.UW:
                for a,b in ((1,0),(0,1)):
                    if x+a < w and y+b < w:
                        add("U", ((x,y),(x+a,y+b)))
            if pair not in sp.LAY:
                continue
            if pair[1] == "D":
                add("D", [(x,y)] + [(x+a,y+b) for a,b in ORTH if 0 <= x+a < w and 0 <= y+b < w])
            if x+1 < w and y+1 < w:
                for tag in pair:
                    if tag in ("Q", "O"):
                        add(tag, ((x,y),(x,y+1),(x+1,y),(x+1,y+1)))
            if pair[1] == "T":
                for a,b in ((0,1),(1,0),(1,1),(1,-1)):
                    if x+2*a < w and 0 <= y+2*b < w:
                        add("T", ((x,y),(x+a,y+b),(x+2*a,y+2*b)))
    return tuple(result)


class Public:
    """Local necessary constraints first, exact Z3 oracle only if needed.
    The relaxation contains every legal completion. An empty support (or a
    contradicted assumption) therefore proves its opposite, without guessing.
    """
    def __init__(self, pair, w, total, budget):
        self.pair, self.w, self.total, self.budget = pair, w, total, budget
        self.full = (1 << (w*w)) - 1
        self.known_m = self.known_s = 0
        self.tables = list(_layout(pair, w))
        self.events = []
        self.exact = None

    @property
    def unknown(self):
        mask = self.full ^ (self.known_m | self.known_s)
        return {divmod(i,self.w) for i in range(self.w*self.w) if mask >> i & 1}

    def expose(self, p, kind, token=None):
        bit = 1 << (p[0]*self.w + p[1])
        if kind == "flag":
            self.known_m |= bit
        else:
            self.known_s |= bit
        if kind == "clue":
            tag, value = token
            cells, weights, slots = _scope(tag, p, self.w)
            bits = tuple(1 << (x*self.w+y) for x,y in cells)
            self.tables.append((bits, _columns(len(cells)), _pattern(tag, value, weights, slots)))
        self.events.append((p, kind, token))
        if self.exact is not None:
            self.exact.expose(p, kind, token)

    def propagate(self, mines, safes):
        while True:
            before = mines | safes
            if mines & safes or mines.bit_count() > self.total or safes.bit_count() > self.w*self.w-self.total:
                return None
            if mines.bit_count() == self.total:
                safes = self.full ^ mines
            if safes.bit_count() == self.w*self.w-self.total:
                mines = self.full ^ safes
            for bits, columns, active in self.tables:
                for bit, col in zip(bits, columns):
                    if bit & mines:
                        active &= col
                    elif bit & safes:
                        active &= ~col
                if not active:
                    return None
                for bit, col in zip(bits, columns):
                    if not (mines | safes) & bit:
                        if not active & col:
                            safes |= bit
                        elif not active & ~col:
                            mines |= bit
            if before == mines | safes:
                return mines, safes

    def moves(self, mines, safes):
        def coords(mask):
            return {divmod(i, self.w) for i in range(self.w*self.w) if mask >> i & 1}
        return "move", coords(mines & ~self.known_m), coords(safes & ~self.known_s)

    def step(self, board_end):
        end = min(board_end, time.monotonic()+self.budget)
        def stop():
            return "timeout", set(), set()
        if time.monotonic() >= end:
            return stop()
        m, s = self.known_m, self.known_s
        v = self.propagate(m, s)
        if v is None:
            return "inconsistent", set(), set()
        if v != (m,s):
            return self.moves(*v)
        # Failed-literal propagation need not finish testing every literal.
        # Bound its share of the step and reserve time for a complete solver.
        cheap_end = min(end, time.monotonic()+min(.025, max(0, end-time.monotonic())*.15))
        pending = self.full ^ (m|s)
        while pending and time.monotonic() < cheap_end:
            b = pending & -pending
            pending ^= b
            a1 = self.propagate(m|b, s)
            a0 = self.propagate(m, s|b)
            if a1 is None and a0 is None:
                return "inconsistent", set(), set()
            union = (a1 or a0) if a0 is None or a1 is None else (a1[0]&a0[0], a1[1]&a0[1])
            if union != (m,s):
                return self.moves(*union)
        if time.monotonic() >= end:
            return stop()
        if self.exact is None:
            self.exact = sp.Engine(self.pair, self.w, self.total, self.budget, cuts=True)
            for event in self.events:
                self.exact.expose(*event)
        return self.exact.step(end)


Engine = Public


def replay_special(pair, w, rec, budget=5, board_budget=30):
    """Referee. Private fields never enter Public or its solver calls."""
    start = time.monotonic()
    pid, raw, total = rec
    pair = tuple(pair)
    row = dict(id=pid, pair=list(pair), size=w, flags=0, reveals=0, calls=0)
    def done(status):
        return dict(row, status=status, seconds=round(time.monotonic()-start, 4))
    if pair not in PAIRS:
        return done("unsupported")
    alphabet = "FQ" + sp.DUAL.get(pair, "T" if pair == sp.UW else "O")
    if w <= 0 or not isinstance(raw, str) or not raw.isascii() or len(raw) != w*w or set(raw.upper())-set(alphabet):
        return done("invalid-record")
    coords = [divmod(i,w) for i in range(w*w)]
    truth = {p for p,c in zip(coords,raw) if c.upper() == "F"}
    if len(truth) != total:
        return done("invalid-record")
    if (pair == sp.UW and not sp.u_valid(truth) or pair in sp.LAY and
            not all(sp.layout_mod(t).valid(t,truth,w,w,total) for t in pair)):
        return done("layout-mismatch")
    engine = Public(pair, w, total, budget)
    unknown = set(coords)
    def expose(p):
        code = raw[p[0]*w+p[1]].upper()
        if code in "FQ":
            engine.expose(p, "flag" if code == "F" else "safe")
        else:
            engine.expose(p, "clue", sp.render(pair,code,p,truth))
        unknown.remove(p)
    for p,c in zip(coords,raw):
        if c.isupper():
            expose(p)
    while unknown:
        row["calls"] += 1
        status, mines, safes = engine.step(start+board_budget)
        if status != "move":
            return done(status)
        if not (mines or safes) or mines & safes or not (mines|safes) <= unknown:
            return done("invalid-actions")
        if mines-truth or safes&truth:
            return done("unsafe")
        for p in sorted(mines | safes):
            expose(p)
        row["flags"] += len(mines)
        row["reveals"] += len(safes)
    valid = row["flags"] == raw.count("f") and row["reveals"] == sum(c.islower() and c!="f" for c in raw)
    return done("solved" if valid else "accounting-error")
