"""Exact solver for standalone MV1 [P] ring-run clues.

A [P] clue gives the number of circular contiguous mine groups among its eight
neighbors. The eight positions follow the Tapa ring; cells outside the board are
fixed safe positions, so they break runs. An all-mine ring is one group.
"""
from functools import lru_cache
import time

from sat import SAT


# Match TapaTemplate.CellX/CellY exactly (coordinates are x, y here).
RING = ((-1, -1), (0, -1), (1, -1), (1, 0),
        (1, 1), (0, 1), (-1, 1), (-1, 0))


def neighbors8(x, y, w, h):
    for dx, dy in RING:
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h:
            yield nx, ny


def group_count(ring):
    """Count circular true-runs in an eight-position boolean sequence."""
    if len(ring) != 8:
        raise ValueError("a P clue ring must have exactly eight positions")
    if all(ring):
        return 1
    # Starting immediately after a safe cell linearizes the circular ring.
    start = next(i for i, value in enumerate(ring) if not value)
    groups = 0
    previous = False
    for step in range(1, 9):
        value = bool(ring[(start + step) % 8])
        if value and not previous:
            groups += 1
        previous = value
    return groups


@lru_cache(maxsize=4096)
def _valid_assignments(states, display):
    """Return unknown-bit assignments matching a clue's ring group count.

    `states` is an eight-tuple: -1 for unknown, 0 for safe/off-board, 1 for mine.
    """
    unknown_positions = [i for i, value in enumerate(states) if value == -1]
    valid = []
    for assignment in range(1 << len(unknown_positions)):
        ring = [bool(value == 1) for value in states]
        for bit, pos in enumerate(unknown_positions):
            ring[pos] = bool(assignment & (1 << bit))
        if group_count(ring) == display:
            valid.append(assignment)
    return tuple(valid)


def _totalizer_exactly(sat, literals, target):
    """Encode the global mine total using a balanced unary totalizer."""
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


def _clue_number(value):
    if isinstance(value, str) and value and all("0" <= char <= "9" for char in value):
        return int(value)
    return None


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

    for y in range(h):
        for x in range(w):
            display = _clue_number(grid[y][x])
            if display is None:
                continue
            states = []
            literals = []
            for dx, dy in RING:
                nx, ny = x + dx, y + dy
                if not (0 <= nx < w and 0 <= ny < h):
                    states.append(0)
                    continue
                value = grid[ny][nx]
                if value == "#":
                    states.append(-1)
                    literals.append(variables[(nx, ny)] << 1)
                else:
                    states.append(int(value == "F"))
            valid = set(_valid_assignments(tuple(states), display))
            for assignment in range(1 << len(literals)):
                if assignment in valid:
                    continue
                sat.add_clause([literal ^ 1 if assignment & (1 << bit) else literal
                                for bit, literal in enumerate(literals)])

    return sat, variables, unknown


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return only mines/safes proved by the visible board and total count."""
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
