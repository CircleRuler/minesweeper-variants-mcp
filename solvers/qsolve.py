"""联合约束求解器：标准数字线索 + [Q] 的「每个 2x2 至少一个雷」+ 全局雷数。

坐标统一 (x, y) = (列, 行)，与 get_board 的 grid[y][x] 一致。

三条推理来源：
  1) 数字线索：周围 8 格的雷数恰好等于数字
  2) [Q] 约束：每个 2x2 区块至少 1 颗雷
  3) 全局雷数：剩余雷数 == 未翻开格数 => 全是雷；== 0 => 全安全

关键点：2x2 约束会把整块棋盘连成一个巨大连通分量（7x7 有 36 个块），
直接枚举 2^45 不可能。所以分两层：
  - 数字线索单独聚簇枚举（簇通常很小）
  - 再以每个线索格 / 每个未满足的 2x2 块为中心开局部窗口，窗口内联合枚举
窗口取「未知格不超过 cap」的最大半径，保证规模可控。
"""

import time

try:
    from variant_sat_utils import _load_z3
except ImportError:  # pragma: no cover - direct source execution fallback
    _load_z3 = lambda: None


def neighbors8(x, y, w, h):
    out = []
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                out.append((nx, ny))
    return out


def popcount(v):
    return bin(v).count("1")


def _z3_complete(grid, w, h, total, budget=1.0):
    """Prove forced cells from the complete visible [Q] model.

    The iterative heuristic marks newly safe cells as an internal safe marker
    because it cannot know the clue that a real click would reveal. This
    helper runs on the caller visible grid and never invents a clue.
    """
    z3 = _load_z3()
    if z3 is None or w <= 0 or h <= 0:
        return set(), set()
    if len(grid) != h or any(len(row) != w for row in grid):
        return set(), set()
    unknown = [(x, y) for y in range(h) for x in range(w)
               if grid[y][x] == "#"]
    if not unknown:
        return set(), set()
    variables = {(x, y): z3.Bool("q_%d_%d" % (x, y))
                 for y in range(h) for x in range(w)}
    solver = z3.Solver()
    solver.set(timeout=max(1, int(float(budget) * 1000)))
    for y in range(h):
        for x in range(w):
            value = grid[y][x]
            if value == "F":
                solver.add(variables[(x, y)])
            elif value != "#":
                solver.add(z3.Not(variables[(x, y)]))
    solver.add(z3.Sum([z3.If(variables[(x, y)], 1, 0)
                       for y in range(h) for x in range(w)]) == total)
    for y in range(h):
        for x in range(w):
            value = grid[y][x]
            if not value.isdigit():
                continue
            solver.add(z3.Sum([z3.If(variables[cell], 1, 0)
                               for cell in neighbors8(x, y, w, h)]) == int(value))
    for by in range(h - 1):
        for bx in range(w - 1):
            cells = ((bx, by), (bx + 1, by),
                     (bx, by + 1), (bx + 1, by + 1))
            solver.add(z3.Or(*(variables[cell] for cell in cells)))
    if solver.check() != z3.sat:
        return set(), set()
    model = solver.model()
    mines, safes = set(), set()
    for cell in unknown:
        value = z3.is_true(model.eval(variables[cell], model_completion=True))
        solver.push()
        solver.add(variables[cell] != value)
        result = solver.check()
        solver.pop()
        if result == z3.unsat:
            (mines if value else safes).add(cell)
    return mines, safes


def enum(vars_list, cons, cap_sols=200000):
    """枚举满足 cons 的全部赋值，返回 (必然雷, 必然安全)。

    cons: [(mask, need)]  含义 popcount(bits & mask) == need
    用 DFS + 前向检查剪枝；解数超过 cap 时放弃（返回空，保证不下错结论）。
    """
    n = len(vars_list)
    if n == 0:
        return set(), set()
    var_cons = [[] for _ in range(n)]
    for ci, (mask, need) in enumerate(cons):
        for i in range(n):
            if mask & (1 << i):
                var_cons[i].append(ci)
    if not any(var_cons):
        return set(), set()          # 没有任何约束，无法定论

    # 参与约束多的变量先定，剪枝更强
    order = sorted(range(n), key=lambda i: -len(var_cons[i]))
    full = (1 << n) - 1
    always = [full]
    never = [full]
    found = [0]
    cnt = [0] * len(cons)
    asg = [0] * len(cons)

    def ok_partial(ci):
        mask, need = cons[ci]
        left = popcount(mask) - asg[ci]
        c = cnt[ci]
        return c <= need and c + left >= need

    def dfs(k, bits):
        if found[0] > cap_sols:
            return
        if k == n:
            always[0] &= bits
            never[0] &= bits ^ full
            found[0] += 1
            return
        vi = order[k]
        bit = 1 << vi
        for val in (0, 1):
            good = True
            touched = []
            for ci in var_cons[vi]:
                cnt[ci] += val
                asg[ci] += 1
                touched.append(ci)
                if not ok_partial(ci):
                    good = False
                    break
            if good:
                dfs(k + 1, bits | (bit if val else 0))
            for ci in touched:
                cnt[ci] -= val
                asg[ci] -= 1
            if found[0] > cap_sols:
                return

    dfs(0, 0)
    if found[0] == 0 or found[0] > cap_sols:
        return set(), set()
    m = {vars_list[i] for i in range(n) if always[0] & (1 << i)}
    s = {vars_list[i] for i in range(n) if never[0] & (1 << i)}
    return m, s


