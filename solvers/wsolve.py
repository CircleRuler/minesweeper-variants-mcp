"""数墙 [W] 求解器；T/S/R 是线索字符，不是一代蛇形规则 [S]。

规则（[W]）：线索 = 周围 8 格里「每组连续雷的长度」列表。
环序照游戏 TapaTemplate：从左上顺时针，CellX 加在【行】、CellY 加在【列】。

核心教训：必须把【多条线索联合】求解。
只逐条看会漏结论 —— 例如 [W]6x6-14-7034 开局：
  (列0,行0)="1" 单独看：{(0,1),(1,0),(1,1)} 恰好 1 雷，推不出任何格
  (列0,行2)="1 2" 单独看：五格线，四种排布，也推不出任何格
  但两条一起看：(1,0) 和 (1,1) 同时为雷会让第一条线索不成立，
  于是 {(0,1),(1,0),(1,1)} 中那一颗雷必落在 (1,0) 或 (1,1)，
  即 (列1,行0) 必安全。
"""

CX = [-1, -1, -1, 0, 1, 1, 1, 0]   # 加在【行】
CY = [-1, 0, 1, 1, 1, 0, -1, -1]   # 加在【列】


def parse_clue(s):
    """'1 1|2' -> [1,1,2]"""
    return sorted(int(v) for v in s.replace("|", " ").split() if v.strip().isdigit())


def runs_of(ring):
    """8 格环形 -> 各组连续雷的长度（升序）。无雷返回 []。"""
    if all(ring):
        return [8]
    st = next(i for i in range(8) if not ring[i])
    out, cur = [], 0
    for k in range(st, st + 8):
        if ring[k % 8]:
            cur += 1
        else:
            if cur:
                out.append(cur)
                cur = 0
    if cur:
        out.append(cur)
    out.sort()
    return out


def ring_cells(row, col, w, h):
    """8 个环位，盘外为 None。"""
    out = []
    for i in range(8):
        r, c = row + CX[i], col + CY[i]
        out.append((r, c) if (0 <= r < h and 0 <= c < w) else None)
    return out


def clue_ok(kind, runs, want):
    """kind: 'T'=长度列表 / 'S'=段数 / 'R'=最长段"""
    if kind == "S":
        return len(runs) == (want[0] if want else 0)
    if kind == "R":
        return (max(runs) if runs else 0) == (want[0] if want else 0)
    return sorted(runs) == sorted(v for v in want if v > 0)


def build(grid, w, h, clues):
    """构造约束。

    返回 (unknown_cells, constraints)；
    constraints = [(未知格下标列表, 合法位图列表), ...]，
    矛盾时返回 (unknown, None)。
    """
    # Public solver coordinates are (x, y), matching the bridge and all
    # other variant solvers.  The ring implementation itself uses (row, col)
    # internally, so convert ring positions at the boundary below.
    unknown = [(c, r) for r in range(h) for c in range(w) if grid[r][c] == "#"]
    pos = {cell: i for i, cell in enumerate(unknown)}
    cons = []

    for key, txt in clues.items():
        parts = key.split(",")
        if len(parts) != 2:
            continue
        col, row = int(parts[0]), int(parts[1])   # 键是 "列,行"
        if not (0 <= row < h and 0 <= col < w):
            continue
        kind = grid[row][col]
        if kind in "#QF" or kind == "_":
            continue                      # 未翻开 / 问号 / 旗：不是线索
        want = parse_clue(txt)
        ring = ring_cells(row, col, w, h)
        slots, fixed = [], {}
        for i, cell in enumerate(ring):
            if cell is None:
                fixed[i] = False       # 盘外不算雷
                continue
            r, c = cell
            if grid[r][c] == "#":
                slots.append(i)
            else:
                fixed[i] = (grid[r][c] == "F")
        if not slots:
            continue

        idxs = [pos[(ring[i][1], ring[i][0])] for i in slots]
        valid = []
        for bits in range(1 << len(slots)):
            ring8 = [False] * 8
            for i, v in fixed.items():
                ring8[i] = v
            for k, i in enumerate(slots):
                ring8[i] = bool(bits & (1 << k))
            if clue_ok(kind, runs_of(ring8), want):
                valid.append(bits)
        if not valid:
            return unknown, None          # 线索互相矛盾
        cons.append((idxs, valid))

    # Visible ordinary numbers, if present, are exact eight-neighbour counts.
    for row in range(h):
        for col in range(w):
            ch = grid[row][col]
            if not (isinstance(ch, str) and ch.isdigit()):
                continue
            slots, fixed_mines = [], 0
            for rr in range(max(0, row - 1), min(h, row + 2)):
                for cc in range(max(0, col - 1), min(w, col + 2)):
                    if (rr, cc) == (row, col):
                        continue
                    if grid[rr][cc] == "#":
                        slots.append((cc, rr))
                    elif grid[rr][cc] == "F":
                        fixed_mines += 1
            need = int(ch) - fixed_mines
            if need < 0 or need > len(slots):
                return unknown, None
            idxs = [pos[cell] for cell in slots]
            valid = [bits for bits in range(1 << len(slots))
                     if bits.bit_count() == need]
            if not valid:
                return unknown, None
            if idxs:
                cons.append((idxs, valid))

    return unknown, cons


