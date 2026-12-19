"""Exact solver for standalone MV1 [B] (balanced rows and columns).

Every row contains total / height mines and every column total / width.
Numeric clues count the ordinary eight neighbours. Each returned deduction is
proved by making the opposite assumption in the complete SAT model.
"""
import time

from sat import SAT, exactly


DIGITS = frozenset("0123456789")


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def _build_model(grid, w, h, total):
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("grid dimensions do not match positive w and h")
    if not isinstance(total, int):
        raise ValueError("total must be an integer")

    sat = SAT()
    variables = {(x, y): sat.new_var() for y in range(h) for x in range(w)}
    unknown = []
    for (x, y), var in variables.items():
        value = grid[y][x]
        if value == "#":
            unknown.append((x, y))
        else:
            # Flags are fixed mines; every revealed clue (including Q) is safe.
            sat.add_clause([(var << 1) if value == "F" else ((var << 1) | 1)])

    if total < 0 or total > w * h or total % w or total % h:
        sat.ok = False
        return sat, variables, unknown

    def count(cells, target):
        cells = list(cells)
        flags = sum(grid[y][x] == "F" for x, y in cells)
        lits = [variables[(x, y)] << 1 for x, y in cells if grid[y][x] == "#"]
        exactly(sat, lits, target - flags)

    # Both sets of counts matter. They also imply the exact global total.
    for y in range(h):
        count(((x, y) for x in range(w)), total // h)
    for x in range(w):
        count(((x, y) for y in range(h)), total // w)
    for y in range(h):
        for x in range(w):
            if grid[y][x] in DIGITS:
                count(neighbors8(x, y, w, h), int(grid[y][x]))
    return sat, variables, unknown


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return (forced_mines, forced_safes) using only visible board data."""
    mines, safes, _status = solve_detailed(grid, w, h, total, budget, assume_cap)
    return mines, safes


def solve_detailed(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return deductions and a diagnostic status; a timeout proves nothing."""
    deadline = time.time() + max(0.0, budget)
    sat, variables, unknown = _build_model(grid, w, h, total)
    if not sat.ok:
        return set(), set(), "inconsistent"
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"
    if time.time() >= deadline:
        return set(), set(), "timeout"
    result = sat.solve(deadline=deadline)
    if result is False:
        return set(), set(), "inconsistent"
    if result is None:
        return set(), set(), "timeout"
    if not unknown:
        return set(), set(), "no-unknown"

    model = sat.model
    mines, safes = set(), set()
    for cell in unknown:
        if time.time() >= deadline:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
        var = variables[cell]
        value = model[var]
        opposite = ((var << 1) | 1) if value == 1 else (var << 1)
        result = sat.solve([opposite], deadline=deadline)
        if result is False:
            (mines if value == 1 else safes).add(cell)
        elif result is None:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
    return mines, safes, "complete" if mines or safes else "no-forced"
