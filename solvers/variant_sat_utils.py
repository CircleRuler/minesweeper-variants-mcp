"""Shared SAT helpers for exact standalone variant solvers."""
import os
import sys
import time
from pathlib import Path

from sat import SAT, exactly


def _load_z3():
    """Load the optional bundled Z3 runtime when it is available.

    The desktop bundle keeps Python dependencies next to the repository, but
    the plain developer interpreter does not put that directory on sys.path.
    Keep the import optional so every solver still has the in-tree SAT
    fallback when the bundle is absent.
    """
    if os.environ.get("MV1_DISABLE_Z3"):
        return None
    try:
        import z3  # type: ignore
        return z3
    except ImportError:
        deps = Path(__file__).resolve().parents[1] / "tools" / "python_deps"
        if not (deps / "z3").is_dir():
            return None
        path = str(deps)
        if path not in sys.path:
            sys.path.insert(0, path)
        try:
            import z3  # type: ignore
            return z3
        except ImportError:
            return None


def force_from_model_z3(sat, variables, unknown, budget=6.0, assume_cap=64):
    """Find forced cells with the optional Z3 backend.

    SAT already stores a CNF, so translating it to Z3 is mechanical. A single
    incremental Z3 solver then proves each cell's opposite value with
    push/pop. This is useful for sparse rainbow boards where the in-tree CDCL
    solver can spend minutes proving one UNSAT query.
    The return shape matches force_from_model.
    """
    z3 = _load_z3()
    if z3 is None:
        return None
    if not sat.ok:
        return set(), set(), "inconsistent"
    if len(unknown) > assume_cap:
        return set(), set(), "too-many-unknown"
    deadline = time.time() + max(0.0, budget)
    if time.time() >= deadline:
        return set(), set(), "timeout"

    symbols = [None] + [z3.Bool(f"mv1_v{idx}") for idx in range(1, sat.n + 1)]
    solver = z3.Solver()

    def expr(lit):
        value = symbols[lit >> 1]
        return value if (lit & 1) == 0 else z3.Not(value)

    for lit in sat.units:
        solver.add(expr(lit))
    for clause in sat.clauses:
        solver.add(z3.Or(*(expr(lit) for lit in clause)))

    def set_timeout():
        remaining = deadline - time.time()
        if remaining <= 0:
            return False
        solver.set(timeout=max(1, int(remaining * 1000)))
        return True

    if not set_timeout():
        return set(), set(), "timeout"
    result = solver.check()
    if result == z3.unsat:
        return set(), set(), "inconsistent"
    if result != z3.sat:
        return set(), set(), "timeout"
    model = solver.model()
    mines, safes = set(), set()
    query_order = sorted(unknown, key=lambda cell: (-sat.act[variables[cell]], cell[1], cell[0]))
    for cell in query_order:
        if not set_timeout():
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
        symbol = symbols[variables[cell]]
        is_mine = z3.is_true(model.eval(symbol, model_completion=True))
        solver.push()
        solver.add(symbol != is_mine)
        result = solver.check()
        solver.pop()
        if result == z3.unsat:
            (mines if is_mine else safes).add(cell)
        elif result == z3.unknown:
            return mines, safes, "partial-timeout" if mines or safes else "timeout"
    return mines, safes, "complete" if mines or safes else "no-forced"


def clue_number(value):
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value and value.isdigit():
        return int(value)
    return None


def build_board(grid, w, h, total):
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("grid dimensions do not match positive w and h")
    if not isinstance(total, int):
        raise ValueError("total must be an integer")
    sat = SAT()
    variables = {(x, y): sat.new_var() for y in range(h) for x in range(w)}
    unknown, flags = [], 0
    for (x, y), var in variables.items():
        value = grid[y][x]
        if value == "#":
            unknown.append((x, y))
        else:
            sat.add_clause([(var << 1) if value == "F" else ((var << 1) | 1)])
            flags += value == "F"
    exactly(sat, [variables[cell] << 1 for cell in unknown], total - flags)
    return sat, variables, unknown


def forbid_pattern(sat, variables, cells, mine_bits):
    """Forbid one assignment to `cells`; mine_bits uses the same bit order."""
    clause = []
    for i, cell in enumerate(cells):
        lit = variables[cell] << 1
        clause.append((lit ^ 1) if (mine_bits >> i) & 1 else lit)
    sat.add_clause(clause)


def force_from_model(sat, variables, unknown, budget=6.0, assume_cap=64):
    # sat.SAT.solve compares its deadline to time.time(), so use the same clock.
    deadline = time.time() + max(0.0, budget)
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
    # Query low-activity cells first.  High-activity variables tend to be
    # involved in many learned clauses and can make an UNSAT opposite query
    # disproportionately expensive; the low-activity order is much faster on
    # the sparse hard boards while preserving proof correctness.
    query_order = sorted(unknown, key=lambda cell: (sat.act[variables[cell]], cell[1], cell[0]))
    for cell in query_order:
        if time.time() >= deadline:
            status = "partial-timeout" if mines or safes else "timeout"
            return mines, safes, status
        var = variables[cell]
        model_value = sat.model[var]
        opposite = ((var << 1) | 1) if model_value == 1 else (var << 1)
        result = sat.solve([opposite], deadline=deadline)
        if result is False:
            (mines if model_value == 1 else safes).add(cell)
        elif result is None:
            status = "partial-timeout" if mines or safes else "timeout"
            return mines, safes, status
    return mines, safes, "complete" if mines or safes else "no-forced"
