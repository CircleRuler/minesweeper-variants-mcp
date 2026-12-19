"""Offline MV1 C/O/S layout predicates. No clues, solution anchors or routing.

Semantics: tests/run_csolve_corpus.connected8_bounded, solvers/osolve.violates,
tests/run_ssolve_corpus.is_snake. Coordinates are (column, row).
"""


_FOUR = ((1, 0), (-1, 0), (0, 1), (0, -1))
_EIGHT = tuple((dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy)


def _edge(p, w, h):
    x, y = p
    return x in (0, w - 1) or y in (0, h - 1)


def _cells(w, h):
    return [(x, y) for y in range(h) for x in range(w)]


def _check_tag(tag):
    if tag not in ("C", "O", "S"):
        raise ValueError(f"unsupported global layout: {tag!r}")


def valid(tag, mines, w, h, total):
    """Direct full-layout check by set traversal; independent of Z3 witnesses."""
    _check_tag(tag)
    mines = set(mines)
    board = set(_cells(w, h))
    if w < 1 or h < 1 or len(mines) != total or not mines <= board:
        return False

    def reached(group, steps, seeds=None):
        seen = set(seeds if seeds is not None else list(group)[:1])
        todo = list(seen)
        while todo:
            x, y = todo.pop()
            for dx, dy in steps:
                q = x + dx, y + dy
                if q in group and q not in seen:
                    seen.add(q)
                    todo.append(q)
        return seen == group

    if tag == "C":
        return reached(mines, _EIGHT)
    if tag == "S":
        degrees = [sum((x + dx, y + dy) in mines for dx, dy in _FOUR) for x, y in mines]
        return degrees.count(1) == 2 and all(d in (1, 2) for d in degrees) and reached(mines, _FOUR)

    if not reached(board - mines, _FOUR):
        return False
    if not reached(mines, _FOUR, (p for p in mines if _edge(p, w, h))):
        return False
    for x in range(w - 1):
        for y in range(h - 1):
            a, b = (x, y) in mines, (x + 1, y) in mines
            c, d = (x, y + 1) in mines, (x + 1, y + 1) in mines
            if a == d and b == c and a != b:
                return False
    return True


def add(tag, solver, z3, v, w, h, total):
    """Constrain all board booleans (True = mine); add no numeric clues."""
    _check_tag(tag)
    cells = _cells(w, h)
    if w < 1 or h < 1 or not 0 <= total <= len(cells):
        solver.add(False)
        return
    solver.add(z3.PbEq([(v[p], 1) for p in cells], total))

    def adjacent(p, steps):
        x, y = p
        return ((x + dx, y + dy) for dx, dy in steps if 0 <= x + dx < w and 0 <= y + dy < h)

    def connected(active, size, steps, *, outside=False):
        if size == 0 or (size == 1 and not outside):
            return
        # Every non-root active cell needs an active lower-ranked neighbor.
        # Strict descent terminates. Conversely, BFS distances from the first
        # active cell (or from all active edge cells) fit these unsigned ranks.
        # The prefix condition exempts the first active cell *of each model*,
        # without requiring any particular real cell to be active.
        sort = z3.BitVecSort(max(1, (size - 1).bit_length()), ctx=solver.ctx)
        ranks = {p: z3.FreshConst(sort, "layout_rank") for p in cells}
        prior_empty = z3.BoolVal(True, ctx=solver.ctx)
        for p in cells:
            if outside and _edge(p, w, h):
                continue
            parents = [z3.And(active[q], z3.ULT(ranks[q], ranks[p])) for q in adjacent(p, steps)]
            if not outside:
                parents.append(prior_empty)
                next_empty = z3.FreshBool("layout_empty", ctx=solver.ctx)
                solver.add(next_empty == z3.And(prior_empty, z3.Not(active[p])))
                prior_empty = next_empty
            solver.add(z3.Implies(active[p], z3.Or(parents)))

    if tag == "C":
        connected(v, total, _EIGHT)
    elif tag == "O":
        connected({p: z3.Not(v[p]) for p in cells}, len(cells) - total, _FOUR)
        connected(v, total, _FOUR, outside=True)
        for x in range(w - 1):
            for y in range(h - 1):
                a, b = v[x, y], v[x + 1, y]
                c, d = v[x, y + 1], v[x + 1, y + 1]
                solver.add(z3.Or(a != d, b != c, a == b))
    else:
        if total < 2:
            solver.add(False)
            return
        connected(v, total, _FOUR)
        ends = []
        for p in cells:
            weighted = [(v[q], 1) for q in adjacent(p, _FOUR)]
            one = z3.PbEq(weighted, 1)
            solver.add(z3.Implies(v[p], z3.Or(one, z3.PbEq(weighted, 2))))
            ends.append((z3.And(v[p], one), 1))
        solver.add(z3.PbEq(ends, 2))
