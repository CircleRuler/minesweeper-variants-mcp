"""Bit-mask constraint proofs specialized for the MV1 Q, C and V boards."""
from functools import lru_cache
from time import monotonic


@lru_cache(maxsize=32)
def geometry(w, h):
    near = [sum(1 << (yy*w+xx) for yy in range(max(y-1, 0), min(h, y+2))
                for xx in range(max(x-1, 0), min(w, x+2)) if (xx, yy) != (x, y))
            for y in range(h) for x in range(w)]
    squares = [(3 | (3 << w)) << (y*w+x) for y in range(h-1) for x in range(w-1)]
    return near, squares


def prove(grid, w, h, total, rule, budget=6.0, assume_cap=10000):
    if w <= 0 or h <= 0 or len(grid) != h or any(len(row) != w for row in grid):
        raise ValueError("invalid dimensions")
    near, squares = geometry(w, h)
    board = [c for row in grid for c in row]
    unknown = sum(1 << i for i, c in enumerate(board) if c == "#")
    flags = sum(1 << i for i, c in enumerate(board) if c == "F")
    full = (1 << len(board))-1
    if not unknown:
        return set(), set(), "no-unknown"
    if unknown.bit_count() > assume_cap:
        return set(), set(), "too-many-unknown"
    deadline = monotonic() + budget
    eq = [(near[i], int(c)) for i, c in enumerate(board) if str(c).isdigit()]
    eq.append((full, total))
    # Eliminate already revealed cells. Equalities on nested sets yield
    # another exact count on the difference, without looking at hidden clues.
    eq = {(mask & unknown, n - (flags & mask).bit_count()) for mask,n in eq}
    small = [(m,n) for m,n in eq if m and m != unknown]
    eq.update((b ^ a, nb-na) for a,na in small for b,nb in small if a != b and a & b == a)
    constraints = sorted((m,n,n) for m,n in eq)
    if rule == "Q":
        constraints.extend((s & unknown,1,4) for s in squares if not s & flags)
    freq = [sum(1 for mask,lo,hi in constraints if mask & (1<<i)) for i in range(len(board))]
    order = sorted(range(len(board)), key=lambda i: -freq[i])
    left = sum(1 << (y*w) for y in range(h))
    right = left << (w-1)
    def component(seed, potential):
        current = seed
        while True:
            row = current | ((current & ~left) >> 1) | ((current & ~right) << 1)
            new = (row | (row >> w) | (row << w)) & potential
            if new == current:
                return current
            current = new

    def find(m, s, prefer=0):
        if monotonic() >= deadline:
            raise TimeoutError
        while True:
            old = m | s
            if m & s:
                return None
            for mask, lo, hi in constraints:
                filled = (mask & m).bit_count()
                free = mask & ~(m | s)
                n = free.bit_count()
                if filled > hi or filled + n < lo:
                    return None
                if filled == hi:
                    s |= free
                elif filled + n == lo:
                    m |= free
            if rule == "C" and total:
                known = flags | m
                potential = flags | (unknown & ~s)
                pending = potential
                while pending:
                    seed = known & -known if pending == potential and known else pending & -pending
                    group = component(seed, pending)
                    if group & known:
                        if known & ~group or group.bit_count() < total:
                            return None
                        s |= unknown & ~group
                        break
                    if group.bit_count() < total:
                        s |= group
                    pending &= ~group
            if old == m | s:
                break
        free = unknown & ~(m | s)
        if not free:
            return m
        bit = next(1<<i for i in order if free & (1<<i))
        if bit & prefer:
            first = find(m|bit, s, prefer)
            return first if first is not None else find(m, s|bit, prefer)
        first = find(m, s|bit, prefer)
        return first if first is not None else find(m|bit, s, prefer)

    mines, safes = set(), set()
    try:
        model = find(0, 0)
        if model is None:
            return mines, safes, "inconsistent"
        candidates = unknown
        for i in order:
            bit = 1 << i
            if not bit & candidates:
                continue
            witness = find(0 if bit & model else bit, bit if bit & model else 0, ~model)
            if witness is None:
                (mines if bit & model else safes).add((i % w, i // w))
            else:
                candidates &= ~(witness ^ model)
    except TimeoutError:
        return mines, safes, "partial-timeout" if mines or safes else "timeout"
    return mines, safes, "complete" if mines or safes else "no-forced"

def prove_bounded(grid, w, h, total, rule, budget=6.0, ranked=False):
    """Escalate only costly Q/C boards to incremental finite-domain SAT."""
    start = monotonic()
    result = prove(grid, w, h, total, rule, min(budget, 0.080))
    if result[2] != "timeout":
        return result
    from variant_sat_utils import _load_z3
    z = _load_z3()
    if z is None:
        return prove(grid, w, h, total, rule, max(0.0, budget - (monotonic()-start)))
    deadline = start + budget
    near, squares = geometry(w,h)
    board = [c for row in grid for c in row]
    unknown = [i for i,c in enumerate(board) if c == "#"]
    flags = {i for i,c in enumerate(board) if c == "F"}
    var = {i:z.Bool(f"mine_{i}") for i in unknown}
    solver = z.Solver()
    def count(indices, wanted):
        remaining = wanted - len(flags & indices)
        args = [(var[i],1) for i in indices if i in var]
        if remaining < 0 or remaining > len(args):
            solver.add(False)
        elif args:
            solver.add(z.PbEq(args, remaining))
    count(set(range(w*h)),total)
    for i,c in enumerate(board):
        if str(c).isdigit():
            count({j for j in range(w*h) if near[i] & (1 << j)},int(c))
    if rule == "Q":
        for mask in squares:
            if not any(mask & (1 << i) for i in flags):
                solver.add(z.Or([var[i] for i in unknown if mask & (1 << i)]))
    if rule == "C" and ranked and total > 1:
        # Strictly descending parent ranks terminate at one canonical mined
        # root. Conversely, graph distances from the root witness any connected
        # layout. Rank variables never refer to hidden clues or the solution.
        nodes = sorted(set(unknown) | flags)
        key = lambda i: var[i] if i in var else z.BoolVal(True)
        width = max(1, (total-1).bit_length())
        ranks = {i:z.BitVec(f"rank_{i}", width) for i in nodes}
        root = min(flags) if flags else None
        prior_empty = z.BoolVal(True)
        for i in nodes:
            parent = [z.And(key(j), z.ULT(ranks[j],ranks[i])) for j in nodes if near[i] & (1<<j)]
            exempt = z.BoolVal(i == root) if root is not None else prior_empty
            solver.add(z.Implies(key(i),z.Or([exempt] + parent)))
            if root is None:
                following = z.Bool(f"empty_to_{i}")
                solver.add(following == z.And(prior_empty,z.Not(key(i))))
                prior_empty = following
    def check(assumptions):
        while monotonic() < deadline:
            solver.set(timeout=max(1,int(1000*(deadline-monotonic()))))
            status = solver.check(*assumptions)
            if status == z.unsat:
                return None
            if status != z.sat:
                raise TimeoutError
            model = solver.model()
            layout = flags | {i for i in unknown if z.is_true(model.eval(var[i], model_completion=True))}
            if rule != "C" or ranked or not layout:
                return layout
            # A proper component of this total-sized layout is too small to
            # hold all mines. Any mine surviving inside it must have a mined
            # path crossing the boundary. These cuts also hold in later probes.
            pending = layout.copy()
            while pending:
                seed = pending.pop()
                group, todo = {seed}, [seed]
                while todo:
                    v = todo.pop()
                    adj = {j for j in pending if near[v] & (1 << j)}
                    group.update(adj); todo.extend(adj); pending -= adj
                if group == layout:
                    return layout
                mask = 0
                for i in group:
                    mask |= near[i]
                boundary = z.Or([var[i] for i in unknown if i not in group and mask & (1 << i)])
                if flags & group:
                    solver.add(boundary)
                else:
                    solver.add(z.Implies(z.Or([var[i] for i in group]),boundary))
        raise TimeoutError
    mines, safes = set(), set()
    try:
        base = check([])
        if base is None:
            return mines,safes,"inconsistent"
        candidates = set(unknown)
        for i in unknown:
            if i not in candidates:
                continue
            other = check([z.Not(var[i]) if i in base else var[i]])
            if other is None:
                (mines if i in base else safes).add((i%w,i//w))
            else:
                candidates -= other ^ base
    except TimeoutError:
        return mines,safes,"partial-timeout" if mines or safes else "timeout"
    return mines,safes,"complete" if mines or safes else "no-forced"
