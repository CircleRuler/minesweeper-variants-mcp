"""Exact solver for standalone MV1 [M][@c] weighted clues.

A mine at (x, y) contributes 1 + (x + y) % 2 to each adjacent clue.
The global mine count counts actual mines, without weighting. Numeric cells
may contain multiple digits. Q and unreadable clue placeholders are safe.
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


def mine_weight(x, y):
    return 1 + (x + y) % 2


def _clue_number(value):
    if isinstance(value, str) and value and all('0' <= c <= '9' for c in value):
        return int(value)
    return None


@lru_cache(maxsize=1024)
def _minimal_overweight_masks(weights, limit):
    """Minimal subsets exceeding a bound; a local clue has at most 8 inputs."""
    if limit < 0:
        return (0,)
    if limit >= sum(weights):
        return ()
    masks = []
    for mask in range(1, 1 << len(weights)):
        selected = [weight for i, weight in enumerate(weights) if mask & (1 << i)]
        weight_sum = sum(selected)
        # Removing the smallest weight must make this subset legal. Since
        # weights are positive, that also makes every proper subset legal.
        if weight_sum > limit and weight_sum - min(selected) <= limit:
            masks.append(mask)
    return tuple(masks)


def _weighted_at_most(sat, literals, weights, limit):
    for mask in _minimal_overweight_masks(tuple(weights), limit):
        sat.add_clause([lit ^ 1 for i, lit in enumerate(literals) if mask & (1 << i)])


def _weighted_exactly(sat, literals, weights, target):
    # At most target true-weight, and at most total-target false-weight.
    _weighted_at_most(sat, literals, weights, target)
    _weighted_at_most(sat, [lit ^ 1 for lit in literals], weights, sum(weights) - target)


def _totalizer_exactly(sat, literals, target):
    """Balanced unary totalizer for the unweighted global mine count."""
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
        # result[t-1] means at least t inputs are true. Each merge encodes
        # both implications, so a true and a false root threshold give equality.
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

    # Actual mine count is deliberately unweighted.
    _totalizer_exactly(sat, [variables[c] << 1 for c in unknown], total - flags)
    for y in range(h):
        for x in range(w):
            number = _clue_number(grid[y][x])
            if number is None:
                continue
            literals, weights = [], []
            for nx, ny in neighbors8(x, y, w, h):
                weight = mine_weight(nx, ny)
                value = grid[ny][nx]
                if value == 'F':
                    number -= weight
                elif value == '#':
                    literals.append(variables[(nx, ny)] << 1)
                    weights.append(weight)
            _weighted_exactly(sat, literals, weights, number)
    return sat, variables, unknown


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    """Return (forced_mines, forced_safes) for a visible checkerboard M board."""
    mines, safes, _status = solve_detailed(grid, w, h, total, budget, assume_cap)
    return mines, safes


def solve_detailed(grid, w, h, total, budget=6.0, assume_cap=64):
    """Prove deductions by opposite assumptions; keep timeouts inconclusive."""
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
