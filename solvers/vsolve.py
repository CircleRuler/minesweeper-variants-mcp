"""Exact SAT solver for standalone MV1 [V] (ordinary Minesweeper).

[V] uses the standard eight-neighbour clue rule plus the exact global mine
count. Every returned action is proved by checking the opposite assignment, so
this module never guesses."""

import time

from sat import exactly
from variant_sat_utils import build_board, force_from_model, force_from_model_z3


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def _build_model(grid, w, h, total):
    sat, variables, unknown = build_board(grid, w, h, total)
    for y in range(h):
        for x in range(w):
            value = grid[y][x]
            if not (isinstance(value, str) and value.isdigit()):
                continue
            around = list(neighbors8(x, y, w, h))
            exactly(sat, [variables[cell] << 1 for cell in around], int(value))
    return sat, variables, unknown


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    mines, safes, _ = solve_detailed(
        grid, w, h, total, budget=budget, assume_cap=assume_cap
    )
    return mines, safes


def solve_detailed(grid, w, h, total, budget=6.0, assume_cap=64):
    from qcv_proof import prove
    if budget <= 0:
        return set(), set(), "timeout"
    started = time.monotonic()
    result = prove(grid, w, h, total, "V", min(0.25, budget), assume_cap)
    remaining = budget - (time.monotonic() - started)
    if result[2] == "timeout" and remaining > 0:
        return _legacy_sat(grid, w, h, total, remaining, assume_cap)
    return result


def _legacy_sat(grid, w, h, total, budget=6.0, assume_cap=64):
    sat, variables, unknown = _build_model(grid, w, h, total)
    if not unknown:
        return set(), set(), "no-unknown"
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"
    # Prefer the bundled Z3 proof engine when available.  The in-tree CDCL
    # implementation remains the deterministic fallback for plain Python.
    result = force_from_model_z3(
        sat, variables, unknown, budget=budget, assume_cap=assume_cap
    )
    if result is not None:
        return result
    return force_from_model(
        sat, variables, unknown, budget=budget, assume_cap=assume_cap
    )