def numeric_cons(grid, w, h, region=None):
    """收集数字线索约束。region 非空时只收「8 邻域完全落在 region 内」的线索。

    返回 [(未知格列表, need)]。
    """
    out = []
    for y in range(h):
        for x in range(w):
            ch = grid[y][x]
            if not ch.isdigit():
                continue
            nbs = neighbors8(x, y, w, h)
            if region is not None and any(p not in region for p in nbs):
                continue
            unk, flg = [], 0
            for (nx, ny) in nbs:
                v = grid[ny][nx]
                if v == "#":
                    unk.append((nx, ny))
                elif v == "F":
                    flg += 1
            if not unk:
                continue
            out.append((unk, int(ch) - flg))
    return out


def square_cons(grid, w, h, region=None):
    """收集 [Q] 的 2x2 约束：每块至少 1 雷。已满足（有已知雷）的块跳过。"""
    out = []
    for by in range(h - 1):
        for bx in range(w - 1):
            cells = [(bx, by), (bx + 1, by), (bx, by + 1), (bx + 1, by + 1)]
            if region is not None and any(p not in region for p in cells):
                continue
            unk, km = [], 0
            for (cx, cy) in cells:
                v = grid[cy][cx]
                if v == "#":
                    unk.append((cx, cy))
                elif v == "F":
                    km += 1
            if km >= 1 or not unk:
                continue
            out.append((unk, 1))     # 至少 1 雷 == 「need 在 1..len 之间」
    return out


def clusters(num_cons, cap_vars=22, cap_sols=300000):
    """数字线索按共享未知格聚簇，逐簇枚举。"""
    cells_of = [set(u) for u, _ in num_cons]
    used = [False] * len(num_cons)
    mines, safes = set(), set()
    for i in range(len(num_cons)):
        if used[i]:
            continue
        cells = set(cells_of[i])
        grp = [num_cons[i]]
        used[i] = True
        changed = True
        while changed:
            changed = False
            for j in range(len(num_cons)):
                if used[j]:
                    continue
                if cells & cells_of[j]:
                    cells |= cells_of[j]
                    grp.append(num_cons[j])
                    used[j] = True
                    changed = True
        if len(cells) > cap_vars:
            continue                 # 太大，交给局部窗口
        vl = sorted(cells)
        idx = {c: k for k, c in enumerate(vl)}
        cons = []
        bad = False
        for unk, need in grp:
            mask = 0
            for c in unk:
                mask |= 1 << idx[c]
            if need < 0 or need > popcount(mask):
                bad = True
                break
            cons.append((mask, need))
        if bad:
            continue
        m, s = enum(vl, cons, cap_sols)
        mines |= m
        safes |= s
    return mines, safes


