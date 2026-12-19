"""Offline MV1 clue referee and public constraint encoder (no runtime solver imports).

Display evidence: tests/run_rainbow_corpora.py:_display, standalone run_[lmnepx]solve_corpus,
tests/run_prime_corpus.py:clue and solvers/wsolve.py:runs_of. The rainbow replay's
raw-code metadata is NOT public: G/L and D/E each collapse to one kind.
"""
from functools import lru_cache

BASE = dict(O="V", M="M", L="L", G="L", T="W", N="N", Z="X", S="P", I="E")
EXTRA = dict(BASE, C="N+X", B="M+X", A="M+N", D="L+M", E="L+M",
             Y="X'", H="E'", R="W'", X="K")
CARD = ((-1, 0), (1, 0), (0, -1), (0, 1))
RING = ((-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1))
KNIGHT = tuple((a, b) for a in (-2, -1, 1, 2) for b in (-2, -1, 1, 2) if abs(a*b) == 2)
RING_KINDS = ("W", "P", "W'")


def _tag(tag):
    if tag.startswith("[") and tag.endswith("]"):
        return tag[1:-1].replace("][", "+")
    return tag


def _allowed(tag, kind):
    if tag in ("#", "#'"):
        return kind in (BASE if tag == "#" else EXTRA).values()
    return tag == kind and kind in EXTRA.values()


def _cells(kind, x, y, w, h):
    if kind in ("X", "N+X", "M+X"):
        offsets = [(d*a, d*b) for d in (1, 2) for a, b in CARD]
    elif kind == "X'":
        offsets = CARD
    elif kind == "K":
        offsets = KNIGHT
    else:
        offsets = RING
    return [(x+a, y+b) for a, b in offsets if 0 <= x+a < w and 0 <= y+b < h]


def _weight(kind, p):
    odd = sum(p) % 2
    if kind in ("M", "M+X", "L+M"):
        return 1 + odd
    if kind == "M+N":
        return 1 - 3*odd
    if kind in ("N", "N+X"):
        return 1 - 2*odd
    return 1


def _ray(x, y, dx, dy, w, h):
    x, y = x+dx, y+dy
    while 0 <= x < w and 0 <= y < h:
        yield (x, y)
        x, y = x+dx, y+dy


def _runs(mask):
    if mask == 255:
        return (8,)
    lengths = []
    for i in range(8):
        if mask >> i & 1 and not mask >> ((i-1)%8) & 1:
            n = 1
            while mask >> ((i+n)%8) & 1:
                n += 1
            lengths.append(n)
    return tuple(sorted(lengths))


def _ring_value(kind, mask):
    runs = _runs(mask)
    if kind == "W":
        return runs or (0,)
    return len(runs) if kind == "P" else max(runs, default=0)


def render(tag, code, x, y, mines, w, h):
    """Referee only. Return immutable (public kind, displayed number/run-list)."""
    tag, code = _tag(tag), code.upper()
    kind = EXTRA.get(code)
    if kind is None or not _allowed(tag, kind):
        raise NotImplementedError("unverified clue code for rule")
    if not (0 <= x < w and 0 <= y < h) or (x, y) in mines:
        raise ValueError("expected an in-bounds safe clue")
    if kind in RING_KINDS:
        mask = sum(1 << i for i, (a,b) in enumerate(RING) if (x+a,y+b) in mines)
        value = _ring_value(kind, mask)
    elif kind in ("E", "E'"):
        value = int(kind == "E")
        for dx, dy in CARD:
            for p in _ray(x,y,dx,dy,w,h):
                if p in mines:
                    break
                value += -1 if kind == "E'" and dy else 1
    else:
        score = sum(_weight(kind,p) for p in _cells(kind,x,y,w,h) if p in mines)
        if kind in ("L", "L+M"):
            value = score + 1 if code in ("G", "D") else abs(score-1)
        else:
            value = abs(score) if kind in ("N", "N+X", "M+N") else score
    return (kind, value)


@lru_cache(maxsize=256)
def _matching_masks(kind, value, occupied):
    return tuple(m for m in range(256) if m & ~occupied == 0 and _ring_value(kind,m) == value)


def _pb_eq(z, terms, target):
    """Convert signed literal weights to positive weights for Z3's PB solver."""
    adjusted, shift = [], 0
    for bit, weight in terms:
        if weight < 0:
            bit, weight = z.Not(bit), -weight
            shift += weight
        adjusted.append((bit,weight))
    target += shift
    if not adjusted:
        return z.BoolVal(target == 0)
    if target < 0 or target > sum(weight for _,weight in adjusted):
        return z.BoolVal(False)
    return z.PbEq(adjusted, target)


def add(tag, token, x, y, solver, z3, v, w, h):
    """Add a visible clue to a board of Booleans v[x,y] (True means mine)."""
    tag = _tag(tag)
    if type(token) is not tuple or len(token) != 2:
        raise ValueError("expected public (kind, value)")
    kind, value = token
    if not _allowed(tag,kind):
        raise NotImplementedError("unverified public clue kind for rule")
    if kind == "W":
        if type(value) is not tuple or not value or not all(type(n) is int for n in value):
            raise ValueError("expected public run-list")
    elif type(value) is not int:
        raise ValueError("expected public number")
    z = z3
    if kind in RING_KINDS:
        ring = [(i,v[x+a,y+b]) for i,(a,b) in enumerate(RING)
                if 0 <= x+a < w and 0 <= y+b < h]
        occupied = sum(1 << i for i,_ in ring)
        patterns = [z.And([bit if mask >> i & 1 else z.Not(bit) for i,bit in ring])
                    for mask in _matching_masks(kind,value,occupied)]
        formula = z.Or(patterns)
    elif kind in ("E", "E'"):
        terms = []
        for dx, dy in CARD:
            prefix = []
            for p in _ray(x,y,dx,dy,w,h):
                prefix.append(z.Not(v[p]))
                terms.append((z.And(prefix), -1 if kind == "E'" and dy else 1))
        formula = _pb_eq(z,terms,value-int(kind == "E"))
    else:
        terms = [(v[p],_weight(kind,p)) for p in _cells(kind,x,y,w,h)]
        if kind in ("L", "L+M"):
            # For nonnegative n and display d, d=n+1 or d=abs(n-1)
            # is equivalent to n in {d-1,d+1}, provided d >= 0.
            targets = (value-1,value+1) if value >= 0 else ()
        elif kind in ("N", "N+X", "M+N"):
            targets = {value,-value} if value >= 0 else ()
        else:
            targets = (value,)
        formula = z.Or([_pb_eq(z,terms,k) for k in targets])
    solver.add(z.Not(v[x,y]), formula)
