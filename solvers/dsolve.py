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


def _build_model(grid, w, h, total):
    """Return (SAT instance, cell variables, unknown coordinates).

    Every board cell gets a variable.  Flags and revealed cells are fixed by
    unit clauses, which lets clue and global-count constraints use one uniform
    representation.
    """
    if w < 0 or h < 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("grid dimensions do not match w and h")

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
