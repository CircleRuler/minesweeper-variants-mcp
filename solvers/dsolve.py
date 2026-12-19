"""Exact solver for the [D] domino variant.

Rule: every mine has exactly one orthogonally adjacent mine.  Equivalently,
the four-neighbour graph induced by mines is a collection of disjoint dominoes;
diagonal contact is allowed.  Ordinary numeric clues still count all eight neighbours; rainbow per-cell clue
types are outside this solver interface.

The solver builds the complete SAT model and proves each deduction by asking
whether the opposite value remains possible.  A timeout never becomes a claim.
"""

import time

from sat import SAT, exactly
from variant_sat_utils import _load_z3


UNKNOWN = {"#"}


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def neighbors4(x, y, w, h):
    for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h:
            yield nx, ny


def _validate_shape(grid, w, h):
    if w < 0 or h < 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("grid dimensions do not match w and h")


def _build_model(grid, w, h, total):
    """Return (SAT instance, cell variables, unknown coordinates).

    Every board cell gets a variable.  Flags and revealed cells are fixed by
    unit clauses, which lets clue and global-count constraints use one uniform
    representation.
    """
    _validate_shape(grid, w, h)

    sat = SAT()
    vars_by_cell = {
        (x, y): sat.new_var()
        for y in range(h)
        for x in range(w)
    }
    unknown = []

    def pos(cell):
        return vars_by_cell[cell] << 1

    def neg(cell):
        return pos(cell) | 1

    for y in range(h):
        for x in range(w):
            cell = (x, y)
            value = grid[y][x]
            if value in UNKNOWN:
                unknown.append(cell)
            elif value == "F":
                sat.add_clause([pos(cell)])
            else:
                # Revealed clues and empty cells are known safe.
                sat.add_clause([neg(cell)])

    # Ordinary Minesweeper clue: count mines in the eight surrounding cells.
    for y in range(h):
        for x in range(w):
            value = grid[y][x]
            if value not in "0123456789":
                continue
            around = list(neighbors8(x, y, w, h))
            exactly(sat, [pos(c) for c in around], int(value))

    # D rule, conditioned on the current cell being a mine:
    # at least one orthogonal partner, and no pair of such partners.
    for y in range(h):
        for x in range(w):
            cell = (x, y)
            adjacent = list(neighbors4(x, y, w, h))
            sat.add_clause([neg(cell), *(pos(c) for c in adjacent)])
            for i, a in enumerate(adjacent):
                for b in adjacent[i + 1:]:
                    sat.add_clause([neg(cell), neg(a), neg(b)])

    # Exact total mine count includes already flagged cells.
    exactly(sat, [pos((x, y)) for y in range(h) for x in range(w)], total)
    return sat, vars_by_cell, unknown


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return (forced_mines, forced_safes) for the current board."""
    mines, safes, _status = solve_detailed(
        grid, w, h, total, budget=budget, assume_cap=assume_cap
    )
    return mines, safes


def solve_detailed(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return deductions plus a diagnostic status for corpus regression."""
    z3 = _load_z3()
    if z3 is not None:
        return _solve_z3(z3, grid, w, h, total, budget, assume_cap)
    return _solve_legacy(grid, w, h, total, budget, assume_cap)


def _solve_z3(z3, grid, w, h, total, budget=6.0, assume_cap=64):
    """Prove the backbone of the domino model using native cardinalities."""
    _validate_shape(grid, w, h)
    cells = [(x, y) for y in range(h) for x in range(w)]
    unknown = [p for p in cells if grid[p[1]][p[0]] in UNKNOWN]
    if not unknown:
        return set(), set(), "no-unknown"
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"
    if total < 0 or total > len(cells) or total % 2:
        return set(), set(), "inconsistent"
    if budget <= 0:
        return set(), set(), "timeout"
    deadline = time.monotonic() + budget
    solver = z3.SolverFor("QF_FD")
    symbols = {p: z3.Bool(f"d_{p[0]}_{p[1]}") for p in unknown}
    flags = {p for p in cells if grid[p[1]][p[0]] == "F"}

    def count_eq(group, target):
        terms = []
        for p in group:
            if p in flags:
                target -= 1
            elif p in symbols:
                terms.append((symbols[p], 1))
        if not terms or not 0 <= target <= len(terms):
            return z3.BoolVal(not terms and target == 0)
        return z3.PbEq(terms, target)

    # Each domino covers one cell of either colour. Together these two
    # counts enforce the full mine total, including already flagged cells.
    constraints = [count_eq((p for p in cells if sum(p) % 2 == colour), total // 2)
                   for colour in (0, 1)]
    for x, y in cells:
        p = (x, y)
        if p in flags or p in symbols:
            partner = count_eq(neighbors4(x, y, w, h), 1)
            constraints.append(partner if p in flags else z3.Implies(symbols[p], partner))
        else:
            value = grid[y][x]
            if value in "0123456789":
                constraints.append(count_eq(neighbors8(x, y, w, h), int(value)))
    solver.add(*constraints)

    def check(*assumptions):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return z3.unknown
        solver.set(timeout=max(1, int(remaining * 1000)))
        return solver.check(*assumptions)

    status = check()
    if status != z3.sat:
        return set(), set(), "inconsistent" if status == z3.unsat else "timeout"
    model = solver.model()
    base = {p for p in unknown if z3.is_true(model.eval(symbols[p], model_completion=True))}
    # A satisfying alternative witnesses every changed cell as ambiguous.
    # Only UNSAT proves that *none* of the remaining cells can flip.
    flips = {p: z3.Not(symbols[p]) if p in base else symbols[p] for p in unknown}
    while flips:
        status = check(z3.Or(*flips.values()))
        if status == z3.unsat:
            return base & flips.keys(), flips.keys() - base, "complete"
        if status != z3.sat:
            return set(), set(), "timeout"
        model = solver.model()
        flips = {p: lit for p, lit in flips.items()
                 if not z3.is_true(model.eval(lit, model_completion=True))}
    return set(), set(), "no-forced"


def _solve_legacy(grid, w, h, total, budget=6.0, assume_cap=64):
    """Independently callable in-tree SAT fallback (no Z3 calls)."""
    sat, vars_by_cell, unknown = _build_model(grid, w, h, total)
    if not unknown:
        return set(), set(), "no-unknown"
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"

    deadline = time.time() + max(0.0, budget)
    result = sat.solve(deadline=deadline)
    if result is False:
        return set(), set(), "inconsistent"
    if result is None:
        return set(), set(), "timeout"

    mines, safes = set(), set()
    model = sat.model
    for cell in unknown:
        if time.time() >= deadline:
            status = "partial-timeout" if mines or safes else "timeout"
            return mines, safes, status
        var = vars_by_cell[cell]
        value = model[var]
        opposite = ((var << 1) | 1) if value == 1 else (var << 1)
        result = sat.solve([opposite], deadline=deadline)
        if result is False:
            (mines if value == 1 else safes).add(cell)
        elif result is None:
            status = "partial-timeout" if mines or safes else "timeout"
            return mines, safes, status

    if not mines and not safes:
        return mines, safes, "no-forced"
    return mines, safes, "complete"
