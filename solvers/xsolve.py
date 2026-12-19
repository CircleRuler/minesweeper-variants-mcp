"""Exact solver for standalone MV1 [X] cross-radius-two clues.

A [X] clue counts mines in its own cell and in the four orthogonal rays up to
Manhattan distance two. The clue cell is safe, so including it in the region
matches the game without changing the count.
"""
import time

from sat import SAT, exactly


def cross_cells(x, y, w, h):
    """Yield in-board cells in the center's horizontal/vertical radius-two cross."""
    yield x, y
    for distance in (1, 2):
        for nx, ny in ((x - distance, y), (x + distance, y),
                       (x, y - distance), (x, y + distance)):
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def _clue_number(value):
    if isinstance(value, str) and value and all("0" <= char <= "9" for char in value):
        return int(value)
    return None


def _exact_count(sat, literals, target):
    """Add an exact cardinality constraint, including empty/out-of-range cases."""
    literals = list(literals)
    if target < 0 or target > len(literals):
        sat.ok = False
        return
    exactly(sat, literals, target)


def _totalizer_exactly(sat, literals, target):
    """Encode the global mine total with a balanced unary totalizer."""
    n = len(literals)
    if target < 0 or target > n:
        sat.ok = False
        return
    if target == 0 or target == n:
        for literal in literals:
            sat.add_clause([literal if target else literal ^ 1])
        return

    def merge(inputs):
        if len(inputs) <= 1:
            return list(inputs)
        middle = len(inputs) // 2
        left = merge(inputs[:middle])
        right = merge(inputs[middle:])
        result = [sat.new_var() << 1 for _ in range(len(left) + len(right))]
        # result[k-1] means that at least k inputs in this subtree are mines.
        for left_count in range(len(left) + 1):
            for right_count in range(len(right) + 1):
                count = left_count + right_count
                if count:
                    clause = ([left[left_count - 1] ^ 1] if left_count else [])
                    if right_count:
                        clause.append(right[right_count - 1] ^ 1)
                    sat.add_clause(clause + [result[count - 1]])
                if count < len(result):
                    clause = [left[left_count]] if left_count < len(left) else []
                    if right_count < len(right):
                        clause.append(right[right_count])
                    sat.add_clause(clause + [result[count] ^ 1])
        return result

    output = merge(list(literals))
    sat.add_clause([output[target - 1]])
    sat.add_clause([output[target] ^ 1])


def _build_model(grid, w, h, total):
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("grid dimensions do not match positive w and h")
    if not isinstance(total, int):
        raise ValueError("total must be an integer")

    sat = SAT()
    variables = {(x, y): sat.new_var() for y in range(h) for x in range(w)}
    unknown = []
    flags = 0
    for cell, var in variables.items():
        value = grid[cell[1]][cell[0]]
        if value == "#":
            unknown.append(cell)
        else:
            sat.add_clause([(var << 1) if value == "F" else ((var << 1) | 1)])
            flags += value == "F"

    _totalizer_exactly(sat, [variables[cell] << 1 for cell in unknown], total - flags)

    for y in range(h):
        for x in range(w):
            display = _clue_number(grid[y][x])
            if display is None:
                continue
            fixed_mines = 0
            literals = []
            for cell in cross_cells(x, y, w, h):
                nx, ny = cell
                value = grid[ny][nx]
                if value == "F":
                    fixed_mines += 1
                elif value == "#":
                    literals.append(variables[cell] << 1)
            _exact_count(sat, literals, display - fixed_mines)

    return sat, variables, unknown


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return only mines/safes proved by the visible board and total mine count."""
    mines, safes, _status = solve_detailed(grid, w, h, total, budget, assume_cap)
    return mines, safes


def solve_detailed(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return forced cells and a status; timeout never turns into a proof."""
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

    mines, safes = set(), set()
    for cell in unknown:
        if time.time() >= deadline:
            status = "partial-timeout" if mines or safes else "timeout"
            return mines, safes, status
        var = variables[cell]
        value = sat.model[var]
        opposite = ((var << 1) | 1) if value == 1 else (var << 1)
        result = sat.solve([opposite], deadline=deadline)
        if result is False:
            (mines if value == 1 else safes).add(cell)
        elif result is None:
            status = "partial-timeout" if mines or safes else "timeout"
            return mines, safes, status

    status = "complete" if mines or safes else "no-forced"
    return mines, safes, status
