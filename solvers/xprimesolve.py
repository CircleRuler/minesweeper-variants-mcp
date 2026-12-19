"""Exact SAT solver for the standalone MV1 [X'] mini-cross rule."""
from sat import exactly
from variant_sat_utils import (build_board, clue_number, force_from_model,
                               force_from_model_z3)


def cross_cells(x, y, w, h):
    yield x, y
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h:
            yield nx, ny


def _build_model(grid, w, h, total):
    sat, variables, unknown = build_board(grid, w, h, total)
    for y in range(h):
        for x in range(w):
            display = clue_number(grid[y][x])
            if display is None:
                continue
            literals, fixed_mines = [], 0
            for cx, cy in cross_cells(x, y, w, h):
                value = grid[cy][cx]
                if value == "F":
                    fixed_mines += 1
                elif value == "#":
                    literals.append(variables[(cx, cy)] << 1)
            exactly(sat, literals, display - fixed_mines)
    return sat, variables, unknown


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    mines, safes, _ = solve_detailed(grid, w, h, total, budget, assume_cap)
    return mines, safes


def solve_detailed(grid, w, h, total, budget=6.0, assume_cap=64):
    sat, variables, unknown = _build_model(grid, w, h, total)
    z3_result = force_from_model_z3(sat, variables, unknown, budget, assume_cap)
    if z3_result is not None:
        return z3_result
    return force_from_model(sat, variables, unknown, budget, assume_cap)
