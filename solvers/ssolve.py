"""Exact solver for standalone [S] snake puzzles.

The mine cells must form one four-connected simple path.  Every mine has
orthogonal degree 1 or 2, exactly two mines have degree 1, and the ordinary
eight-neighbour clues remain active.  When the bundled Z3 runtime is present,
connectivity is added lazily with valid component cuts; the in-tree SAT
fallback uses a rank witness for the same connected-path condition.
"""

import time

from sat import SAT, exactly
from variant_sat_utils import force_from_model_z3, force_from_model, _load_z3


def neighbors8(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def neighbors4(x, y, w, h):
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h:
            yield nx, ny


def _lit(var, value=True):
    return (var << 1) if value else ((var << 1) | 1)


def _add_snake_constraints(sat, variables, w, h, total):
    """Add degree, endpoint and connected-path constraints."""
    # A rank is a witness for connectivity.  Ranks need not be distinct;
    # strict descent along a four-neighbour edge is sufficient to reach the
    # unique rank-0 root.
    rank = {}
    for y in range(h):
        for x in range(w):
            for k in range(total):
                rank[(x, y, k)] = sat.new_var()

    rank0 = []
    for y in range(h):
        for x in range(w):
            mine = variables[(x, y)]
            rv = [rank[(x, y, k)] for k in range(total)]
            # mine iff one rank is selected; ranks are mutually exclusive.
            sat.add_clause([_lit(mine, False)] + [_lit(v) for v in rv])
            for v in rv:
                sat.add_clause([_lit(v, False), _lit(mine)])
            for i in range(len(rv)):
                for j in range(i + 1, len(rv)):
                    sat.add_clause([_lit(rv[i], False), _lit(rv[j], False)])
            rank0.append(rv[0])
            for k in range(1, total):
                lower = []
                for nx, ny in neighbors4(x, y, w, h):
                    lower.extend(rank[(nx, ny, j)] for j in range(k))
                sat.add_clause([_lit(rank[(x, y, k)], False)] + [_lit(v) for v in lower])
    exactly(sat, [_lit(v) for v in rank0], 1)

    endpoints = []
    for y in range(h):
        for x in range(w):
            mine = variables[(x, y)]
            ns = [variables[p] for p in neighbors4(x, y, w, h)]
            # A mine has at least one and at most two four-neighbours.
            sat.add_clause([_lit(mine, False)] + [_lit(v) for v in ns])
            for i in range(len(ns)):
                for j in range(i + 1, len(ns)):
                    for k in range(j + 1, len(ns)):
                        sat.add_clause([_lit(mine, False), _lit(ns[i], False),
                                         _lit(ns[j], False), _lit(ns[k], False)])

            endpoint = sat.new_var()
            endpoints.append(endpoint)
            sat.add_clause([_lit(endpoint, False), _lit(mine)])
            sat.add_clause([_lit(endpoint, False)] + [_lit(v) for v in ns])
            for i in range(len(ns)):
                for j in range(i + 1, len(ns)):
                    sat.add_clause([_lit(endpoint, False), _lit(ns[i], False), _lit(ns[j], False)])
            # If mine has exactly one neighbour, it must be marked endpoint.
            for i, one in enumerate(ns):
                others = [_lit(v) for j, v in enumerate(ns) if j != i]
                sat.add_clause([_lit(mine, False), _lit(one, False)] + others + [_lit(endpoint)])
    exactly(sat, [_lit(v) for v in endpoints], 2)


def _build_model(grid, w, h, total):
    if total <= 0:
        return None, {}, []
    sat = SAT()
    variables = {(x, y): sat.new_var() for y in range(h) for x in range(w)}
    unknown = []
    for y in range(h):
        for x in range(w):
            value = grid[y][x]
            var = variables[(x, y)]
            if value == "#":
                unknown.append((x, y))
            elif value == "F":
                sat.add_clause([_lit(var)])
            else:
                sat.add_clause([_lit(var, False)])
    exactly(sat, [_lit(v) for v in variables.values()], total)

    # Ordinary eight-neighbour numeric clues.
    for y in range(h):
        for x in range(w):
            value = grid[y][x]
            if isinstance(value, str) and value.isdigit():
                around = [variables[p] for p in neighbors8(x, y, w, h)]
                exactly(sat, [_lit(v) for v in around], int(value))

    _add_snake_constraints(sat, variables, w, h, total)
    return sat, variables, unknown


def _mine_components(mines, w, h):
    remaining = set(mines)
    components = []
    while remaining:
        root = remaining.pop()
        component = {root}
        stack = [root]
        while stack:
            x, y = stack.pop()
            for cell in neighbors4(x, y, w, h):
                if cell in remaining:
                    remaining.remove(cell)
                    component.add(cell)
                    stack.append(cell)
        components.append(component)
    return components


def _solve_z3_cegar(grid, w, h, total, budget, assume_cap):
    """Native Boolean cardinalities, lazy cycle cuts and batched backbone queries."""
    z3 = _load_z3()
    if z3 is None:
        return None
    cells = [(x, y) for y in range(h) for x in range(w)]
    unknown = [p for p in cells if grid[p[1]][p[0]] == "#"]
    if total <= 0:
        return set(), set(), "no-mines"
    if not unknown:
        return set(), set(), "no-unknown"
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"
    deadline = time.monotonic() + max(0, budget)
    solver = z3.SolverFor("QF_FD")
    symbols = {p: z3.Bool(f"s{p[1]*w+p[0]}") for p in cells}
    def eq(ns, k):
        return z3.PbEq([(v, 1) for v in ns], k) if ns else z3.BoolVal(k == 0)
    constraints, ends = [], []
    for p in cells:
        x, y = p
        v = symbols[p]
        c = grid[y][x]
        if c != "#":
            constraints.append(v if c == "F" else z3.Not(v))
        if isinstance(c, str) and c.isdigit():
            constraints.append(eq([symbols[q] for q in neighbors8(x,y,w,h)], int(c)))
        ns = [symbols[q] for q in neighbors4(x,y,w,h)]
        constraints.append(z3.Implies(v, z3.Or(*ns)))
        if len(ns) > 2:
            constraints.append(z3.Implies(v, z3.AtMost(*ns, 2)))
        ends.append(z3.And(v, eq(ns, 1)))
        if x and y:
            constraints.append(z3.Not(z3.And(v, symbols[x-1,y], symbols[x,y-1], symbols[x-1,y-1])))
    constraints.append(eq(ends, 2))
    # Every step flips the checkerboard colour, so each colour has floor/ceil(n/2) mines.
    for colour in (0, 1):
        group = [symbols[p] for p in cells if sum(p)%2 == colour]
        if total%2 == 0:
            constraints.append(eq(group, total//2))
        else:
            constraints.append(z3.Or(eq(group, total//2), eq(group, total//2+1)))
    if total%2:
        constraints.append(eq(list(symbols.values()), total))
    solver.add(*constraints)
    def next_model(assumptions):
        while (left := deadline - time.monotonic()) > 0:
            solver.set(timeout=max(1, int(left*1000)))
            status = solver.check(*assumptions)
            if status != z3.sat:
                return status, None
            model = solver.model()
            mines = {p for p in cells if z3.is_true(model.eval(symbols[p]))}
            parts = _mine_components(mines, w, h)
            if len(parts) == 1:
                return status, mines
            # The two endpoints belong to the only path component. All others
            # are cycles: no connected simple path can contain a whole cycle.
            for part in parts:
                if all(sum(q in part for q in neighbors4(*p,w,h)) == 2 for p in part):
                    solver.add(z3.Or(*[z3.Not(symbols[p]) for p in part]))
                else:
                    # The path component is also too short. Keeping its mines
                    # requires at least one new neighbour on its boundary.
                    boundary = {q for p in part for q in neighbors4(*p,w,h)} - part
                    solver.add(z3.Or(*([z3.Not(symbols[p]) for p in part] +
                                      [symbols[q] for q in boundary])))
        return z3.unknown, None
    status, base = next_model([])
    if status != z3.sat:
        return set(), set(), "inconsistent" if status == z3.unsat else "timeout"
    remaining = set(unknown)
    while remaining:
        flips = [z3.Not(symbols[p]) if p in base else symbols[p] for p in sorted(remaining)]
        status, other = next_model([z3.Or(*flips)])
        if status == z3.unsat:
            return remaining & base, remaining - base, "complete"
        if status != z3.sat:
            return set(), set(), "timeout"
        remaining -= base ^ other
    return set(), set(), "no-forced"

def solve_detailed(grid, w, h, total, budget=6.0, assume_cap=64):
    # Prefer the lazy connectivity model when the bundled Z3 runtime is
    # available.  It avoids the O(board * total) rank witness.  The return
    # value is None only when Z3 is unavailable, in which case the exact
    # in-tree SAT model below remains the compatibility fallback.
    z3_result = _solve_z3_cegar(grid, w, h, total, budget, assume_cap)
    if z3_result is not None:
        return z3_result
    sat, variables, unknown = _build_model(grid, w, h, total)
    if sat is None:
        return set(), set(), "no-mines"
    if not unknown:
        return set(), set(), "no-unknown"
    if len(unknown) > assume_cap:
        # S ranks are more expensive than ordinary clues, but Z3 can still
        # handle the normal 7x7/8x8 boards.  Keep the cap as a safety valve.
        return set(), set(), "too-many-unknown"
    result = force_from_model_z3(sat, variables, unknown, budget=budget,
                                 assume_cap=assume_cap)
    if result is not None:
        return result
    return force_from_model(sat, variables, unknown, budget=budget,
                            assume_cap=assume_cap)


def solve(grid, w, h, total, budget=6.0, assume_cap=64):
    mines, safes, _ = solve_detailed(grid, w, h, total, budget, assume_cap)
    return mines, safes
