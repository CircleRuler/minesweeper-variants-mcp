"""Exact solvers for the standalone MV1 [A], [H], and [K] variants.

[A] forbids a pair of mines at a chess-knight move. [H] forbids adjacent mines
along the game's encoded second axis. A and H retain ordinary eight-neighbour
clues; [K] clues count the eight chess-knight destinations instead. All three
variants use the exact global mine total.
"""
import time

from sat import SAT, exactly

KNIGHT_MOVES = tuple((dx, dy) for dx, dy in
                     ((-2, -1), (-2, 1), (-1, -2), (-1, 2),
                      (1, -2), (1, 2), (2, -1), (2, 1)))


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def knight_neighbors(x, y, w, h):
    for dx, dy in KNIGHT_MOVES:
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h:
            yield nx, ny


def _number(value):
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value and all("0" <= c <= "9" for c in value):
        return int(value)
    return None


def _build_model(grid, w, h, total, variant):
    variant = variant.upper().strip("[] ‘’")
    if variant not in {"A", "H", "K"}:
        raise ValueError("variant must be A, H, or K")
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("grid dimensions do not match positive w and h")
    if not isinstance(total, int):
        raise ValueError("total must be an integer")

    sat = SAT()
    variables = {(x, y): sat.new_var() for y in range(h) for x in range(w)}
    unknown = []
    flags = 0

    def pos(cell):
        return variables[cell] << 1

    def neg(cell):
        return pos(cell) | 1

    for y in range(h):
        for x in range(w):
            value = grid[y][x]
            cell = (x, y)
            if value == "#":
                unknown.append(cell)
            elif value == "F":
                sat.add_clause([pos(cell)])
                flags += 1
            else:
                # Clues, Q, and any other revealed non-mine cell are safe.
                sat.add_clause([neg(cell)])

    for y in range(h):
        for x in range(w):
            clue = _number(grid[y][x])
            if clue is None:
                continue
            if variant == "K":
                region = list(knight_neighbors(x, y, w, h))
            else:
                region = list(neighbors8(x, y, w, h))
            exactly(sat, [pos(cell) for cell in region], clue)

    if variant == "A":
        # Emit each undirected knight pair once.
        for y in range(h):
            for x in range(w):
                for dx, dy in ((1, 2), (1, -2), (2, 1), (2, -1)):
                    cell = (x + dx, y + dy)
                    if 0 <= cell[0] < w and 0 <= cell[1] < h:
                        sat.add_clause([neg((x, y)), neg(cell)])
    elif variant == "H":
        for y in range(h - 1):
            for x in range(w):
                sat.add_clause([neg((x, y)), neg((x, y + 1))])

    # Restrict the count to unknowns because flags are already fixed to mines.
    exactly(sat, [pos(cell) for cell in unknown], total - flags)
    return sat, variables, unknown


def solve(grid, w, h, total, variant, budget=6.0, assume_cap=64):
    """Return sets of proved mine and safe coordinates for A, H, or K."""
    mines, safes, _status = solve_detailed(
        grid, w, h, total, variant, budget=budget, assume_cap=assume_cap
    )
    return mines, safes


class _SearchTimeout(Exception):
    pass


def _cardinality_constraints(grid, w, h, total, variant):
    """Keep the small cardinality constraints native instead of CNF counters."""
    unknown = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    indexes = {cell: i for i, cell in enumerate(unknown)}
    constraints = {}

    def add(cells, lower, upper):
        mask, fixed = 0, 0
        for x, y in cells:
            if grid[y][x] == "F":
                fixed += 1
            elif (x, y) in indexes:
                mask |= 1 << indexes[(x, y)]
        lower, upper = max(0, lower - fixed), min(mask.bit_count(), upper - fixed)
        if lower > upper:
            raise ValueError("inconsistent cardinality")
        if not mask or (lower == 0 and upper == mask.bit_count()):
            return
        old_lower, old_upper = constraints.get(mask, (0, mask.bit_count()))
        lower, upper = max(lower, old_lower), min(upper, old_upper)
        if lower > upper:
            raise ValueError("inconsistent cardinality")
        constraints[mask] = lower, upper

    add([(x, y) for y in range(h) for x in range(w)], total, total)
    for y in range(h):
        for x in range(w):
            clue = _number(grid[y][x])
            if clue is not None:
                region = knight_neighbors(x, y, w, h) if variant == "K" else neighbors8(x, y, w, h)
                add(region, clue, clue)
            if variant == "H" and y + 1 < h:
                add(((x, y), (x, y + 1)), 0, 1)

    # Subtract overlapping exact clues.  Even a non-subset overlap yields a
    # valid bound on either difference; this exposes useful counting facts
    # before branching without introducing auxiliary variables.
    originals = list(constraints.items())
    for (left, (lo_l, hi_l)) in originals:
        for (right, (lo_r, hi_r)) in originals:
            if left == right or not left & right:
                continue
            difference = left & ~right
            if not difference:
                continue
            other = (right & ~left).bit_count()
            lower = max(0, lo_l - hi_r)
            upper = min(difference.bit_count(), hi_l - lo_r + other)
            old_lower, old_upper = constraints.get(difference, (0, difference.bit_count()))
            lower, upper = max(lower, old_lower), min(upper, old_upper)
            if lower > upper:
                raise ValueError("inconsistent cardinality")
            if lower or upper < difference.bit_count():
                constraints[difference] = lower, upper
    return unknown, [(mask, low, high) for mask, (low, high) in constraints.items()]


