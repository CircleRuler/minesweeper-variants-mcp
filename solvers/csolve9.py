"""[C] 求解器 v9：按线索簇分解 + 全局耦合。

关键：55 格直接枚举不可能（C(55,26) ≈ 10^15）。
但线索天然把棋盘切成几个独立簇，每簇 5-21 格。

算法：
  1) 按线索聚簇，每簇枚举出【全部合法解】（含簇内线索约束）
  2) 把每簇的解集当作一个「选项组」
  3) 在选项组之间用全局雷数 + 连通性做组合筛选
     —— 组合数 = 各簇解数之积，通常几千，很快
  4) 取所有通过筛选的组合的交集 => 必然结论

这样既精确又快。
"""

DIRS8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def neighbors8(x, y, w, h):
    out = []
    for dx, dy in DIRS8:
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h:
            out.append((nx, ny))
    return out


def popcount(v):
    return bin(v).count("1")


def mine_blocks(mines):
    seen = set()
    blocks = []
    for m in mines:
        if m in seen:
            continue
        st = [m]
        seen.add(m)
        blk = {m}
        while st:
            x, y = st.pop()
            for dx, dy in DIRS8:
                p = (x + dx, y + dy)
                if p in mines and p not in seen:
                    seen.add(p)
                    blk.add(p)
                    st.append(p)
        blocks.append(blk)
    return blocks


def collect_clues(grid, w, h):
    out = []
    for y in range(h):
        for x in range(w):
            ch = grid[y][x]
            if not ch.isdigit():
                continue
            unk, km = [], 0
            for (nx, ny) in neighbors8(x, y, w, h):
                v = grid[ny][nx]
                if v == "F":
                    km += 1
                elif v == "#":
                    unk.append((nx, ny))
            if unk:
                out.append(((x, y), unk, int(ch) - km))
    return out


def enum_all(vl, cons, cap=2000000):
    """枚举满足 cons 的全部赋值，返回位图列表。"""
    n = len(vl)
    if n == 0:
        return [0]
    var_cons = [[] for _ in range(n)]
    for ci, (mask, need) in enumerate(cons):
        for k in range(n):
            if mask & (1 << k):
                var_cons[k].append(ci)
    order = sorted(range(n), key=lambda k: -len(var_cons[k]))
    cnt = [0] * len(cons)
    asg = [0] * len(cons)
    out = []

    def okp(ci):
        mask, need = cons[ci]
        left = popcount(mask) - asg[ci]
        c = cnt[ci]
        return c <= need and c + left >= need

    def dfs(k, bits):
        if len(out) > cap:
            return
        if k == n:
            out.append(bits)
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
                if not okp(ci):
                    good = False
                    break
            if good:
                dfs(k + 1, bits | (bit if val else 0))
            for ci in touched:
                cnt[ci] -= val
                asg[ci] -= 1
            if len(out) > cap:
                return

    dfs(0, 0)
    return out