def windows(grid, w, h, has_square, cap_unknown=16, cap_sols=200000):
    """以每个线索格 / 未满足的 2x2 块为中心开局部窗口，联合枚举。"""
    centers = []
    for y in range(h):
        for x in range(w):
            if grid[y][x].isdigit():
                centers.append((x, y))
    if has_square:
        for by in range(h - 1):
            for bx in range(w - 1):
                cells = [(bx, by), (bx + 1, by), (bx, by + 1), (bx + 1, by + 1)]
                km = sum(1 for (cx, cy) in cells if grid[cy][cx] == "F")
                if km == 0:
                    centers.append((bx, by))

    mines, safes = set(), set()
    for (cx, cy) in centers:
        for r in (3, 2, 1):
            x0, y0 = max(0, cx - r), max(0, cy - r)
            x1, y1 = min(w, cx + r + 1), min(h, cy + r + 1)
            region = set((x, y) for y in range(y0, y1) for x in range(x0, x1))
            unk = [c for c in region if grid[c[1]][c[0]] == "#"]
            if not unk or len(unk) > cap_unknown:
                continue
            vl = sorted(unk)
            idx = {c: k for k, c in enumerate(vl)}
            cons = []
            for u, need in numeric_cons(grid, w, h, region):
                mask = 0
                for c in u:
                    mask |= 1 << idx[c]
                if need < 0 or need > popcount(mask):
                    cons = None
                    break
                cons.append((mask, need))
            if cons is None:
                continue
            if has_square:
                for u, _ in square_cons(grid, w, h, region):
                    mask = 0
                    for c in u:
                        mask |= 1 << idx[c]
                    # 「至少 1」用 need=1 表示会错，因为 need 是精确计数。
                    # 这里拆成「popcount >= 1」，用 need 上界近似不了，
                    # 所以单独处理：见下方 at_least 支持。
                    cons.append((mask, ("atleast", 1)))
            m, s = enum_atleast(vl, cons, cap_sols)
            mines |= m
            safes |= s
            break
    return mines, safes


def enum_atleast(vars_list, cons, cap_sols=200000):
    """同 enum，但 cons 元素可以是 (mask, need) 或 (mask, ("atleast", k))。"""
    n = len(vars_list)
    if n == 0:
        return set(), set()
    var_cons = [[] for _ in range(n)]
    for ci, (mask, need) in enumerate(cons):
        for i in range(n):
            if mask & (1 << i):
                var_cons[i].append(ci)
    if not any(var_cons):
        return set(), set()

    order = sorted(range(n), key=lambda i: -len(var_cons[i]))
    full = (1 << n) - 1
    always = [full]
    never = [full]
    found = [0]
    cnt = [0] * len(cons)
    asg = [0] * len(cons)

    def ok_partial(ci):
        mask, need = cons[ci]
        left = popcount(mask) - asg[ci]
        c = cnt[ci]
        if isinstance(need, tuple):
            k = need[1]
            return c + left >= k
        return c <= need and c + left >= need

    def dfs(k, bits):
        if found[0] > cap_sols:
            return
        if k == n:
            always[0] &= bits
            never[0] &= bits ^ full
            found[0] += 1
            return
        vi = order[k]
        bit = 1 << vi
        for val in (0, 1):
            good = True
            touched = []
            for ci in var_cons[vi]:
                cnt[ci] += val
                asg[ci] += 1
                touched.append(ci)
                if not ok_partial(ci):
                    good = False
                    break
            if good:
                dfs(k + 1, bits | (bit if val else 0))
            for ci in touched:
                cnt[ci] -= val
                asg[ci] -= 1
            if found[0] > cap_sols:
                return

    dfs(0, 0)
    if found[0] == 0 or found[0] > cap_sols:
        return set(), set()
    m = {vars_list[i] for i in range(n) if always[0] & (1 << i)}
    s = {vars_list[i] for i in range(n) if never[0] & (1 << i)}
    return m, s


def global_enum(grid, w, h, total, has_square, cap_unknown=18, cap_sols=300000):
    """全盘联合枚举：未知格不多时，把所有约束一起解。

    局部窗口的盲区：几个未知格可能分散在互不重叠的窗口里，
    单独看每个窗口都推不出东西，但合起来（尤其配合全局雷数）能唯一确定。
    收尾时未知格很少，2^n 完全可行，所以直接全盘枚举。
    """
    unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    n = len(unk)
    if n == 0 or n > cap_unknown:
        return set(), set()
    idx = {c: i for i, c in enumerate(unk)}

    # 数字线索：每个线索的 8 邻域里雷数必须恰好等于数字
    numeric = []
    for y in range(h):
        for x in range(w):
            ch = grid[y][x]
            if not ch.isdigit():
                continue
            mask, need = 0, int(ch)
            for (nx, ny) in neighbors8(x, y, w, h):
                v = grid[ny][nx]
                if v == "F":
                    need -= 1
                elif v == "#":
                    mask |= 1 << idx[(nx, ny)]
            numeric.append((mask, need))

    # 2x2 约束：每块至少 1 雷
    squares = []
    if has_square:
        for by in range(h - 1):
            for bx in range(w - 1):
                mask, known = 0, 0
                for (cx, cy) in ((bx, by), (bx + 1, by), (bx, by + 1), (bx + 1, by + 1)):
                    v = grid[cy][cx]
                    if v == "F":
                        known += 1
                    elif v == "#":
                        mask |= 1 << idx[(cx, cy)]
                if known == 0:
                    squares.append(mask)

    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    need_total = total - flags

    always = (1 << n) - 1
    never = (1 << n) - 1
    found = 0
    for bits in range(1 << n):
        if popcount(bits) != need_total:
            continue
        ok = True
        for mask, need in numeric:
            if popcount(bits & mask) != need:
                ok = False
                break
        if ok:
            for mask in squares:
                if (bits & mask) == 0:
                    ok = False
                    break
        if not ok:
            continue
        found += 1
        always &= bits
        never &= bits ^ ((1 << n) - 1)
        if not always and not never:
            break
        if found > cap_sols:
            return set(), set()
    if found == 0:
        return set(), set()
    m = {unk[i] for i in range(n) if always & (1 << i)}
    s = {unk[i] for i in range(n) if never & (1 << i)}
    return m, s


