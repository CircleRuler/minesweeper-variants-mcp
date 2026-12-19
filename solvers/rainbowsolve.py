"""SAT solver for MV1 per-clue-rule [#] and [#'] rainbow boards.

The visible board must provide each revealed clue's tag in `clue_rules`, and
non-scalar clue displays (the [W] run list) in `clue_values`. Keys may be
coordinate tuples or the bridge form `"x,y"`.
"""
from itertools import product
import re
import time

from sat import exactly
from variant_sat_utils import (build_board, clue_number, forbid_pattern,
                               force_from_model, force_from_model_z3)

RING = ((-1, -1), (-1, 0), (-1, 1), (0, 1),
        (1, 1), (1, 0), (1, -1), (0, -1))
CARDINAL = ((-1, 0), (1, 0), (0, -1), (0, 1))
KNIGHT = tuple((dx, dy) for dx, dy in ((-2, -1), (-2, 1), (2, -1), (2, 1),
                                      (-1, -2), (-1, 2), (1, -2), (1, 2)))

CLUE_TAGS = {
    "O": "[V]", "M": "[M]", "L": "[L]", "G": "[L]",
    "T": "[W]", "N": "[N]", "Z": "[X]", "S": "[P]",
    "I": "[E]",
}
CLUE_TAGS_EXTRA = {
    **CLUE_TAGS, "C": "[N][X]", "B": "[M][X]", "A": "[M][N]",
    "D": "[L][M]", "E": "[L][M]", "Y": "[X']",
    "H": "[E']", "R": "[W']", "X": "[K]",
}


def _coord_map(mapping):
    out = {}
    for key, value in (mapping or {}).items():
        if isinstance(key, str):
            match = re.fullmatch(r"(-?\d+),(-?\d+)", key)
            if not match:
                raise ValueError(f"invalid clue coordinate: {key!r}")
            key = tuple(map(int, match.groups()))
        if not (isinstance(key, tuple) and len(key) == 2):
            raise ValueError(f"invalid clue coordinate: {key!r}")
        out[(int(key[0]), int(key[1]))] = value
    return out


def _clue_value(value, grid_value):
    if value is None:
        value = grid_value
    if isinstance(value, int):
        return value
    if isinstance(value, (list, tuple)):
        return tuple(int(v) for v in value)
    if isinstance(value, str):
        text = value.replace("|", " ").replace("\n", " ").strip()
        if re.fullmatch(r"-?\d+", text):
            return int(text)
        if text and re.fullmatch(r"\d+(?:\s+\d+)*", text):
            return tuple(int(v) for v in text.split())
    return None


def _in_bounds(cell, w, h):
    return 0 <= cell[0] < w and 0 <= cell[1] < h


