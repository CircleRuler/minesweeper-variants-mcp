"""Local MV1 layout rules in encoded (x, y) coordinates; no clue semantics.

References: solvers/{ahksolve,bsolve,dsolve,qsolve,tsolve,prime_solvers}.py.
The caller adds the total and fixed squares. Only B itself uses total.
"""
from itertools import combinations


SUPPORTED = frozenset(("A", "B", "D", "D'", "H", "Q", "T", "T'"))
_ORTH = ((1, 0), (-1, 0), (0, 1), (0, -1))
_LINES = ((1, 0), (0, 1), (1, 1), (1, -1))


def _segments(v, directions, length):
    for x, y in v:
        for dx, dy in directions:
            if (x + (length - 1)*dx, y + (length - 1)*dy) in v:
                yield tuple((x + i*dx, y + i*dy) for i in range(length))


def add(tag, solver, z3, v, w, h, total):
    """Constrain a full positive rectangular board of Boolean mine variables."""
    if tag not in SUPPORTED:
        raise NotImplementedError(tag)
    if tag == "B":
        if not 0 <= total <= w*h or total % w or total % h:
            solver.add(False)
            return
        for y in range(h):
            solver.add(z3.PbEq([(v[x, y], 1) for x in range(w)], total // h))
        for x in range(w):
            solver.add(z3.PbEq([(v[x, y], 1) for y in range(h)], total // w))
    elif tag == "Q":
        for x in range(w - 1):
            for y in range(h - 1):
                solver.add(z3.Or(v[x, y], v[x+1, y], v[x, y+1], v[x+1, y+1]))
    elif tag == "D":
        for (x, y), mine in v.items():
            near = [(v[x+dx, y+dy], 1) for dx, dy in _ORTH if (x+dx, y+dy) in v]
            solver.add(z3.Implies(mine, z3.PbEq(near, 1) if near else False))
    elif tag == "T'":
        covering = {c: [] for c in v}
        for line in _segments(v, _LINES, 3):
            witness = z3.And([v[c] for c in line])
            for c in line:
                covering[c].append(witness)
        for c in v:
            solver.add(z3.Implies(v[c], z3.Or(covering[c]) if covering[c] else False))
    else:
        # Each pattern is forbidden in every translation fitting on the board.
        # For D', diagonal exclusion also eliminates all bends and branches.
        patterns = {
            "A": [(((1, 2), (1, -2), (2, 1), (2, -1)), 2)],
            "H": [(((0, 1),), 2)],
            "D'": [(((1, 1), (1, -1)), 2), (((1, 0), (0, 1)), 5)],
            "T": [(_LINES, 3)],
        }
        for directions, n in patterns[tag]:
            for segment in _segments(v, directions, n):
                solver.add(z3.Or([z3.Not(v[c]) for c in segment]))


def valid(tag, mines, w, h, total):
    """Check a concrete layout without calling Z3 or the symbolic encoder."""
    if tag not in SUPPORTED:
        raise NotImplementedError(tag)
    if tag == "B":
        return (all(sum(y == row for x, y in mines)*h == total for row in range(h))
                and all(sum(x == col for x, y in mines)*w == total for col in range(w)))
    if tag == "A":
        return not any(abs(x-u)*abs(y-v) == 2
                       for (x, y), (u, v) in combinations(mines, 2))
    if tag == "H":
        return all((x, y-1) not in mines for x, y in mines)
    if tag == "Q":
        covered = {(x-dx, y-dy) for x, y in mines for dx in (0, 1) for dy in (0, 1)}
        return all((x, y) in covered for x in range(w-1) for y in range(h-1))
    if tag == "D":
        return all(sum(abs(x-u) + abs(y-v) == 1 for u, v in mines) == 1
                   for x, y in mines)
    if tag == "D'":
        # Independent component definition: each eight-connected component is
        # straight and has length 1..4. This tests separation as well as shape.
        left = set(mines)
        while left:
            ship = [left.pop()]
            for x, y in ship:
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        p = (x+dx, y+dy)
                        if p in left:
                            ship.append(p)
                            left.remove(p)
            if len(ship) > 4 or (len({x for x, y in ship}) > 1 and
                                 len({y for x, y in ship}) > 1):
                return False
        return True
    # A mine lies in a triple iff some axis has a contiguous run of length
    # at least three through it. Count at most two neighbours on either side.
    def in_run(x, y):
        for dx, dy in _LINES:
            n = 1
            for sign in (-1, 1):
                for k in (1, 2):
                    if (x+sign*k*dx, y+sign*k*dy) not in mines:
                        break
                    n += 1
            if n >= 3:
                return True
        return False
    membership = (in_run(x, y) for x, y in mines)
    return not any(membership) if tag == "T" else all(membership)