def solve_full(grid, w, h, total, sol_cap=2000000, combo_cap=3000000):
    """按簇分解 + 全局耦合。"""
    known = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "F"}
    all_unk = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
    need_total = total - len(known)
    if not all_unk:
        return set(), set()
    if need_total < 0 or need_total > len(all_unk):
        return set(), set()

    clues = collect_clues(grid, w, h)

    # 1) 按共享未知格聚簇
    cells_of = [set(u) for _, u, _ in clues]
    used = [False] * len(clues)
    groups = []      # [(clue_idx_list, cell_set)]
    for i in range(len(clues)):
        if used[i]:
            continue
        cells = set(cells_of[i])
        grp = [i]
        used[i] = True
        changed = True
        while changed:
            changed = False
            for j in range(len(clues)):
                if used[j]:
                    continue
                if cells & cells_of[j]:
                    cells |= cells_of[j]
                    grp.append(j)
                    used[j] = True
                    changed = True
        groups.append((grp, cells))

    covered = set()
    for _, cs in groups:
        covered |= cs
    free = all_unk - covered

    # 2) 每簇枚举全部合法解
    options = []     # [(cells_list, [bitmask, ...])]
    for (grp, cells) in groups:
        vl = sorted(cells)
        idx = {c: k for k, c in enumerate(vl)}
        cons, bad = [], False
        for gi in grp:
            (_, unk, need) = clues[gi]
            mask = 0
            for c in unk:
                if c in idx:
                    mask |= 1 << idx[c]
            if need < 0 or need > popcount(mask):
                bad = True
                break
            cons.append((mask, need))
        if bad:
            return set(), set()
        sols = enum_all(vl, cons, sol_cap)
        if not sols or len(sols) > sol_cap:
            return set(), set()
        options.append((vl, sols))

    # 3) 组合筛选：全局雷数 + 连通性
    nf = len(free)
    free_list = sorted(free)

    always = {}
    never = {}
    for (vl, _) in options:
        for c in vl:
            always[c] = True
            never[c] = True
    for c in free_list:
        always[c] = True
        never[c] = True

    valid_count = 0

    # DFS 遍历各簇的组合
    def rec(i, chosen, used_mines):
        nonlocal valid_count
        if valid_count > combo_cap:
            return
        if i == len(options):
            rest = need_total - used_mines
            if rest < 0 or rest > nf:
                return
            # 自由格：只需能补足雷数 + 能连通
            # 构造最小雷集（已知 + 各簇选的），检查连通性是否【可能】满足
            ms = set(known)
            for (vl2, _), bits in zip(options, chosen):
                for k2 in range(len(vl2)):
                    if bits & (1 << k2):
                        ms.add(vl2[k2])
            if rest > 0:
                # 自由格可以任意选，只要存在一种选法让所有雷连通即可。
                # 保守做法：把自由格全加进来试连通；若连不通则这组合无效。
                cand = ms | set(free_list)
                # 只要 ms 的每个块都能通过 free 连起来即可
                blocks = mine_blocks(ms)
                if len(blocks) > 1:
                    pts = ms | set(free_list)
                    start = next(iter(blocks[0]))
                    seen = {start}
                    stk = [start]
                    while stk:
                        x, y = stk.pop()
                        for dx, dy in DIRS8:
                            p = (x + dx, y + dy)
                            if p in pts and p not in seen:
                                seen.add(p)
                                stk.append(p)
                    for blk in blocks[1:]:
                        if not any(m in seen for m in blk):
                            return
            else:
                if len(mine_blocks(ms)) > 1:
                    return
            valid_count += 1
            # 记录交集
            for (vl2, _), bits in zip(options, chosen):
                for k2 in range(len(vl2)):
                    if bits & (1 << k2):
                        never[vl2[k2]] = False
                    else:
                        always[vl2[k2]] = False
            for c in free_list:
                never[c] = False
                always[c] = False
            return

        vl, sols = options[i]
        for bits in sols:
            k = popcount(bits)
            if used_mines + k > need_total:
                continue
            chosen.append(bits)
            rec(i + 1, chosen, used_mines + k)
            chosen.pop()
            if valid_count > combo_cap:
                return

    rec(0, [], 0)

    if valid_count == 0 or valid_count > combo_cap:
        return set(), set()
    mines = {c for c, v in always.items() if v}
    safes = {c for c, v in never.items() if v}
    return mines, safes


def global_minecount(grid, w, h, total):
    """全局雷数：剩余雷数 == 未翻开格数 => 全是雷；== 0 => 全安全。"""
    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    remain = total - flags
    unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    m, s = set(), set()
    if unk:
        if remain == 0:
            s |= set(unk)
        elif remain == len(unk):
            m |= set(unk)
    return m, s


