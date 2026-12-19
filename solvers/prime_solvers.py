"""Exact standalone MV1 solvers for [D'], [E'] and [T'].

Every deduction is proved against the visible clues, mine total and full rule.
"""
import time
import os
from functools import lru_cache
from pathlib import Path
import sys

from sat import SAT, exactly

# Z3 is shipped with the repository's offline Python dependencies.  Keep the
# compact in-tree SAT solver as a fallback so importing this module remains
# possible in a minimal installation.
_z3 = None
if not os.environ.get("MV1_DISABLE_Z3"):
    try:  # pragma: no cover - availability depends on the runtime image
        import z3 as _z3
    except Exception:  # pragma: no cover
        _deps = Path(__file__).resolve().parents[1] / "tools" / "python_deps"
        if _deps.is_dir():
            sys.path.insert(0, str(_deps))
            try:
                import z3 as _z3
            except Exception:
                _z3 = None
from variant_sat_utils import force_from_model_z3


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def _base(grid, w, h, total):
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("grid dimensions do not match positive w and h")
    if not isinstance(total, int):
        raise ValueError("total must be an integer")
    sat = SAT()
    variables = {(x, y): sat.new_var() for y in range(h) for x in range(w)}
    unknown, flags = [], 0
    for cell, var in variables.items():
        value = grid[cell[1]][cell[0]]
        lit = var << 1
        if value == "#":
            unknown.append(cell)
        elif value == "F":
            sat.add_clause([lit])
            flags += 1
        else:
            sat.add_clause([lit ^ 1])
    exactly(sat, [variables[cell] << 1 for cell in unknown], total - flags)
    return sat, variables, unknown


def _number(value):
    if isinstance(value, str) and value.isascii():
        digits = value[1:] if value.startswith("-") else value
        if digits and digits.isdigit():
            return int(value)
    return None


def _ordinary_clues(sat, variables, grid, w, h):
    for y in range(h):
        for x in range(w):
            value = _number(grid[y][x])
            if value is not None:
                adjacent = list(neighbors8(x, y, w, h))
                flags = sum(grid[ny][nx] == "F" for nx, ny in adjacent)
                exactly(sat, [variables[(nx, ny)] << 1 for nx, ny in adjacent
                              if grid[ny][nx] == "#"], value - flags)


def _ship_rule(sat, variables, w, h):
    """Non-touching straight ships of length 1..4, including diagonal gaps.

    No diagonal mine pair also excludes an orthogonal bend or branch. Together
    with no five-mine straight run this is equivalent to the Battleship rule.
    """
    for x, y in variables:
        # Distinct ships cannot touch, including diagonally.
        for dx, dy in ((1, 1), (-1, 1)):
            other = x + dx, y + dy
            if other in variables:
                sat.add_clause([(variables[(x, y)] << 1) ^ 1,
                                (variables[other] << 1) ^ 1])
        # A ship is straight: no mine can have two perpendicular neighbours.
        adjacent = [(x + dx, y + dy) for dx, dy in
                    ((0, -1), (1, 0), (0, 1), (-1, 0))]
        adjacent = [cell for cell in adjacent if cell in variables]
        for i, left in enumerate(adjacent):
            for right in adjacent[i + 1:]:
                if left[0] != right[0] and left[1] != right[1]:
                    sat.add_clause([(variables[(x, y)] << 1) ^ 1,
                                    (variables[left] << 1) ^ 1,
                                    (variables[right] << 1) ^ 1])
        for dx, dy in ((1, 0), (0, 1)):
            cells = [(x + i * dx, y + i * dy) for i in range(5)]
            if cells[-1] in variables:
                sat.add_clause([(variables[c] << 1) ^ 1 for c in cells])


def _triple_rule(sat, variables, w, h):
    """Every mine belongs to a horizontal, vertical or diagonal triple."""
    witnesses = {cell: [] for cell in variables}
    for x, y in variables:
        for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
            cells = tuple((x + i * dx, y + i * dy) for i in range(3))
            if any(cell not in variables for cell in cells):
                continue
            witness = sat.new_var() << 1
            for cell in cells:
                mine = variables[cell] << 1
                sat.add_clause([witness ^ 1, mine])
                witnesses[cell].append(witness)
            sat.add_clause([*((variables[cell] << 1) ^ 1 for cell in cells), witness])
    for cell, var in variables.items():
        sat.add_clause([(var << 1) ^ 1, *witnesses[cell]])


def _and(sat, left, right):
    out = sat.new_var() << 1
    sat.add_clause([out ^ 1, left])
    sat.add_clause([out ^ 1, right])
    sat.add_clause([out, left ^ 1, right ^ 1])
    return out