def round_deduce(grid, w, h, total, has_square):
    """一轮推理。"""
    mines, safes = set(), set()

    # 1) 数字线索聚簇
    nc = numeric_cons(grid, w, h)
    if nc:
        m, s = clusters(nc)
        mines |= m
        safes |= s

    # 2) 2x2 单格：块内只剩 1 个未知格 => 必是雷
    if has_square:
        for by in range(h - 1):
            for bx in range(w - 1):
                cells = [(bx, by), (bx + 1, by), (bx, by + 1), (bx + 1, by + 1)]
                unk, km = [], 0
                for (cx, cy) in cells:
                    v = grid[cy][cx]
                    if v == "#":
                        unk.append((cx, cy))
                    elif v == "F":
                        km += 1
                if km == 0 and len(unk) == 1:
                    mines.add(unk[0])

    # 3) 局部窗口联合枚举
    m, s = windows(grid, w, h, has_square)
    mines |= m
    safes |= s

    # 4) 全盘联合枚举（未知格少时最有效，能覆盖局部窗口的盲区）
    m, s = global_enum(grid, w, h, total, has_square)
    mines |= m
    safes |= s

    # 5) 全局雷数
    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    remain = total - flags
    unk_all = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    if unk_all:
        if remain == 0:
            safes |= set(unk_all)
        elif remain == len(unk_all):
            mines |= set(unk_all)

    conflict = mines & safes
    mines -= conflict
    safes -= conflict
    return mines, safes


def solve(grid, w, h, total, has_square=True, max_rounds=80):
    """迭代到不动点，返回 (必然雷, 必然安全)，元素为 (x, y)。

    内部把已推出的格子写回工作盘面，这样后续轮次能用上。
    注意：推出的安全格标记为 '_'（无数字），这是保守近似——
    真实游戏翻开后会给出线索数字，下一轮会拿到更多信息。
    """
    if has_square and max_rounds > 0:
        from qcv_proof import prove_bounded
        return prove_bounded(grid, w, h, total, "Q")[:2]
    work = [list(row) for row in grid]
    all_m, all_s = set(), set()
    for _ in range(max_rounds):
        m, s = round_deduce(work, w, h, total, has_square)
        m = {c for c in m if work[c[1]][c[0]] == "#"} - all_s
        s = {c for c in s if work[c[1]][c[0]] == "#"} - all_m
        conflict = m & s
        m -= conflict
        s -= conflict
        if not m and not s:
            # The local pass may be unable to connect distant 2x2 blocks.
            # Ask the complete visible model before declaring a stall. This
            # runs on the original caller grid, so internal ``_`` markers are
            # never mistaken for numeric clues.
            if has_square:
                m, s = _z3_complete(grid, w, h, total)
                m = {c for c in m if work[c[1]][c[0]] == "#"} - all_s
                s = {c for c in s if work[c[1]][c[0]] == "#"} - all_m
                conflict = m & s
                m -= conflict
                s -= conflict
                if m or s:
                    for (x, y) in m:
                        work[y][x] = "F"
                        all_m.add((x, y))
                    for (x, y) in s:
                        work[y][x] = "_"
                        all_s.add((x, y))
                    continue
            break
        for (x, y) in m:
            work[y][x] = "F"
            all_m.add((x, y))
        for (x, y) in s:
            work[y][x] = "_"
            all_s.add((x, y))
    return all_m, all_s
