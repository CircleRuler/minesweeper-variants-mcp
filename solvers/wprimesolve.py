"""Exact SAT solver for the standalone MV1 [W'] longest-ring clue rule."""
from itertools import product

from variant_sat_utils import (build_board, clue_number, forbid_pattern,
                               force_from_model, force_from_model_z3)

RING = ((-1, -1), (-1, 0), (-1, 1), (0, 1),
        (1, 1), (1, 0), (1, -1), (0, -1))


def runs(bits):
    if not any(bits):
        return []
    if all(bits):
        return [8]
    start = next(i for i, bit in enumerate(bits) if not bit)
    out, current = [], 0
    for k in range(start, start + 8):
        if bits[k % 8]:
            current += 1
        elif current:
            out.append(current)
            current = 0
    if current:
        out.append(current)
    return out


def longest(bits):
    return max(runs(bits), default=0)


def _build_model(grid, w, h, total):
    sat, variables, unknown = build_board(grid, w, h, total)
    for y in range(h):
        for x in range(w):
            display = clue_number(grid[y][x])
            if display is None:
                continue
            ring = [(x + dx, y + dy) for dx, dy in RING]
            slots = [cell for cell in ring if 0 <= cell[0] < w and 0 <= cell[1] < h
                     and grid[cell[1]][cell[0]] == "#"]
            fixed = [grid[cy][cx] == "F" if 0 <= cx < w and 0 <= cy < h else False
                     for cx, cy in ring]
            slot_index = {cell: i for i, cell in enumerate(slots)}
            for bits in range(1 << len(slots)):
                pattern = list(fixed)
                for i, cell in enumerate(slots):
                    pattern[RING.index((cell[0] - x, cell[1] - y))] = bool(bits & (1 << i))
                if longest(pattern) != display:
                    forbid_pattern(sat, variables, slots, bits)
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