def _prefix_literals(sat, variables, grid, x, y, dx, dy, w, h, true_lit):
    """Literals meaning the first k cells in this ray are all safe."""
    out = []
    prefix = true_lit
    nx, ny = x, y
    while True:
        nx += dx
        ny += dy
        if not (0 <= nx < w and 0 <= ny < h):
            break
        value = grid[ny][nx]
        if value == "F":
            prefix = true_lit ^ 1
        elif value == "#" and prefix != (true_lit ^ 1):
            safe = (variables[(nx, ny)] << 1) ^ 1
            prefix = safe if prefix == true_lit else _and(sat, prefix, safe)
        out.append(prefix)
    return out


def _cave2_rule(sat, variables, grid, w, h):
    true_lit = sat.new_var() << 1
    sat.add_clause([true_lit])
    for y in range(h):
        for x in range(w):
            clue = _number(grid[y][x])
            if clue is None:
                continue
            horizontal, vertical = [], []
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                prefix = _prefix_literals(sat, variables, grid, x, y, dx, dy, w, h, true_lit)
                (horizontal if dx else vertical).extend(prefix)
            # The game reports the signed horizontal-minus-vertical difference;
            # the clue center contributes equally to both and cancels.
            # H - V = clue is H + sum(not vertical) = clue + len(vertical).
            # This single cardinality equation avoids a cross product of
            # horizontal and vertical count states.  Remove known constants
            # before building the counter to keep late-game models small.
            terms = horizontal + [lit ^ 1 for lit in vertical]
            target = clue + len(vertical) - terms.count(true_lit)
            exactly(sat, [lit for lit in terms
                          if lit not in (true_lit, true_lit ^ 1)], target)


def _build_model(grid, w, h, total, variant):
    if variant not in ("D'", "E'", "T'"):
        raise ValueError("variant must be D', E' or T'")
    sat, variables, unknown = _base(grid, w, h, total)
    if variant == "E'":
        _cave2_rule(sat, variables, grid, w, h)
    else:
        _ordinary_clues(sat, variables, grid, w, h)
        if variant == "D'":
            _ship_rule(sat, variables, w, h)
        else:
            _triple_rule(sat, variables, w, h)
    return sat, variables, unknown


def _z3_exact(terms, n):
    if not 0 <= n <= len(terms):
        return _z3.BoolVal(False)
    if not terms:
        return _z3.BoolVal(True)
    return _z3.PbEq([(term, 1) for term in terms], n)


@lru_cache(maxsize=12)
def _z3_layout(w, h, variant):
    # These formulas depend on geometry only. A fresh Solver below receives
    # independent visible facts for every turn; no board state is shared.
    cells = {(x, y): _z3.Bool(f'p_{x}_{y}') for y in range(h) for x in range(w)}
    rules = []
    if variant == "D'":
        for (x, y), mine in cells.items():
            for dx in (-1, 1):
                if (x+dx, y+1) in cells:
                    rules.append(_z3.Or(_z3.Not(mine), _z3.Not(cells[x+dx, y+1])))
            # The diagonal gap already forbids bends/branches.
            for dx, dy in ((1, 0), (0, 1)):
                if (x+4*dx, y+4*dy) in cells:
                    rules.append(_z3.Or(*[_z3.Not(cells[x+i*dx, y+i*dy]) for i in range(5)]))
    elif variant == "T'":
        supports = {p: [] for p in cells}
        for x, y in cells:
            for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
                if (x+2*dx, y+2*dy) in cells:
                    triple = [(x+i*dx, y+i*dy) for i in range(3)]
                    term = _z3.And(*[cells[p] for p in triple])
                    for p in triple:
                        supports[p].append(term)
        rules.extend(_z3.Implies(cells[p], _z3.Or(*options)) for p, options in supports.items())
    elif variant != "E'":
        raise ValueError('unsupported prime variant')
    return cells, rules


@lru_cache(maxsize=4096)
def _z3_clue(w, h, variant, x, y, n):
    cells, _ = _z3_layout(w, h, variant)
    if variant != "E'":
        return _z3_exact([cells[p] for p in neighbors8(x, y, w, h)], n)
    # A prefix is visible iff every cell in it is safe. H - V = n
    # iff H + sum(not visible vertical prefixes) = n + (h - 1).
    terms = []
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        ray = []
        nx, ny = x+dx, y+dy
        while (nx, ny) in cells:
            ray.append(_z3.Not(cells[nx, ny]))
            visible = _z3.And(*ray)
            terms.append(visible if dx else _z3.Not(visible))
            nx, ny = nx+dx, ny+dy
    return _z3_exact(terms, n + h - 1)


