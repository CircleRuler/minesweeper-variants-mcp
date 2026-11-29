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


def solve(grid, w, h, total, max_rounds=100):
    """迭代：簇分解求解 + 全局雷数，直到不动点。"""
    work = [list(row) for row in grid]
    all_m, all_s = set(), set()
    for _ in range(max_rounds):
        m, s = solve_full(work, w, h, total)
        m2, s2 = global_minecount(work, w, h, total)
        known_now = {(x, y) for y in range(h) for x in range(w) if work[y][x] == "F"}
        m3, s3 = free_cell_minecount(work, w, h, total, known_now)
        m4, s4 = connectivity_lower_bound(work, w, h, total, known_now)
        m5, s5 = block_merge_reasoning(work, w, h, total, known_now)
        m6, s6 = full_enum_solve(work, w, h, total)
        m |= m2 | m3 | m4 | m5 | m6
        s |= s2 | s3 | s4 | s5 | s6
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


def full_enum_solve(grid, w, h, total, cap_unknown=20, cap_combos=2000000):
    """未知格很少时，直接全盘枚举所有「放雷组合」。

    这在残局特别有效：剩余雷数 R 通常很小，未翻开格也不多，
    C(n, R) 完全可枚举。每条合法解都必须同时满足：
      - 所有数字线索
      - 全局雷数
      - 八连通
    取所有合法解的交集即可得到必然结论。

    为什么需要这一层：
      solve_full 按线索聚簇，自由格（无线索覆盖）只作为"可任意填充"处理。
      当线索极少（例如 11 格只有 1 条线索覆盖 2 格）时，
      聚簇那一步几乎无信息，全盘枚举反而最强。
    """
    all_unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    n = len(all_unk)
    if n == 0 or n > cap_unknown:
        return set(), set()

    known = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "F"}
    R = total - len(known)
    if R < 0 or R > n:
        return set(), set()

    clues = collect_clues(grid, w, h)

    def ok_mines(ms):
        # 线索：每个线索 8 邻域内雷数必须恰好等于 need
        for pos, u, need in clues:
            cnt = 0
            for c in u:
                if c in ms:
                    cnt += 1
            if cnt != need:
                return False
        # 连通：所有雷八连通
        return len(mine_blocks(ms)) == 1

    from itertools import combinations
    valid = []
    combos = 0
    for combo in combinations(all_unk, R):
        combos += 1
        if combos > cap_combos:
            return set(), set()
        added = set(combo)
        if not ok_mines(known | added):
            continue
        valid.append(added)
    if not valid:
        return set(), set()

    always = set(valid[0])
    for v in valid[1:]:
        always &= v
    appeared = set()
    for v in valid:
        appeared |= v
    mines = always
    safes = set(all_unk) - appeared
    return mines, safes