def exact_small(grid, w, h, total, max_unknown=28, max_solutions=2000000):
    """Exhaustively solve small C endgames with the exact connectivity rule.

    The clustered solver deliberately treats free cells conservatively when
    combining clue clusters.  Once only a small number of cells remain, an
    exact whole-board search is cheap and can recover forced cells that the
    conservative combination misses.
    """
    known = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "F"}
    unknown = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    if len(unknown) > max_unknown:
        return set(), set()
    remain = total - len(known)
    if remain < 0 or remain > len(unknown):
        return set(), set()
    if not unknown:
        return set(), set()

    constraints = []
    degree = [0] * len(unknown)
    index = {cell: i for i, cell in enumerate(unknown)}
    for y in range(h):
        for x in range(w):
            value = grid[y][x]
            if not value.isdigit():
                continue
            cells = []
            fixed = 0
            for nx, ny in neighbors8(x, y, w, h):
                state = grid[ny][nx]
                if state == "F":
                    fixed += 1
                elif state == "#":
                    cells.append(index[(nx, ny)])
            need = int(value) - fixed
            if need < 0 or need > len(cells):
                return set(), set()
            constraints.append((cells, need))
            for i in cells:
                degree[i] += 1

    order = sorted(range(len(unknown)), key=lambda i: (-degree[i], unknown[i][1], unknown[i][0]))
    assigned = [-1] * len(unknown)
    counts = [0] * len(constraints)
    seen = [0] * len(constraints)
    valid = []

    var_constraints = [[] for _ in unknown]
    for ci, (cells, _need) in enumerate(constraints):
        for i in cells:
            var_constraints[i].append(ci)

    def connected(mines):
        if not mines:
            return True
        start = next(iter(mines))
        reached = {start}
        todo = [start]
        while todo:
            x, y = todo.pop()
            for nx, ny in neighbors8(x, y, w, h):
                p = (nx, ny)
                if p in mines and p not in reached:
                    reached.add(p)
                    todo.append(p)
        return len(reached) == len(mines)

    def feasible(ci):
        cells, need = constraints[ci]
        left = len(cells) - seen[ci]
        return counts[ci] <= need <= counts[ci] + left

    def dfs(pos, mine_count):
        if len(valid) > max_solutions:
            return
        if mine_count > remain or mine_count + (len(order) - pos) < remain:
            return
        if pos == len(order):
            if mine_count != remain or any(counts[i] != need for i, (_cells, need) in enumerate(constraints)):
                return
            mines = set(known)
            mines.update(unknown[i] for i, value in enumerate(assigned) if value == 1)
            if connected(mines):
                valid.append(tuple(assigned))
            return
        vi = order[pos]
        for value in (0, 1):
            assigned[vi] = value
            touched = var_constraints[vi]
            for ci in touched:
                seen[ci] += 1
                counts[ci] += value
            if all(feasible(ci) for ci in touched):
                dfs(pos + 1, mine_count + value)
            for ci in touched:
                seen[ci] -= 1
                counts[ci] -= value
            assigned[vi] = -1
            if len(valid) > max_solutions:
                return

    dfs(0, 0)
    if not valid or len(valid) > max_solutions:
        return set(), set()
    mines = {unknown[i] for i in range(len(unknown)) if all(sol[i] == 1 for sol in valid)}
    safes = {unknown[i] for i in range(len(unknown)) if all(sol[i] == 0 for sol in valid)}
    return mines, safes


def solve(grid, w, h, total, max_rounds=100):
    from qcv_proof import prove_bounded
    if max_rounds <= 0:
        return set(), set()
    result = prove_bounded(grid, w, h, total, "C", budget=4.0)
    if result[2] == "timeout":
        # Sparse boards sometimes need a rank proof instead of many
        # lazy cuts; neither backend is uniformly faster. Both are exact.
        result = prove_bounded(grid, w, h, total, "C", budget=8.0, ranked=True)
    return result[:2]


def _legacy_solve(grid, w, h, total, max_rounds=100):
    """迭代：簇分解求解 + 全局雷数，直到不动点。"""
    work = [list(row) for row in grid]
    all_m, all_s = set(), set()
    for _ in range(max_rounds):
        m, s = solve_full(work, w, h, total)
        # The clustered solver is the fast path.  Only launch exact whole-board
        # enumeration after it reaches a fixed point, and only when the endgame
        # is small enough to make that proof practical.
        if not m and not s:
            m, s = exact_small(work, w, h, total)
        m2, s2 = global_minecount(work, w, h, total)
        known_now = {(x, y) for y in range(h) for x in range(w) if work[y][x] == "F"}
        m3, s3 = free_cell_minecount(work, w, h, total, known_now)
        m |= m2 | m3
        s |= s2 | s3
        m = {c for c in m if work[c[1]][c[0]] == "#"} - all_s
        s = {c for c in s if work[c[1]][c[0]] == "#"} - all_m
        conflict = m & s
        m -= conflict
        s -= conflict
        if not m and not s:
            break
        for (x, y) in m:
            work[y][x] = "F"
            all_m.add((x, y))
        for (x, y) in s:
            work[y][x] = "_"
            all_s.add((x, y))
    return all_m, all_s