class _CardinalitySearch:
    def __init__(self, size, constraints, deadline):
        self.full = (1 << size) - 1
        self.constraints = sorted(constraints, key=lambda item: item[0].bit_count())
        self.deadline = deadline
        self.steps = 0
        self.failed = set()

    def find(self, ones=0, zeros=0):
        self.steps += 1
        if (self.steps & 127) == 1 and time.monotonic() >= self.deadline:
            raise _SearchTimeout
        if ones & zeros:
            return None
        initial = ones, zeros
        if initial in self.failed:
            return None
        while True:
            assigned = ones | zeros
            add_ones = add_zeros = 0
            best = None
            for mask, low, high in self.constraints:
                count = (mask & ones).bit_count()
                remaining = mask & ~assigned
                size = remaining.bit_count()
                if count > high or count + size < low:
                    self.failed.add(initial)
                    return None
                if not remaining:
                    continue
                if count == high:
                    add_zeros |= remaining
                elif count + size == low:
                    add_ones |= remaining
                else:
                    # A tight small constraint is a better branching guide
                    # than the broad board-total constraint.
                    slack = min(high - count, count + size - low)
                    rank = (slack, size)
                    if best is None or rank < best[0]:
                        best = rank, remaining, low - count, high - count
            if add_ones & (zeros | add_zeros) or add_zeros & ones:
                self.failed.add(initial)
                return None
            if not (add_ones | add_zeros) & ~assigned:
                break
            ones |= add_ones
            zeros |= add_zeros
        remaining = self.full & ~(ones | zeros)
        if not remaining:
            return ones
        candidates = best[1] if best else remaining
        # Prefer a variable shared by many currently active constraints.
        scores = {}
        for mask, _low, _high in self.constraints:
            active = mask & remaining
            common = active & candidates
            if not common:
                continue
            weight = 1.0 / active.bit_count()
            while common:
                bit = common & -common
                common ^= bit
                scores[bit] = scores.get(bit, 0.0) + weight
        bit = max(scores, key=scores.get) if scores else candidates & -candidates
        prefer_mine = best is not None and best[2] + best[3] > best[1].bit_count()
        for value in ((1, 0) if prefer_mine else (0, 1)):
            model = self.find(ones | (bit if value else 0), zeros | (0 if value else bit))
            if model is not None:
                return model
        if len(self.failed) > 200000:
            self.failed.clear()
        self.failed.add(initial)
        return None


def _solve_cardinality(grid, w, h, total, variant, budget, assume_cap):
    try:
        unknown, constraints = _cardinality_constraints(grid, w, h, total, variant)
    except ValueError:
        return set(), set(), "inconsistent"
    if not unknown:
        return set(), set(), "no-unknown"
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"
    if budget <= 0:
        return set(), set(), "timeout"
    search = _CardinalitySearch(len(unknown), constraints, time.monotonic() + budget)
    mines, safes = set(), set()
    try:
        model = search.find()
        if model is None:
            return mines, safes, "inconsistent"
        candidates = search.full
        fixed_ones = fixed_zeros = 0
        while candidates:
            bit = candidates & -candidates
            opposite = search.find(fixed_ones | (0 if model & bit else bit),
                                   fixed_zeros | (bit if model & bit else 0))
            if opposite is None:
                index = bit.bit_length() - 1
                (mines if model & bit else safes).add(unknown[index])
                if model & bit:
                    fixed_ones |= bit
                else:
                    fixed_zeros |= bit
                candidates ^= bit
            else:
                # Every changed cell now has witnessed both truth values.
                candidates &= ~(model ^ opposite)
        return mines, safes, "complete" if mines or safes else "no-forced"
    except _SearchTimeout:
        return mines, safes, "partial-timeout" if mines or safes else "timeout"