def block_merge_reasoning(grid, w, h, total, known_mines):
    """雷块合并推理：唯一未确定的雷必须能把所有雷块合成一片。

    设已确定的雷分成 k 个八连通块。剩余 R 颗雷落下去后，
    必须让所有块合并成一整块【且满足全部数字线索】。

    对剩余雷数 R 枚举「补充雷集」的每一种可能（R 通常很小），
    只保留同时满足「连通性」和「数字线索」的组合，取交集。

    必须校验线索：早期版本只查连通性，会把违反线索的补雷位置当成合法解，
    从而推出错误结论（实测在 [C]6x6 上误判过）。
    """
    all_unk = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
    if not all_unk or not known_mines:
        return set(), set()

    R = total - len(known_mines)
    if R < 0 or R > len(all_unk):
        return set(), set()

    blocks = mine_blocks(known_mines)
    if len(blocks) <= 1:
        return set(), set()

    # 候选：与已知雷相邻的未翻开格（否则连不进去）
    cand = []
    for c in all_unk:
        for (nx, ny) in neighbors8(c[0], c[1], w, h):
            if (nx, ny) in known_mines:
                cand.append(c)
                break
    cand = sorted(set(cand))
    if not cand or len(cand) > 20:
        return set(), set()

    # 关键：只有在「候选集覆盖了所有可能的落雷位置」时才能用它枚举。
    # 若存在不在候选集里的未翻开格，剩余雷可能落在那里，
    # 此时按候选集枚举会强行把雷塞进候选格，推出错误结论。
    # （实测在 [C]!7x7 上因此误判过。）
    outside = all_unk - set(cand)
    if outside:
        return set(), set()

    if len(cand) < R:
        return set(), set()

    # 预取线索，用于校验补雷后的盘面是否合法
    clues = collect_clues(grid, w, h)

    def clues_ok(added):
        """检查「已知雷 + added」是否满足所有线索。

        注意：只检查那些【完全由已知/added 决定】的线索 —— 若线索的
        未知邻域里还有 cand 之外的格，那它还没定，不能据此排除组合。
        简化做法：只检查 added 涉及的线索，且要求这些线索的未知邻
        全部落在 known ∪ added ∪ (cand 之外的已确定非雷) 里。
        """
        ms = set(known_mines) | added
        for (pos, u, need) in clues:
            # 该线索的未知邻里，有多少已在 added 中
            cnt_known = 0
            undecided = 0
            for c in u:
                if c in ms:
                    cnt_known += 1
                elif c not in added and c in all_unk and c not in cand:
                    undecided += 1
            if undecided == 0 and cnt_known != need:
                return False
        return True

    from itertools import combinations
    valid = []
    for combo in combinations(cand, R):
        if len(valid) > 200000:
            return set(), set()
        added = set(combo)
        ms = set(known_mines) | added
        if len(mine_blocks(ms)) != 1:
            continue
        if not clues_ok(added):
            continue
        valid.append(added)
        if len(valid) > 200000:
            return set(), set()

    if not valid:
        return set(), set()

    always = set(valid[0])
    for v in valid[1:]:
        always &= v
    appeared = set()
    for v in valid:
        appeared |= v
    # 只对候选格下结论：cand 之外那些格这轮没参与判定，
    # 不能因为「没出现在任何组合里」就判安全。
    safes = set(cand) - appeared
    return always, safes


def connectivity_lower_bound(grid, w, h, total, known_mines):
    """连通性推理：用「路径长度下界」判定某格不能是雷。

    原理：所有雷必须八连通。若 c 是雷，它必须通过一条【全是雷】的路径
    连到已有雷区。这条路径上每一格都得是雷。

    所以从 c 出发，在【全部未翻开格】图（不是只自由格！）上做 BFS，
    找到最近已知雷的最短路径长度 L。若 L + 1 > 剩余雷数，c 必安全。

    为什么必须走全部未翻开格：
      路径上的格可能是「受线索约束的格」。只在自由格上 BFS 会漏掉这些
      合法路径，从而错误地认为「连不到」—— 这正是之前踩雷的原因。

    为什么这个结论是安全的：
      我们只算【下界】（路径最短长度），实际需要的雷数 >= 下界。
      下界都已经超过剩余雷数，就必然无解，所以 c 不可能是雷。
      这是纯必要条件推理，不会误判。
    """
    all_unk = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"}
    if not all_unk or not known_mines:
        return set(), set()

    R = total - len(known_mines)
    if R < 0:
        return set(), set()

    from collections import deque
    safes = set()
    for c in all_unk:
        # 多源 BFS：从 c 出发，只走未翻开格
        q = deque([(c, 0)])
        seen = {c}
        best = None
        while q:
            (x, y), d = q.popleft()
            if best is not None and d >= best:
                break
            hit = False
            for (nx, ny) in neighbors8(x, y, w, h):
                if (nx, ny) in known_mines:
                    best = d
                    hit = True
                    break
                if (nx, ny) in all_unk and (nx, ny) not in seen:
                    seen.add((nx, ny))
                    q.append(((nx, ny), d + 1))
            if hit:
                break
        if best is None:
            # 完全连不到已知雷区 => c 若是雷就自成一区，违反连通性
            safes.add(c)
            continue
        # 若 c 是雷，路径上（含 c 自己）共 best+1 颗雷
        if best + 1 > R:
            safes.add(c)
    return set(), safes