def free_cell_minecount(grid, w, h, total, known_mines):
    """自由格（不被任何线索覆盖）的雷数推理。

    设：
      R = 剩余雷数 = total - |known|
      F = 自由格集合
      C = 受线索约束的未翻开格集合
    线索给出 C 内雷数的上下界 [lo, hi]。
    则 F 内雷数 = R - (C 内雷数)，范围 [R-hi, R-lo]。
      - 若下界 == 0 且上界 == 0 => F 全安全
      - 若下界 == |F| 且上界 == |F| => F 全雷
    """
    all_unk = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
    clues = collect_clues(grid, w, h)
    covered = set()
    for (_, u, _) in clues:
        covered |= set(u)
    free = all_unk - covered
    if not free:
        return set(), set()

    R = total - len(known_mines)
    if R < 0:
        return set(), set()

    # 用簇分解求 C 内雷数的可能取值集合
    cells_of = [set(u) for _, u, _ in clues]
    used = [False] * len(clues)
    groups = []
    for i in range(len(clues)):
        if used[i]:
            continue
        cells = set(cells_of[i])
        grp = [i]
        used[i] = True
        changed = True
        while changed:
            changed = False
            for j in range(len(clues)):
                if used[j]:
                    continue
                if cells & cells_of[j]:
                    cells |= cells_of[j]
                    grp.append(j)
                    used[j] = True
                    changed = True
        groups.append((grp, cells))

    # 各簇可能的雷数集合
    per = []
    for (grp, cells) in groups:
        vl = sorted(cells)
        idx = {c: k for k, c in enumerate(vl)}
        cons, bad = [], False
        for gi in grp:
            (_, unk, need) = clues[gi]
            mask = 0
            for c in unk:
                if c in idx:
                    mask |= 1 << idx[c]
            if need < 0 or need > popcount(mask):
                bad = True
                break
            cons.append((mask, need))
        if bad:
            return set(), set()
        sols = enum_all(vl, cons, 500000)
        if not sols or len(sols) > 500000:
            return set(), set()
        per.append({popcount(b) for b in sols})

    # 卷积求总和集合
    sums = {0}
    for st in per:
        sums = {a + b for a in sums for b in st}
        if len(sums) > 500:
            return set(), set()

    # C 内雷数 k 的可能值 => F 内 = R - k
    f_counts = {R - k for k in sums if 0 <= R - k <= len(free)}
    if not f_counts:
        return set(), set()

    m, s2 = set(), set()
    if f_counts == {0}:
        s2 |= free
    elif f_counts == {len(free)}:
        m |= free
    return m, s2


def free_cell_connectivity(grid, w, h, total, known_mines):
    """自由格的连通性推理（无线索覆盖时唯一可用）。

    对每个自由格 c，假设它是雷：
      - 从 c 出发，只走「已知雷 或 自由格」，能否到达已知雷区？
        走不通 => c 必安全。
      - 需要多少个中间雷？若 > 剩余雷数 => c 必安全。
    """
    all_unk = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
    clues = collect_clues(grid, w, h)
    covered = set()
    for (_, u, _) in clues:
        covered |= set(u)
    free = all_unk - covered
    if not free or not known_mines:
        return set(), set()

    R = total - len(known_mines)
    if R < 0:
        return set(), set()

    from collections import deque
    mines, safes = set(), set()
    for c in free:
        # BFS：从 c 出发，只能走 free 格，找最近的已知雷
        q = deque([(c, 0)])
        seen = {c}
        dist = None
        while q:
            (x, y), d = q.popleft()
            for (nx, ny) in neighbors8(x, y, w, h):
                if (nx, ny) in known_mines:
                    dist = d
                    q.clear()
                    break
                if (nx, ny) in free and (nx, ny) not in seen:
                    seen.add((nx, ny))
                    q.append(((nx, ny), d + 1))
            else:
                continue
            break
        if dist is None:
            safes.add(c)          # 完全连不到 => 不能是雷
            continue
        # 若 c 是雷，需要 dist 个中间雷（c 本身算 1 个）
        if dist + 1 > R:
            safes.add(c)
    return mines, safes