def _h_row_masks(grid, w, h):
    rows = []
    for y in range(h):
        allowed = []
        for mask in range(1 << w):
            ok = True
            for x in range(w):
                value = grid[y][x]
                bit = bool(mask & (1 << x))
                if value == "F" and not bit:
                    ok = False
                    break
                if value != "#" and value != "F" and bit:
                    ok = False
                    break
            if ok:
                allowed.append(mask)
        rows.append(allowed)
    return rows


def _h_clues_ok(grid, w, h, y, above, current, below):
    for x in range(w):
        value = _number(grid[y][x])
        if value is None:
            continue
        count = 0
        for yy, mask in ((y - 1, above), (y, current), (y + 1, below)):
            if not 0 <= yy < h:
                continue
            for xx in (x - 1, x, x + 1):
                if 0 <= xx < w and not (yy == y and xx == x):
                    count += bool(mask & (1 << xx))
        if count != value:
            return False
    return True


def _solve_h_dp(grid, w, h, total, budget, assume_cap):
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("grid dimensions do not match positive w and h")
    if not isinstance(total, int):
        raise ValueError("total must be an integer")
    unknown = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    if not unknown:
        return set(), set(), "no-unknown"
    if budget <= 0:
        return set(), set(), "timeout"
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"
    deadline = time.monotonic() + budget
    rows = _h_row_masks(grid, w, h)
    full_row = (1 << w) - 1
    count_mask = (1 << (total + 1)) - 1 if 0 <= total <= w * h else 0
    if not count_mask:
        return set(), set(), "inconsistent"
    # Each state has the two last row masks and a bitset of reachable mine
    # counts.  A transition validates the middle row's ordinary clues.
    forward = [{(0, 0): 1}]
    transitions = []
    checks = 0
    for y in range(h):
        following, edges = {}, {}
        for (before, previous), counts in forward[-1].items():
            choices = []
            for current in rows[y]:
                checks += 1
                if checks & 4095 == 0 and time.monotonic() >= deadline:
                    return set(), set(), "timeout"
                if current & previous:
                    continue
                if y and not _h_clues_ok(grid, w, h, y - 1, before, previous, current):
                    continue
                shifted = (counts << current.bit_count()) & count_mask
                if not shifted:
                    continue
                next_state = previous, current
                following[next_state] = following.get(next_state, 0) | shifted
                choices.append((next_state, current.bit_count()))
            edges[(before, previous)] = choices
        if not following:
            return set(), set(), "inconsistent"
        forward.append(following)
        transitions.append(edges)
    final_bit = 1 << total
    good = {state: final_bit for state, counts in forward[-1].items()
            if counts & final_bit and _h_clues_ok(grid, w, h, h - 1, state[0], state[1], 0)}
    if not good:
        return set(), set(), "inconsistent"
    can_mine = [0] * h
    can_safe = [0] * h
    for y in range(h - 1, -1, -1):
        previous_good = {}
        for state, counts in forward[y].items():
            accepted = 0
            for next_state, count in transitions[y][state]:
                possible = counts & (good.get(next_state, 0) >> count)
                if possible:
                    accepted |= possible
                    can_mine[y] |= next_state[1]
                    can_safe[y] |= full_row ^ next_state[1]
            if accepted:
                previous_good[state] = accepted
        good = previous_good
    mines = {(x, y) for x, y in unknown if not can_safe[y] & (1 << x)}
    safes = {(x, y) for x, y in unknown if not can_mine[y] & (1 << x)}
    return mines, safes, "complete" if mines or safes else "no-forced"


