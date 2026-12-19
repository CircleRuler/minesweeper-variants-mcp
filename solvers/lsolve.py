"""Exact standalone MV1 [L] solver: every displayed clue is off by one.

For a numeric clue d, the actual eight-neighbour mine count is d-1 or d+1.
The direction is hidden: the visible board must not expose raw L/G symbols.
The actual global mine count, flags and revealed safe cells remain exact.
"""
from functools import lru_cache
import time

from sat import SAT


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


@lru_cache(maxsize=1024)
def _forbidden_masks(n, allowed):
    """Truth table for at most eight unknown cells of a visible L clue."""
    return tuple(mask for mask in range(1 << n) if mask.bit_count() not in allowed)


def _count_in(sat, literals, allowed):
    n = len(literals)
    allowed = tuple(sorted({k for k in allowed if 0 <= k <= n}))
    if not allowed:
        sat.add_clause([])
        return
    for mask in _forbidden_masks(n, allowed):
        sat.add_clause([lit ^ 1 if mask & (1 << i) else lit
                        for i, lit in enumerate(literals)])


def _totalizer_exactly(sat, literals, target):
    """Balanced unary counter for the unweighted global mine total."""
    n = len(literals)
    if target < 0 or target > n:
        sat.ok = False
        return
    if target == 0 or target == n:
        for lit in literals:
            sat.add_clause([lit if target else lit ^ 1])
        return

    def merge(lits):
        if len(lits) <= 1:
            return list(lits)
        mid = len(lits) // 2
        left, right = merge(lits[:mid]), merge(lits[mid:])
        result = [sat.new_var() << 1 for _ in range(len(left) + len(right))]
        for i in range(len(left) + 1):
            for j in range(len(right) + 1):
                count = i + j
                if count:
                    clause = ([left[i - 1] ^ 1] if i else []) + ([right[j - 1] ^ 1] if j else [])
                    sat.add_clause(clause + [result[count - 1]])
                if count < len(result):
                    clause = ([left[i]] if i < len(left) else []) + ([right[j]] if j < len(right) else [])
                    sat.add_clause(clause + [result[count] ^ 1])
        return result

    output = merge(list(literals))
    sat.add_clause([output[target - 1]])
    sat.add_clause([output[target] ^ 1])


def _build_model(grid, w, h, total):
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError('grid dimensions do not match positive w and h')
    if not isinstance(total, int):
        raise ValueError('total must be an integer')
    sat = SAT()
    variables = {(x, y): sat.new_var() for y in range(h) for x in range(w)}
    unknown = []
    flags = 0
    for (x, y), var in variables.items():
        value = grid[y][x]
        if value == '#':
            unknown.append((x, y))
        else:
            sat.add_clause([(var << 1) if value == 'F' else ((var << 1) | 1)])
            flags += value == 'F'
    _totalizer_exactly(sat, [variables[c] << 1 for c in unknown], total - flags)
    for y in range(h):
        for x in range(w):
            value = grid[y][x]
            if not (isinstance(value, str) and value and all('0' <= c <= '9' for c in value)):
                continue
            nearby = list(neighbors8(x, y, w, h))
            fixed = sum(grid[ny][nx] == 'F' for nx, ny in nearby)
            literals = [variables[(nx, ny)] << 1 for nx, ny in nearby if grid[ny][nx] == '#']
            number = int(value) - fixed
            _count_in(sat, literals, (number - 1, number + 1))
    return sat, variables, unknown


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return (forced_mines, forced_safes) for a visible standalone L board."""
    mines, safes, _status = solve_detailed(grid, w, h, total, budget, assume_cap)
    return mines, safes


def solve_detailed(grid, w, h, total, budget=6.0, assume_cap=64):
    """Only an unsatisfiable opposite assumption proves a move."""
    deadline = time.time() + max(0.0, budget)
    sat, variables, unknown = _build_model(grid, w, h, total)
    if not sat.ok:
        return set(), set(), 'inconsistent'
    if len(unknown) > assume_cap:
        return set(), set(), 'too-many-unknown'
    if time.time() >= deadline:
        return set(), set(), 'timeout'
    result = sat.solve(deadline=deadline)
    if result is False:
        return set(), set(), 'inconsistent'
    if result is None:
        return set(), set(), 'timeout'
    if not unknown:
        return set(), set(), 'no-unknown'
    model = sat.model
    mines, safes = set(), set()
    for cell in unknown:
        if time.time() >= deadline:
            return mines, safes, 'partial-timeout' if mines or safes else 'timeout'
        var = variables[cell]
        value = model[var]
        opposite = ((var << 1) | 1) if value == 1 else (var << 1)
        result = sat.solve([opposite], deadline=deadline)
        if result is False:
            (mines if value == 1 else safes).add(cell)
        elif result is None:
            return mines, safes, 'partial-timeout' if mines or safes else 'timeout'
    return mines, safes, 'complete' if mines or safes else 'no-forced'
