"""Exact joint MV1 models: [D][X], [Q][T], [Q][X] and [T][X].

Only the visible grid is used. F is fixed mine, # is unknown, Q and _ are
revealed safe without a numeric clue. All coordinates are (column, row).
"""
import time

from dsolve import neighbors4, neighbors8
from tsolve import all_triples
from variant_sat_utils import _load_z3
from xsolve import cross_cells


def _empty(status):
    return set(), set(), status


def _valid(grid, w, h, total, pair, budget):
    if (pair not in ("[D][X]", "[Q][T]", "[Q][X]", "[T][X]") or type(w) is not int or w <= 0
            or type(h) is not int or h <= 0 or type(total) is not int
            or type(budget) not in (int, float) or not -1e300 <= budget <= 1e300):
        return False
    if not isinstance(grid, (list, tuple)) or len(grid) != h:
        return False
    for row in grid:
        if not isinstance(row, (list, tuple, str)) or len(row) != w:
            return False
        for v in row:
            if not isinstance(v, str) or not (v in ("#", "F", "Q", "_")
                    or (v.isascii() and v.isdecimal())):
                return False
    return True


def _build(z3, grid, w, h, total, pair):
    cells = [(x, y) for y in range(h) for x in range(w)]
    var = {p: z3.Bool("p%d_%d" % p) for p in cells if grid[p[1]][p[0]] == "#"}
    neg = {p: z3.Not(v) for p, v in var.items()}
    flags = {p for p in cells if grid[p[1]][p[0]] == "F"}
    clauses = []

    def count_eq(group, target):
        terms = []
        for p in group:
            if p in flags:
                target -= 1
            elif p in var:
                terms.append((var[p], 1))
        if not terms or not 0 <= target <= len(terms):
            return z3.BoolVal(not terms and target == 0)
        return z3.PbEq(terms, target)

    if pair == "[D][X]":
        # Each domino has one cell of either colour; these counts imply total.
        for color in (0, 1):
            clauses.append(count_eq((p for p in cells if sum(p) % 2 == color), total // 2))
        for p in (*var, *flags):
            partner = count_eq(neighbors4(*p, w, h), 1)
            clauses.append(partner if p in flags else z3.Implies(var[p], partner))
    else:
        clauses.append(count_eq(cells, total))

    if pair in ("[Q][T]", "[Q][X]"):
        for y in range(h - 1):
            for x in range(w - 1):
                square = ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))
                if not any(p in flags for p in square):
                    clauses.append(z3.Or([var[p] for p in square if p in var]))

    if pair in ("[Q][T]", "[T][X]"):
        for triple in all_triples(w, h):
            if all(p in var or p in flags for p in triple):
                clauses.append(z3.Or([neg[p] for p in triple if p in var]))

    clue_region = neighbors8 if pair == "[Q][T]" else cross_cells

    for x, y in cells:
        v = grid[y][x]
        if v.isdecimal():
            # Both clue regions have at most eight possible mines. Avoid
            # converting arbitrary-length input with int().
            n = v.lstrip("0") or "0"
            clauses.append(count_eq(clue_region(x, y, w, h), int(n) if len(n) == 1 else 9))

    solver = z3.SolverFor("QF_FD")
    solver.add(*clauses)
    return solver, var, neg


def _backbone(z3, solver, var, neg, deadline):
    def check(*assumptions):
        left = deadline - time.monotonic()
        if left <= 0:
            return z3.unknown
        solver.set(timeout=max(1, int(min(left, 2_000_000) * 1000)))
        return solver.check(*assumptions)

    result = check()
    if result != z3.sat:
        return _empty("inconsistent" if result == z3.unsat else "timeout")
    if not var:
        return _empty("no-unknown")

    def true(model, literal):
        return z3.is_true(model.eval(literal, model_completion=True))

    model = solver.model()
    base = {p for p, v in var.items() if true(model, v)}
    flips = {p: neg[p] if p in base else v for p, v in var.items()}
    # A witness eliminates all flipped candidates at once. Only UNSAT can
    # establish that every remaining candidate is fixed to its base value.
    while flips:
        result = check(z3.Or(list(flips.values())))
        if result == z3.unsat:
            return flips.keys() & base, flips.keys() - base, "complete"
        if result != z3.sat:
            return _empty("timeout")
        model = solver.model()
        flips = {p: lit for p, lit in flips.items() if not true(model, lit)}
    return _empty("no-forced")


def solve_detailed(grid, w, h, total, pair, budget=6.0):
    """Return (forced mines, forced safes, status); never act on a timeout."""
    if not _valid(grid, w, h, total, pair, budget):
        return _empty("malformed")
    if budget <= 0:
        return _empty("timeout")
    deadline = time.monotonic() + budget
    if not 0 <= total <= w * h or (pair == "[D][X]" and total % 2):
        return _empty("inconsistent")
    z3 = _load_z3()
    if z3 is None:
        return _empty("no-backend")
    return _backbone(z3, *_build(z3, grid, w, h, total, pair), deadline)