def _native_forced(grid, w, h, total, variant, budget, assume_cap):
    """Direct Boolean/PB model: one native solver, no auxiliary CNF counter."""
    from variant_sat_utils import _load_z3
    z3 = _load_z3()
    if z3 is None:
        return None
    unknown = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"
    if budget <= 0:
        return set(), set(), "timeout"
    deadline = time.monotonic() + budget
    symbols = {cell: z3.Bool(f"ahk_{n}") for n, cell in enumerate(unknown)}
    solver = z3.SolverFor("QF_FD")
    clauses = []
    def exact(region, count):
        terms = []
        for x, y in region:
            if grid[y][x] == "F":
                count -= 1
            elif (x, y) in symbols:
                terms.append(symbols[x, y])
        if not 0 <= count <= len(terms):
            clauses.append(z3.BoolVal(False))
        elif count == 0:
            clauses.extend(z3.Not(v) for v in terms)
        elif count == len(terms):
            clauses.extend(terms)
        else:
            clauses.append(z3.PbEq([(s, 1) for s in terms], count))
    exact(((x, y) for y in range(h) for x in range(w)), total)
    for y, row in enumerate(grid):
        for x, value in enumerate(row):
            clue = _number(value)
            if clue is not None:
                region = knight_neighbors if variant == "K" else neighbors8
                exact(region(x, y, w, h), clue)
            if variant == "K" or value not in ("F", "#"):
                continue
            offsets = ((0, 1),) if variant == "H" else ((1, 2), (1, -2), (2, 1), (2, -1))
            for dx, dy in offsets:
                nx, ny = x + dx, y + dy
                if not (0 <= nx < w and 0 <= ny < h) or grid[ny][nx] not in ("F", "#"):
                    continue
                pair = [z3.Not(symbols[c]) for c in ((x, y), (nx, ny)) if c in symbols]
                clauses.append(z3.Or(pair) if pair else z3.BoolVal(False))
    solver.add(clauses)
    def check(*assumptions):
        ms = int(1000 * (deadline - time.monotonic()))
        if ms <= 0:
            return z3.unknown
        solver.set(timeout=ms)
        return solver.check(*assumptions)
    result = check()
    if result != z3.sat:
        return set(), set(), "inconsistent" if result == z3.unsat else "timeout"
    if not unknown:
        return set(), set(), "no-unknown"
    model = solver.model()
    polarity = {cell: z3.is_true(model.eval(v, model_completion=True)) for cell, v in symbols.items()}
    pending = dict(symbols)
    mines, safes = set(), set()
    while pending:
        cell, v = pending.popitem()
        result = check(z3.Not(v) if polarity[cell] else v)
        if result == z3.unsat:
            (mines if polarity[cell] else safes).add(cell)
        elif result == z3.sat:
            witness = solver.model()
            pending = {c: s for c, s in pending.items() if z3.is_true(witness.eval(s, model_completion=True)) == polarity[c]}
        else:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
    return mines, safes, "complete" if mines or safes else "no-forced"

def solve_detailed(grid, w, h, total, variant, budget=6.0, assume_cap=64):
    """Return forced cells and a status; timeouts never become proofs."""
    variant = variant.upper().strip("[] ‘’’")
    if variant in {"A", "H", "K"}:
        if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
            raise ValueError("grid dimensions do not match positive w and h")
        if not isinstance(total, int):
            raise ValueError("total must be an integer")
        native = _native_forced(grid, w, h, total, variant, budget, assume_cap)
        if native is not None:
            return native
        if variant == "H":
            return _solve_h_dp(grid, w, h, total, budget, assume_cap)
        if variant == "K":
            return _solve_cardinality(grid, w, h, total, variant, budget, assume_cap)
    sat, variables, unknown = _build_model(grid, w, h, total, variant)
    if not sat.ok:
        return set(), set(), "inconsistent"
    if not unknown:
        return set(), set(), "no-unknown"
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"

    deadline = time.time() + max(0.0, budget)
    result = sat.solve(deadline=deadline)
    if result is False:
        return set(), set(), "inconsistent"
    if result is None:
        return set(), set(), "timeout"

    mines, safes = set(), set()
    for cell in unknown:
        if time.time() >= deadline:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
        var = variables[cell]
        model_value = sat.model[var] == 1
        opposite = ((var << 1) | 1) if model_value else (var << 1)
        result = sat.solve([opposite], deadline=deadline)
        if result is False:
            (mines if model_value else safes).add(cell)
        elif result is None:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"

    return mines, safes, "complete" if mines or safes else "no-forced"