def solve_comp(local_cons, n, cap=400000):
    """枚举一个连通分量内的全部合法解（带前向检查）。返回位图列表。"""
    cand = [list(v) for _, v in local_cons]
    pos2bit = [{v: j for j, v in enumerate(p)} for p, _ in local_cons]
    var_cons = [[] for _ in range(n)]
    for ci, (p, _) in enumerate(local_cons):
        for v in p:
            var_cons[v].append(ci)

    # 参与约束多的变量先定，剪枝更强
    order = sorted(range(n), key=lambda v: -len(var_cons[v]))
    out, assign = [], [0] * n

    def rec(k):
        if len(out) >= cap:
            return
        if k == n:
            m = 0
            for v in range(n):
                if assign[v]:
                    m |= 1 << v
            out.append(m)
            return
        v = order[k]
        for val in (0, 1):
            assign[v] = val
            saved, ok = [], True
            for ci in var_cons[v]:
                j = pos2bit[ci][v]
                old = cand[ci]
                new = [m for m in old if ((m >> j) & 1) == val]
                if not new:
                    ok = False
                else:
                    cand[ci] = new
                saved.append((ci, old))
            if ok:
                rec(k + 1)
            for ci, old in saved:
                cand[ci] = old
            assign[v] = 0
            if len(out) >= cap:
                return

    rec(0)
    return out


def solve(grid, w, h, total, clues, cap=400000):
    """联合求解，返回 (必然雷集合, 必然安全集合)。"""
    unknown, cons = build(grid, w, h, clues)
    if cons is None or not unknown:
        return set(), set()

    # 先只用「全局雷数」这一条最朴素的约束。
    # 残局时剩下的空格可能完全不在任何线索的 8 邻域里，
    # 这时唯一能用的就是「剩余雷数 == 未翻开格数 ⇒ 全是雷」。
    flags0 = sum(1 for r in range(h) for c in range(w) if grid[r][c] == "F")
    need0 = total - flags0
    if need0 == 0:
        return set(), set(unknown)
    if need0 == len(unknown):
        return set(unknown), set()

    n = len(unknown)

    # ---- 按共享变量划分连通分量 ----
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for idxs, _ in cons:
        for k in range(1, len(idxs)):
            ra, rb = find(idxs[0]), find(idxs[k])
            if ra != rb:
                parent[ra] = rb

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    comps = []
    for root, vs in groups.items():
        lmap = {v: i for i, v in enumerate(vs)}
        local = [([lmap[v] for v in idxs], valid)
                 for idxs, valid in cons if idxs[0] in lmap]
        comps.append((vs, local))

    per = []
    for vs, local in comps:
        if not local:
            per.append((vs, None))         # 无约束，随便取
            continue
        sols = solve_comp(local, len(vs), cap)
        # A prefix of the component models cannot prove forced cells.
        if not sols or len(sols) >= cap:
            return set(), set()
        per.append((vs, sols))

    # ---- 全局雷数约束 ----
    flags = sum(1 for r in range(h) for c in range(w) if grid[r][c] == "F")
    need = total - flags
    m = len(per)

    cnt_sets = []
    for vs, sols in per:
        if sols is None:
            cnt_sets.append(set(range(len(vs) + 1)))
        else:
            cnt_sets.append({bin(x).count("1") for x in sols})

    pre = [{0}]
    for s in cnt_sets:
        pre.append({a + b for a in pre[-1] for b in s})
    suf = [set() for _ in range(m + 1)]
    suf[m] = {0}
    for i in range(m - 1, -1, -1):
        suf[i] = {a + b for a in suf[i + 1] for b in cnt_sets[i]}

    if need not in pre[m]:
        return set(), set()

    mines, safes = set(), set()
    for i, (vs, sols) in enumerate(per):
        # 先算出「该分量取哪些雷数」是全局可行的
        ok_counts = set()
        for k in cnt_sets[i]:
            for r in pre[i]:
                if (need - k - r) in suf[i + 1]:
                    ok_counts.add(k)
                    break
        if not ok_counts:
            return set(), set()

        if sols is None:
            # 无约束的自由格：只要「可行雷数」不含 0 就是必雷，
            # 不含 len(vs) 就是必安全。没有局部线索覆盖的格子靠这一步定死。
            if 0 not in ok_counts:
                for v in vs:
                    mines.add(unknown[v])
            elif len(vs) not in ok_counts:
                for v in vs:
                    safes.add(unknown[v])
            continue

        sel = [x for x in sols if bin(x).count("1") in ok_counts]
        if not sel:
            return set(), set()
        allm = (1 << len(vs)) - 1
        always = allm
        never = allm
        for x in sel:
            always &= x
            never &= x ^ allm
        for j, v in enumerate(vs):
            if (always >> j) & 1:
                mines.add(unknown[v])
            elif (never >> j) & 1:
                safes.add(unknown[v])

    return mines, safes