def _cells_for(tag, x, y, w, h):
    if tag in ("[V]", "[M]", "[L]", "[N]", "[M][N]", "[L][M]"):
        offsets = ((dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                   if (dx, dy) != (0, 0))
    elif tag in ("[X]", "[M][X]", "[N][X]"):
        offsets = ((dx, dy) for d in (1, 2) for dx, dy in
                   ((-d, 0), (d, 0), (0, -d), (0, d)))
    elif tag == "[X']":
        offsets = CARDINAL
    elif tag == "[K]":
        offsets = KNIGHT
    elif tag in ("[W]", "[P]", "[W']"):
        offsets = RING
    else:
        return []
    return [(x + dx, y + dy) for dx, dy in offsets if _in_bounds((x + dx, y + dy), w, h)]


def _runs(bits):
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
    return sorted(out)


def _longest(bits):
    return max(_runs(bits), default=0)


def _ring_slots(x, y, w, h, grid, variables):
    cells = [(x + dx, y + dy) for dx, dy in RING]
    slots, fixed = [], []
    for cell in cells:
        if not _in_bounds(cell, w, h):
            fixed.append(False)
        elif grid[cell[1]][cell[0]] == "#":
            slots.append(cell)
            fixed.append(None)
        else:
            fixed.append(grid[cell[1]][cell[0]] == "F")
    return cells, slots, fixed


def _add_and_safe(sat, vars_, cache):
    key = tuple(dict.fromkeys(vars_))
    if not key:
        return None
    if key not in cache:
        result = sat.new_var() << 1
        for var in key:
            sat.add_clause([result ^ 1, (var << 1) ^ 1])
        sat.add_clause([result] + [var << 1 for var in key])
        cache[key] = result
    return cache[key]


def _add_ray_terms(sat, variables, grid, x, y, dx, dy, w, h, cache):
    """Return safe-prefix terms and any fixed-safe contribution."""
    prefix = []
    terms, fixed = [], 0
    cx, cy = x, y
    while True:
        cx += dx
        cy += dy
        cell = (cx, cy)
        if not _in_bounds(cell, w, h):
            break
        value = grid[cy][cx]
        if value == "F":
            break
        if value == "#":
            prefix.append(variables[cell])
        if prefix:
            terms.append(_add_and_safe(sat, prefix, cache))
        else:
            fixed += 1
    return terms, fixed


def _add_cave(sat, variables, grid, x, y, w, h, display, cache):
    terms, fixed = [], 1  # clue cell itself is safe and counts as one
    for dx, dy in ((-1, 0), (0, -1), (1, 0), (0, 1)):
        ray_terms, ray_fixed = _add_ray_terms(sat, variables, grid, x, y, dx, dy, w, h, cache)
        terms.extend(term for term in ray_terms if term is not None)
        fixed += ray_fixed
    exactly(sat, terms, display - fixed)


def _add_cave2(sat, variables, grid, x, y, w, h, display, cache):
    positive, negative, fixed_signed = [], [], 0
    # MinesweeperSolver uses DIRX/DIRY = left, up, right, down; horizontal
    # safe prefixes are positive and vertical prefixes are negative.
    for dx, dy, sign in ((-1, 0, 1), (0, -1, -1), (1, 0, 1), (0, 1, -1)):
        terms, fixed = _add_ray_terms(sat, variables, grid, x, y, dx, dy, w, h, cache)
        fixed_signed += sign * fixed
        (positive if sign > 0 else negative).extend(term for term in terms if term is not None)
    # Convert sum(pos)-sum(neg)=target into an exact count of literals.
    exact_literals = positive + [lit ^ 1 for lit in negative]
    exactly(sat, exact_literals, display - fixed_signed + len(negative))


def _mine_value(cell, assigned, grid):
    if grid[cell[1]][cell[0]] == "#":
        return assigned[cell]
    return grid[cell[1]][cell[0]] == "F"


def _valid_output(tag, display, x, y, w, h, mine_at, code=None):
    color = lambda cx, cy: (cx + cy) % 2
    cells = _cells_for(tag, x, y, w, h)
    count = sum(mine_at(cell) for cell in cells)
    if tag == "[V]":
        return count == display
    if tag == "[M]":
        return sum((1 + color(*cell)) * mine_at(cell) for cell in cells) == display
    if tag == "[L]":
        return (count + 1 == display) if code == "G" else abs(count - 1) == display
    if tag == "[N]":
        return abs(sum((1 - 2 * color(*cell)) * mine_at(cell) for cell in cells)) == display
    if tag == "[X]" or tag == "[X']" or tag == "[K]":
        return count == display
    if tag == "[M][N]":
        return abs(sum((1 - 3 * color(*cell)) * mine_at(cell) for cell in cells)) == display
    if tag == "[M][X]":
        return sum((1 + color(*cell)) * mine_at(cell) for cell in cells) == display
    if tag == "[N][X]":
        return abs(sum((1 - 2 * color(*cell)) * mine_at(cell) for cell in cells)) == display
    if tag == "[L][M]":
        weighted = sum((1 + color(*cell)) * mine_at(cell) for cell in cells)
        return (weighted + 1 == display) if code == "D" else abs(weighted - 1) == display
    if tag in ("[W]", "[P]", "[W']"):
        ring_values = []
        for i, cell in enumerate([(x + dx, y + dy) for dx, dy in RING]):
            ring_values.append(_in_bounds(cell, w, h) and mine_at(cell))
        groups = _runs(ring_values)
        if tag == "[W]":
            expected = tuple(display) if isinstance(display, tuple) else ()
            actual = tuple(groups) if groups else (0,)
            return actual == expected
        if tag == "[P]":
            return (len(groups) if groups else 0) == display
        return (max(groups) if groups else 0) == display
    raise ValueError(f"unsupported rainbow clue rule {tag!r}")


def _build_model(grid, w, h, total, clue_rules, clue_values=None):
    sat, variables, unknown = build_board(grid, w, h, total)
    rules = _coord_map(clue_rules)
    values = _coord_map(clue_values)
    and_cache = {}
    for (x, y), raw_tag in rules.items():
        if not _in_bounds((x, y), w, h) or grid[y][x] in ("#", "F", "Q", "_"):
            continue
        code = None
        if isinstance(raw_tag, (tuple, list)) and len(raw_tag) == 2:
            raw_tag, code = raw_tag
        tag = raw_tag.strip() if isinstance(raw_tag, str) else raw_tag
        if tag not in set(CLUE_TAGS.values()) | set(CLUE_TAGS_EXTRA.values()):
            raise ValueError(f"unsupported rainbow clue tag: {raw_tag!r}")
        display = _clue_value(values.get((x, y)), grid[y][x])
        if display is None:
            raise ValueError(f"missing visible clue value for {(x, y)} ({tag})")
        if tag == "[E]":
            if not isinstance(display, int):
                raise ValueError(f"invalid [E] clue at {(x, y)}: {display!r}")
            _add_cave(sat, variables, grid, x, y, w, h, display, and_cache)
            continue
        if tag == "[E']":
            if not isinstance(display, int):
                raise ValueError(f"invalid [E'] clue at {(x, y)}: {display!r}")
            _add_cave2(sat, variables, grid, x, y, w, h, display, and_cache)
            continue
        cells = _cells_for(tag, x, y, w, h)
        slots = [cell for cell in cells if grid[cell[1]][cell[0]] == "#"]
        fixed = {cell: grid[cell[1]][cell[0]] == "F" for cell in cells if cell not in slots}
        if tag == "[W]":
            # A single ring run is displayed as a lone integer (for example
            # "1"), but the rule's value is still a run-list.
            if isinstance(display, int):
                display = (display,)
            if not isinstance(display, tuple):
                raise ValueError(f"invalid [W] clue at {(x, y)}: {display!r}")
            expected = display
            if not any(cell in slots for cell in [(x + dx, y + dy) for dx, dy in RING]):
                bits = [fixed.get((x + dx, y + dy), False) if _in_bounds((x + dx, y + dy), w, h) else False
                        for dx, dy in RING]
                groups = _runs(bits)
                if (tuple(groups) if groups else (0,)) != expected:
                    sat.ok = False
                continue
        else:
            if not isinstance(display, int):
                raise ValueError(f"invalid numeric clue at {(x, y)} ({tag}): {display!r}")
        for bits in range(1 << len(slots)):
            assignment = dict(fixed)
            for i, cell in enumerate(slots):
                assignment[cell] = bool(bits & (1 << i))
            if not _valid_output(tag, display, x, y, w, h,
                                 lambda cell, a=assignment: a.get(cell, False), code):
                forbid_pattern(sat, variables, slots, bits)
    return sat, variables, unknown


def solve(grid, w, h, total, clue_rules, clue_values=None, budget=6.0, assume_cap=64):
    mines, safes, _ = solve_detailed(grid, w, h, total, clue_rules, clue_values, budget, assume_cap)
    return mines, safes


def solve_detailed(grid, w, h, total, clue_rules, clue_values=None, budget=6.0, assume_cap=64):
    sat, variables, unknown = _build_model(grid, w, h, total, clue_rules, clue_values)
    # Prefer the bundled native Z3 engine when present. It is dramatically
    # faster at proving the UNSAT side of sparse rainbow deductions. The
    # in-tree CDCL implementation remains the portable fallback.
    z3_result = force_from_model_z3(sat, variables, unknown, budget, assume_cap)
    if z3_result is not None:
        return z3_result
    return force_from_model(sat, variables, unknown, budget, assume_cap)
