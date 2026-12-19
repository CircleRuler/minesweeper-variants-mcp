"""Exact solver for standalone MV1 [E] cave clues.

A cave clue counts itself, then counts every safe square in each of the four
cardinal rays up to (but not including) the first mine or the board edge.
"""
import time

from sat import SAT, exactly

RAYS = ((-1, 0), (0, -1), (1, 0), (0, 1))


def _clue_number(value):
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value and all("0" <= c <= "9" for c in value):
        return int(value)
    return None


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
        left, right = merge(inputs[:middle]), merge(inputs[middle:])
        result = [sat.new_var() << 1 for _ in range(len(left) + len(right))]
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


def _and_of_safe(sat, variables, cache):
    """Return a literal true exactly when all given cells are safe."""
    key = tuple(sorted(variables))
    if key not in cache:
        result = sat.new_var() << 1
        # result -> every mine variable is false.
        for var in key:
            sat.add_clause([result ^ 1, (var << 1) ^ 1])
        # If every mine variable is false, result must be true.
        sat.add_clause([result] + [var << 1 for var in key])
        cache[key] = result
    return cache[key]


def _build_model(grid, w, h, total):
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("grid dimensions do not match positive w and h")
    if not isinstance(total, int):
        raise ValueError("total must be an integer")

    sat = SAT()
    variables = {(x, y): sat.new_var() for y in range(h) for x in range(w)}
    unknown = []
    flags = 0
    for (x, y), var in variables.items():
        value = grid[y][x]
        if value == "#":
            unknown.append((x, y))
        else:
            sat.add_clause([(var << 1) if value == "F" else ((var << 1) | 1)])
            flags += value == "F"

    _totalizer_exactly(sat, [variables[cell] << 1 for cell in unknown], total - flags)
    conjunctions = {}

    for y in range(h):
        for x in range(w):
            display = _clue_number(grid[y][x])
            if display is None:
                continue
            contributions = []
            fixed_safe = 0
            for dx, dy in RAYS:
                nx, ny = x, y
                prefix_unknown = []
                while True:
                    nx += dx
                    ny += dy
                    if not (0 <= nx < w and 0 <= ny < h):
                        break
                    value = grid[ny][nx]
                    if value == "F":
                        break
                    if value == "#":
                        prefix_unknown.append(variables[(nx, ny)])
                    if prefix_unknown:
                        contributions.append(_and_of_safe(sat, prefix_unknown, conjunctions))
                    else:
                        fixed_safe += 1

            target = display - 1 - fixed_safe
            if target < 0 or target > len(contributions):
                sat.ok = False
                continue
            exactly(sat, contributions, target)

    return sat, variables, unknown


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return only mines and safe cells proved by the visible board."""
    mines, safes, _status = solve_detailed(grid, w, h, total, budget, assume_cap)
    return mines, safes


def solve_detailed(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return forced cells and a status; a timeout never becomes a proof."""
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

    return mines, safes, "complete" if mines or safes else "no-forced"