def _build_z3_model(grid, w, h, total, variant):
    if _z3 is None:
        return None
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError('grid dimensions do not match positive w and h')
    if not isinstance(total, int):
        raise ValueError('total must be an integer')
    cells, rules = _z3_layout(w, h, variant)
    solver = _z3.SolverFor('QF_FD')
    facts = list(rules)
    unknown = []
    flags = 0
    for (x, y), var in cells.items():
        value = grid[y][x]
        if value == '#':
            unknown.append((x, y))
        elif value == 'F':
            flags += 1
            facts.append(var)
        else:
            facts.append(_z3.Not(var))
            n = _number(value)
            if n is not None:
                facts.append(_z3_clue(w, h, variant, x, y, n))
    facts.append(_z3_exact([cells[p] for p in unknown], total-flags))
    solver.add(*facts)
    return solver, cells, unknown


def _solve_z3_detailed(grid, w, h, total, variant, budget, assume_cap):
    built = _build_z3_model(grid, w, h, total, variant)
    if built is None:
        return None
    solver, variables, unknown = built
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"
    deadline = time.time() + max(0.0, budget)

    def check():
        remaining = max(1, int((deadline - time.time()) * 1000))
        solver.set(timeout=remaining)
        return solver.check()

    if time.time() >= deadline:
        return set(), set(), "timeout"
    result = check()
    if result == _z3.unsat:
        return set(), set(), "inconsistent"
    if result != _z3.sat:
        return set(), set(), "timeout"
    if not unknown:
        return set(), set(), "no-unknown"
    model = solver.model()
    mines, safes = set(), set()
    # Peripheral variables first tends to make the first UNSAT proofs small;
    # unlike the SAT fallback, this is only a performance hint for Z3.
    order = sorted(unknown, key=lambda cell: (len(list(neighbors8(*cell, w, h))), cell[1], cell[0]))
    for cell in order:
        if time.time() >= deadline:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
        var = variables[cell]
        is_mine = _z3.is_true(model.eval(var, model_completion=True))
        solver.push()
        solver.add(_z3.Not(var) if is_mine else var)
        result = check()
        solver.pop()
        if result == _z3.unsat:
            (mines if is_mine else safes).add(cell)
        elif result == _z3.unknown:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
    return mines, safes, "complete" if mines or safes else "no-forced"


def solve(grid, w, h, total, variant, budget=6.0, assume_cap=64):
    mines, safes, _ = solve_detailed(grid, w, h, total, variant, budget, assume_cap)
    return mines, safes


def solve_detailed(grid, w, h, total, variant, budget=6.0, assume_cap=64):
    z3_result = _solve_z3_detailed(grid, w, h, total, variant, budget, assume_cap)
    if z3_result is not None:
        return z3_result
    deadline = time.time() + max(0.0, budget)
    sat, variables, unknown = _build_model(grid, w, h, total, variant)
    # Use the bundled Z3 engine when available; the in-tree CDCL solver is
    # retained as a portable fallback for environments without that optional
    # dependency.  Prime variants spend most of their time proving UNSAT
    # opposite assignments, where Z3 is substantially faster.
    z3_result = force_from_model_z3(sat, variables, unknown, budget, assume_cap)
    if z3_result is not None:
        return z3_result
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
    # Query low-activity board variables first.  In this model the high
    # activity cells are usually hubs of the global cardinality and local
    # rule encodings.  Asking for their opposite early can trigger an
    # expensive UNSAT proof before cheap peripheral deductions simplify the
    # learnt database.  The order only affects performance, never the proof
    # obligations or returned forced moves.
    query_order = sorted(unknown, key=lambda cell: (sat.act[variables[cell]], cell[1], cell[0]))
    for cell in query_order:
        if time.time() >= deadline:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
        var = variables[cell]
        # SAT.model stores 1 for true and -1 for false; Python treats -1 as
        # truthy, so compare explicitly before forming the opposite literal.
        value = sat.model[var]
        if value not in (1, -1):
            return mines, safes, "timeout"
        is_mine = value == 1
        # Query the opposite assignment: a model-safe cell is tested as a
        # mine, while a model-mine is tested as safe.
        opposite = ((var << 1) | 1) if is_mine else (var << 1)
        result = sat.solve([opposite], deadline=deadline)
        if result is False:
            (mines if is_mine else safes).add(cell)
        elif result is None:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
    return mines, safes, "complete" if mines or safes else "no-forced"
