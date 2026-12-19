"""一代 [T] 无三连 变体求解器。

规则（实测 + 反编译双重确认）：

  [T] 无三连：任意一行/列/斜线上，不能有三颗雷连续紧挨。
      反编译 MinesweeperSolver 里就是：
          for 每个格子 c，对 4 个方向 d = (0,1) (1,0) (1,1) (1,-1)
              NOT( isBomb[c-d] AND isBomb[c] AND isBomb[c+d] )
      4 个方向配每个格子，正好把「所有三连」各枚举一次（三连的中点唯一）。

  [T'] 必三连：反过来，每颗雷都必须处在某个三连里。
      本文件只做 [T]，[T'] 留待以后。

和 [C]/[Q] 的区别 —— 为什么不能照搬 csolve9 的「聚簇+全局耦合」：

  [C] 的跨簇耦合是「雷块在八方向上连通」，是一条**可组合筛选**的全局谓词，
      所以能按线索聚簇（实测 8x8 只有 3 个簇、最大 21 格）、
      簇内枚举全部解、簇间用连通性+总雷数筛组合，做到 0.07 秒出结论。

  [T] 不行，实测 8x8 开局平均：
      线索簇个数        37.1 个（很碎）
      有效三连约束条数 163.3 条
      其中跨簇          130.5 条 = 80%
      即绝大多数三连都横跨多个线索簇，没有「簇内独立求解再组合」的余地。

  优先使用随仓 Z3：先返回数字、总数和三连能立即推出的格；
  其余盘面用精确计数及禁止三连建模，一次反证整组候选格。
  找到反例即排除模型中翻转的候选；仅在 UNSAT 时报告剩余确定格。

  无 Z3 时沿用纯 Python SAT 和下列分层推理：
  每一层都是精确推理（宁可推不动，绝不推错），逐层加覆盖面。

  1) 按数字线索聚簇，簇内枚举全部合法解（含簇内三连约束）
  2) 跨簇三连传播：一条三连里已有 2 颗已知雷 -> 第 3 格必安全
  3) 局部窗口联合枚举：以每个未知格为中心开窗口，窗口内约束一起枚举
  4) 全局雷数（最简单的收尾）
  5) 反证法：先求一个完整解 S，再逐格验证「取相反值」是否可行。
     不可行 => 该格确定。这一步与解的总数无关，能覆盖 3) 因
     「解太多、枚举超限」而放弃的残局 —— 而那正是 8x8 卡住的主因。

坐标是 (x, y) = (列, 行)，和 get_board 的 grid[y][x] 一致。
盘面字符与桥接 view 一致：'#' 未知 / 'F' 已插旗 / 'Q' 问号 /
其余为已翻开的线索（数字）或 '_' 已翻开无线索（含 [T] 的 'O'）。
"""

import random
import time

DIRS4 = [(0, 1), (1, 0), (1, 1), (1, -1)]


# ---------------------------------------------------------------- 基础工具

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


def all_triples(w, h):
    """盘面上所有「同一直线连续三格」，每一条只出现一次。"""
    out = []
    for y in range(h):
        for x in range(w):
            for dx, dy in DIRS4:
                a = (x - dx, y - dy)
                c = (x + dx, y + dy)
                if 0 <= a[0] < w and 0 <= a[1] < h and 0 <= c[0] < w and 0 <= c[1] < h:
                    out.append((a, (x, y), c))
    return out


def popcount(v):
    return bin(v).count("1")


# ---------------------------------------------------------------- 精确枚举

def enum(vl, cons, cap=300000):
    """枚举满足 cons 的全部赋值，返回 (必然雷, 必然安全)。

    vl:   变量列表（未知格坐标）
    cons: [('num', mask, k), ...]  恰好 k 颗雷
          [('max', mask, k), ...]  至多 k 颗雷（[T] 三连用这个，k = |mask|-1）

    DFS + 双向前向检查剪枝。解数超过 cap 时返回空 —— 保证不下错结论。
    """
    n = len(vl)
    if n == 0:
        return set(), set()

    var_cons = [[] for _ in range(n)]
    for ci, (_, mask, _k) in enumerate(cons):
        m = mask
        while m:
            b = m & -m
            var_cons[b.bit_length() - 1].append(ci)
            m ^= b
    if not any(var_cons):
        return set(), set()          # 没有任何约束，推不出东西

    pc = [popcount(m) for _, m, _ in cons]
    val = [-1] * n                   # -1 未定 / 0 安全 / 1 雷
    cnt = [0] * len(cons)            # 约束内已定为雷的个数
    asg = [0] * len(cons)            # 约束内已定的个数

    order = sorted(range(n), key=lambda i: -len(var_cons[i]))
    full = (1 << n) - 1
    always = [full]
    never = [full]
    found = [0]

    def assign(i, v, queue, trail):
        if val[i] != -1:
            return val[i] == v
        val[i] = v
        for ci in var_cons[i]:
            cnt[ci] += v
            asg[ci] += 1
            queue.append(ci)
        trail.append(i)
        return True

    def propagate(queue, trail):
        while queue:
            ci = queue.pop()
            kind, mask, k = cons[ci]
            c1 = cnt[ci]
            left = pc[ci] - asg[ci]
            lo = k if kind == "num" else 0
            if c1 > k or c1 + left < lo:
                return False
            if left == 0:
                continue
            if c1 == k:                      # 上限已满 -> 其余全安全
                m = mask
                while m:
                    b = m & -m
                    i = b.bit_length() - 1
                    m ^= b
                    if val[i] == -1 and not assign(i, 0, queue, trail):
                        return False
            elif lo and c1 + left == lo:     # 下限已顶满 -> 其余全是雷
                m = mask
                while m:
                    b = m & -m
                    i = b.bit_length() - 1
                    m ^= b
                    if val[i] == -1 and not assign(i, 1, queue, trail):
                        return False
        return True

    def dfs2(depth, queue):
        if found[0] > cap:
            return
        if not propagate(queue, trail):
            return
        if depth == n:
            bits = 0
            for i in range(n):
                if val[i] == 1:
                    bits |= 1 << i
            always[0] &= bits
            never[0] &= bits ^ full
            found[0] += 1
            return
        i = order[depth]
        if val[i] != -1:
            dfs2(depth + 1, queue)
            return
        for v in (1, 0):
            mark = len(trail)
            q = []
            if assign(i, v, q, trail):
                dfs2(depth + 1, q)
            while len(trail) > mark:
                j = trail.pop()
                vj = val[j]
                val[j] = -1
                for ci in var_cons[j]:
                    cnt[ci] -= vj
                    asg[ci] -= 1
            if found[0] > cap:
                return

    trail = []
    dfs2(0, [])
    if found[0] == 0 or found[0] > cap:
        return set(), set()

    m = {vl[i] for i in range(n) if always[0] & (1 << i)}
    s = {vl[i] for i in range(n) if never[0] & (1 << i)}
    return m, s


# ---------------------------------------------------------------- 约束收集

def numeric_cons(grid, w, h):
    """已翻开数字格给出的「邻域恰好 n 颗雷」，返回 [(未知格列表, need)]。"""
    out = []
    for y in range(h):
        for x in range(w):
            ch = grid[y][x]
            if not ch.isdigit():
                continue
            need = int(ch)
            unk = []
            for (nx, ny) in neighbors8(x, y, w, h):
                v = grid[ny][nx]
                if v == "F":
                    need -= 1
                elif v == "#":
                    unk.append((nx, ny))
            if unk:
                out.append((unk, need))
    return out


def triple_cons(grid, triples, cells=None):
    """把三连约束化简成「至多 k 颗」。

    一条三连里可能已经有已知雷 / 已翻开的安全格：
      km = 已知雷数，U = 未知格
      km >= 3                     -> 矛盾（旗插错了）
      km + len(U) < 3             -> 这条三连永远凑不满 3 雷，直接丢弃
      km + len(U) == 3            -> 「U 里不能全是雷」= 至多 len(U)-1
    """
    out = []
    forced_safe = set()
    bad = False
    for tri in triples:
        km, unk = 0, []
        for p in tri:
            v = grid[p[1]][p[0]]
            if v == "F":
                km += 1
            elif v == "#":
                if cells is not None and p not in cells:
                    unk = None
                    break
                unk.append(p)
        if unk is None:
            continue                      # 有格子在窗口外，丢掉这条（保守）
        if km >= 3:
            bad = True
            break
        if km + len(unk) < 3:
            continue
        if len(unk) == 1:
            forced_safe.add(unk[0])       # 已 2 颗已知雷，第 3 格必安全
            continue
        out.append((unk, len(unk) - 1))
    return out, forced_safe, bad


def cross_triple_safe(grid, triples):
    """跨簇三连传播：一条三连里已有 2 颗已知雷 -> 第 3 格必安全。

    这是不依赖聚簇的廉价规则，用来补第 1 层聚簇覆盖不到的地方。
    """
    out = set()
    for tri in triples:
        km, unk = 0, []
        for p in tri:
            v = grid[p[1]][p[0]]
            if v == "F":
                km += 1
            elif v == "#":
                unk.append(p)
        if km == 2 and len(unk) == 1:
            out.add(unk[0])
    return out


# ---------------------------------------------------------------- 各层推理

def cluster_deduce(grid, w, h, triples, cap_vars=22, cap_sols=300000):
    """第 1 层：按数字线索聚簇，簇内枚举（含簇内三连约束）。"""
    cons = numeric_cons(grid, w, h)
    if not cons:
        return set(), set(), False

    cells_of = [set(u) for u, _ in cons]
    used = [False] * len(cons)
    mines, safes = set(), set()
    contradiction = False

    for i in range(len(cons)):
        if used[i]:
            continue
        cells = set(cells_of[i])
        grp = [cons[i]]
        used[i] = True
        changed = True
        while changed:
            changed = False
            for j in range(len(cons)):
                if used[j]:
                    continue
                if cells & cells_of[j]:
                    cells |= cells_of[j]
                    grp.append(cons[j])
                    used[j] = True
                    changed = True
        if len(cells) > cap_vars:
            continue

        vl = sorted(cells)
        idx = {c: k for k, c in enumerate(vl)}
        cl = []
        bad = False
        for unk, need in grp:
            mask = 0
            for c in unk:
                mask |= 1 << idx[c]
            if need < 0 or need > popcount(mask):
                bad = True
                break
            cl.append(("num", mask, need))
        if bad:
            contradiction = True
            continue

        tc, forced, bad2 = triple_cons(grid, triples, cells)
        if bad2:
            contradiction = True
            continue
        safes |= forced
        for unk, k in tc:
            mask = 0
            for c in unk:
                mask |= 1 << idx[c]
            cl.append(("max", mask, k))

        m, s = enum(vl, cl, cap_sols)
        mines |= m
        safes |= s

    return mines, safes, contradiction


def window_deduce(grid, w, h, triples, total, cap_unknown=17, cap_sols=120000):
    """第 3 层：以每个未知格为中心开窗口，窗口内数字+三连联合枚举。"""
    unk_all = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    if not unk_all:
        return set(), set()
    whole = len(unk_all) <= cap_unknown

    mines, safes = set(), set()
    tried = set()
    for (cx, cy) in unk_all:
        got = False
        for r in (4, 3, 2):
            x0, y0 = max(0, cx - r), max(0, cy - r)
            x1, y1 = min(w, cx + r + 1), min(h, cy + r + 1)
            region = {(x, y) for y in range(y0, y1) for x in range(x0, x1)}
            key = (x0, y0, x1, y1)
            if key in tried:
                got = True
                break
            unk = [c for c in region if grid[c[1]][c[0]] == "#"]
            if not unk or len(unk) > cap_unknown:
                continue
            tried.add(key)
            vl = sorted(unk)
            idx = {c: k for k, c in enumerate(vl)}
            cl = []
            bad = False
            for u, need in numeric_cons(grid, w, h):
                if any(p not in region for p in u):
                    continue          # 线索邻域出窗口，丢掉
                mask = 0
                for c in u:
                    mask |= 1 << idx[c]
                if need < 0 or need > popcount(mask):
                    bad = True
                    break
                cl.append(("num", mask, need))
            if bad:
                continue
            tc, forced, bad2 = triple_cons(grid, triples, region)
            if bad2:
                continue
            for unk2, k in tc:
                mask = 0
                for c in unk2:
                    mask |= 1 << idx[c]
                cl.append(("max", mask, k))
            m, s = enum(vl, cl, cap_sols)
            mines |= m
            safes |= s | forced
            got = True
            break
        if got:
            continue

    # 全盘未知格够少时，把全局雷数也加进去（这时窗口就是整盘）
    if whole:
        vl = sorted(unk_all)
        idx = {c: k for k, c in enumerate(vl)}
        flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
        need = total - flags
        cl = [("num", (1 << len(vl)) - 1, need)]
        bad = False
        for u, n2 in numeric_cons(grid, w, h):
            mask = 0
            for c in u:
                mask |= 1 << idx[c]
            if n2 < 0 or n2 > popcount(mask):
                bad = True
                break
            cl.append(("num", mask, n2))
        if not bad:
            tc, forced, bad2 = triple_cons(grid, triples, None)
            if not bad2:
                for unk2, k in tc:
                    mask = 0
                    for c in unk2:
                        mask |= 1 << idx[c]
                    cl.append(("max", mask, k))
                m, s = enum(vl, cl, 400000)
                mines |= m
                safes |= s | forced
    return mines, safes


def _min_conflicts(cons, n, assume=None, deadline=None, max_steps=40000, seed=12345):
    """局部搜索找**一个**解（DFS 超限时的兜底）。

    为什么需要它：`[T]` 的绝大多数约束是「三连里至多 2 雷」，
    只有其中 2 格已定为雷时才传播信息。开局雷密度 ~40%，
    等于几乎禁止任何三连，DFS 拿不到剪枝，退化成 2^57 枚举。
    局部搜索在这种「约束紧但不好传播」的实例上通常几十毫秒就命中。

    做法：雷数固定（总数由全局 num 约束给出），每步在「违反的约束里的
    一格」和「外部相反取值的一格」之间交换，只接受不增加违反数的移动。

    返回 model（0/1 列表）或 None。
    """
    rnd = random.Random(seed)
    con_vars = [([i for i in range(n) if mask >> i & 1], kind, k)
                for kind, mask, k in cons]

    # 总雷数：覆盖全部变量的那条 num 约束
    total_need = None
    for vs, kind, k in con_vars:
        if kind == "num" and len(vs) == n:
            total_need = k
            break
    if total_need is None:
        return None

    fixed = dict(assume) if assume else {}
    pinned = sum(1 for v in fixed.values() if v == 1)
    movable = [i for i in range(n) if i not in fixed]
    R = total_need - pinned
    if R < 0 or R > len(movable):
        return None

    val = [0] * n
    for i, v in fixed.items():
        val[i] = v
    for i in rnd.sample(movable, R):
        val[i] = 1

    def viol_of(cj):
        vs, kind, k = con_vars[cj]
        c = sum(val[i] for i in vs)
        if kind == "num":
            return abs(c - k)
        return c - k if c > k else 0

    viols = [viol_of(cj) for cj in range(len(con_vars))]
    total_viol = sum(viols)
    if total_viol == 0:
        return list(val)

    # 变量 -> 参与的约束，用来增量重算
    var_cons = [[] for _ in range(n)]
    for cj, (vs, _, _) in enumerate(con_vars):
        for i in vs:
            var_cons[i].append(cj)

    for step in range(max_steps):
        if total_viol == 0:
            return list(val)
        if deadline is not None and (step & 255) == 0 and time.time() > deadline:
            return None

        bad = [cj for cj in range(len(con_vars)) if viols[cj] > 0]
        if not bad:
            break
        cj = bad[rnd.randrange(len(bad))]
        vs, kind, k = con_vars[cj]
        c = sum(val[i] for i in vs)
        # 需要往里加雷（num 不足 / max 不会不足）
        want_mine = (kind == "num" and c < k)

        # 违反约束里「取错值」的一格，与外部「能补上」的一格交换
        inside = [i for i in vs if i not in fixed and val[i] == (0 if want_mine else 1)]
        outside = [i for i in movable if val[i] == (1 if want_mine else 0)]
        if not inside or not outside:
            continue
        a = inside[rnd.randrange(len(inside))]
        b = outside[rnd.randrange(len(outside))]

        val[a], val[b] = val[b], val[a]
        inc = set(var_cons[a]) | set(var_cons[b])
        backup = {q: viols[q] for q in inc}
        new_total = total_viol
        for q in inc:
            nv = viol_of(q)
            new_total += nv - viols[q]
            viols[q] = nv
        if new_total <= total_viol:
            total_viol = new_total
        else:
            val[a], val[b] = val[b], val[a]
            for q, v0 in backup.items():
                viols[q] = v0

    return list(val) if total_viol == 0 else None


def find_solution(vl, cons, assume=None, cap_nodes=300000, want_model=False,
                  deadline=None, allow_local=True):
    """找**一个**满足全部约束、且符合 assume 的解。

    这是「反证法」的基础：判断「某格是雷」是否可能，
    只需要知道有没有解，与解的总数无关。
    枚举全部解在未知格多时会爆炸，而找单个解通常很快。

    assume:   {下标: 0/1} 预先钉死的取值
    deadline: 绝对时间戳（time.time()），超过就放弃并返回 None。
              有它才能保证单轮耗时可预测 —— 8x8 有些局面单是求一个解
              就要几十秒。
    allow_local: DFS 超限时是否允许退回 min-conflicts 局部搜索。

    返回 True（有解）/ False（无解）/ None（超限或超时，结论未知）
    want_model=True 时返回 (结果, model)，model 是下标到取值的列表。

    注意：局部搜索只能证明「有解」（找到即真），不能证明「无解」，
    所以仅在 DFS 返回 None 时启用，绝不用它下「无解」的结论。
    """
    n = len(vl)
    if n == 0:
        return (True, []) if want_model else True

    pc = [popcount(m) for _, m, _ in cons]
    var_cons = [[] for _ in range(n)]
    for ci, (_, m, _) in enumerate(cons):
        mm = m
        while mm:
            b = mm & -mm
            var_cons[b.bit_length() - 1].append(ci)
            mm ^= b

    val = [-1] * n
    cnt = [0] * len(cons)
    asg = [0] * len(cons)
    nodes = [0]
    trail = []

    def assign(i, v, queue):
        if val[i] != -1:
            return val[i] == v
        val[i] = v
        for ci in var_cons[i]:
            cnt[ci] += v
            asg[ci] += 1
            queue.append(ci)
        trail.append(i)
        return True

    def undo(mark):
        while len(trail) > mark:
            j = trail.pop()
            vj = val[j]
            val[j] = -1
            for ci in var_cons[j]:
                cnt[ci] -= vj
                asg[ci] -= 1

    def propagate(queue):
        while queue:
            ci = queue.pop()
            kind, mask, k = cons[ci]
            c1 = cnt[ci]
            left = pc[ci] - asg[ci]
            lo = k if kind == "num" else 0
            if c1 > k or c1 + left < lo:
                return False
            if left == 0:
                continue
            if c1 == k or (lo and c1 + left == lo):
                want = 0 if c1 == k else 1
                mm = mask
                while mm:
                    b = mm & -mm
                    i = b.bit_length() - 1
                    mm ^= b
                    if val[i] == -1 and not assign(i, want, queue):
                        return False
        return True

    # 预先统计每个变量参与的约束，用来选分支变量
    def pick_branch():
        best, best_score = -1, None
        for ci, (kind, mask, k) in enumerate(cons):
            left = pc[ci] - asg[ci]
            if left <= 0:
                continue
            # 该约束里第一个未定变量：剩余待定越少、约束越紧，优先分支
            mm = mask
            while mm:
                b = mm & -mm
                i = b.bit_length() - 1
                mm ^= b
                if val[i] == -1:
                    if best_score is None or left < best_score:
                        best, best_score = i, left
                    break
        return best

    def dfs(queue):
        nodes[0] += 1
        if nodes[0] > cap_nodes:
            return None
        # 时间硬上限：每 256 个节点查一次，避免 time() 本身成为开销
        if deadline is not None and (nodes[0] & 255) == 0 and time.time() > deadline:
            return None
        if propagate(queue) is False:
            return False
        i = pick_branch()
        if i < 0:
            return True
        for v in (1, 0):
            mark = len(trail)
            q = []
            if assign(i, v, q):
                r = dfs(q)
                if r is True:
                    return True
                if r is None:
                    undo(mark)
                    return None
            undo(mark)
        return False

    q = []
    if assume:
        for i, v in assume.items():
            if not assign(i, v, q):
                return (False, None) if want_model else False

    r = dfs(q)
    if r is None and allow_local:
        # DFS 超限或超时：换 min-conflicts 局部搜索再试一次。
        # 大盘面 [T] 的三连约束几乎不传播（3 格至多 2 雷，要有 2 雷才有信息），
        # DFS 会退化成盲目枚举；此时局部搜索明显更快。
        model = _min_conflicts(cons, n, assume, deadline)
        if model is not None:
            return (True, model) if want_model else True
    if want_model:
        model = list(val) if r is True else None
        if r is True:
            # 传播后仍可能有未定变量（没有约束覆盖），补成安全
            model = [0 if v == -1 else v for v in val]
        return r, model
    return r


def whole_constraints(grid, w, h, triples, total):
    """把整盘所有约束打包，返回 (未知格列表, cons) 或 None（矛盾）。"""
    unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    if not unk:
        return None
    idx = {c: k for k, c in enumerate(unk)}
    cons = []
    for u, need in numeric_cons(grid, w, h):
        mask = 0
        for c in u:
            mask |= 1 << idx[c]
        if need < 0 or need > popcount(mask):
            return None
        cons.append(("num", mask, need))
    tc, forced, bad = triple_cons(grid, triples, None)
    if bad:
        return None
    for u, k in tc:
        mask = 0
        for c in u:
            mask |= 1 << idx[c]
        cons.append(("max", mask, k))
    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    need = total - flags
    if need < 0 or need > len(unk):
        return None
    cons.append(("num", (1 << len(unk)) - 1, need))
    return unk, cons, forced


def candidate_cells(grid, w, h, triples, total, cap_unknown=64,
                    budget=3.0, n_samples=40, min_samples=12):
    """用采样给反证层**排优先级**（不下结论）。

    背景：`[T]` 大盘面约束紧但传播弱，DFS 求一个解都要几秒，
    逐格反证根本跑不完预算。而 min-conflicts 几十毫秒就能采到一个解。

    这一层只做一件事：采一批合法解，把「在采样里从没变过取值」的格子
    排到前面，让 probe_deduce 优先去精确验证它们。

    为什么只排序不下结论：采样是随机的，理论上可能漏掉相反取值的解，
    直接拿它判「确定」有极小概率出错。而排优先级不影响正确性 ——
    最终结论仍由 DFS 穷尽否定来给出。
    """
    built = whole_constraints(grid, w, h, triples, total)
    if not built:
        return []
    unk, cons, forced = built
    if len(unk) > cap_unknown:
        return []

    t0 = time.time()
    deadline = t0 + budget
    vals = [0] * len(unk)
    got = 0
    for seed in range(n_samples):
        if time.time() > deadline:
            break
        m = _min_conflicts(cons, len(unk), None, deadline, max_steps=8000,
                           seed=seed * 7919 + 13)
        if m is None:
            continue
        got += 1
        for i, v in enumerate(m):
            vals[i] |= (1 << v)
        if all(v == 3 for v in vals):
            break
    if got < min_samples:
        return []

    # 采样里恒定的排前面（更可能被精确验证出结论），其余按原序
    stable = [i for i in range(len(unk)) if vals[i] in (1, 2)]
    other = [i for i in range(len(unk)) if vals[i] == 3]
    return [unk[i] for i in stable + other]


def probe_deduce(grid, w, h, triples, total, cap_unknown=64,
                 cap_nodes=400000, budget=6.0):
    """第 5 层：反证法（SAT 式），与解的总数无关。

    关键技巧：先求**一个**解 S，然后对每个未知格 i 只反证「与 S 相反的那个值」：
      S[i]=雷，而「i 是安全」无解  -> i 必是雷（且 S 已经对）
      S[i]=安全，而「i 是雷」无解  -> i 必安全
      反过来那个假设有解           -> 说明 i 在两种取值下都合法 -> 推不出
    每格只需 1 次搜索而不是 2 次。

    budget: 本轮总时间预算（秒）。8x8 残局单轮可能几秒到几十秒，
            加预算保证「推得动就别太久，推不动就早点收手」。
    """
    t0 = time.time()
    deadline = t0 + budget
    built = whole_constraints(grid, w, h, triples, total)
    if not built:
        return set(), set()
    unk, cons, forced = built
    mines, safes = set(), set(forced)
    if len(unk) > cap_unknown:
        return mines, safes

    r, model = find_solution(unk, cons, None, cap_nodes, want_model=True,
                             deadline=deadline)
    if r is not True or model is None:
        return mines, safes
    # model 里 -1 表示传播后仍未定（无约束覆盖），当作安全处理
    model = [0 if v == -1 else v for v in model]
    idx_of = {c: i for i, c in enumerate(unk)}

    # 用采样排优先级：采样里恒定不变的格子更可能有结论，先验它们。
    # 只影响顺序，不影响结论（结论仍由 DFS 穷尽否定给出）。
    #
    # 代价控制：采样本身要花时间，只在「盘面够大、预算还充裕」时才做。
    # 5x5/6x6 的未知格本来就少（<=36），DFS 反证直接跑就行，
    # 加采样只会拖慢（实测前 50 盘从 15s 变成 38s）。
    order = list(range(len(unk)))
    remain = deadline - time.time()
    if len(unk) >= 40 and remain > 2.0:
        cand = candidate_cells(grid, w, h, triples, total,
                               budget=min(0.4, remain * 0.15))
        if cand:
            head = []
            for c in cand:
                i = idx_of.get(c)
                if i is not None and i not in head:
                    head.append(i)
            seen = set(head)
            order = head + [i for i in order if i not in seen]

    # 逐格反证。
    #
    # 不要用「超时次数」提前中断：实测 47 格里只有 3 格难（各要几秒），
    # 其余 44 格都是 0 秒出结果。按次数中断会让后面本来能推的格子全丢掉，
    # 而且那些难格已经试过了，不会重复浪费时间。
    # 只用时间预算兜底。
    got = 0
    for i in order:
        if time.time() > deadline:
            break
        cell = unk[i]
        alt = 1 - model[i]
        r2 = find_solution(unk, cons, {i: alt}, cap_nodes, deadline=deadline,
                           allow_local=False)
        if r2 is None:
            continue                      # 这格太难，跳过，别影响别的格
        if r2 is False:
            # 相反取值不可能 -> 该格确定
            # 注意：allow_local=False 很重要。局部搜索找不到解不代表无解，
            # 只有 DFS 穷尽才配下「无解」的结论，否则会推出错误结论。
            if model[i] == 1:
                mines.add(cell)
            else:
                safes.add(cell)
            got += 1
    return mines, safes


def global_count(grid, w, h, total):
    """第 4 层：全局雷数（最简单的那条）。"""
    mines, safes = set(), set()
    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    remain = total - flags
    if unk:
        if remain == 0:
            safes |= set(unk)
        elif remain == len(unk):
            mines |= set(unk)
    return mines, safes


# ---------------------------------------------------------------- 对外接口

def sat_deduce(grid, w, h, triples, total, deadline=None, assume_cap=200):
    """第 0 层（主引擎）：转成 SAT，用 CDCL 做精确反证。

    为什么这是 `[T]` 的正解：
      `[T]` 的约束大多形如「三格至多两雷」，实例是**欠约束**的
      （47 变量只有 95 条约束）。这类实例有两个反常性质：
          找解极快   —— 随机局部搜索几十毫秒就命中
          证无解极难 —— 而反证「某格必取某值」恰恰要证无解
      朴素 DPLL 在这种 UNSAT 证明上会指数爆炸：实测单格反证在
      400 万节点 / 400 秒预算下仍不收敛。

      CDCL 靠冲突子句学习 + 非时序回跳，把这类证明压到毫秒级：
      同一个盘面从「400 秒推不出」变成 0.17 秒推出 2 雷 1 安全。

    做法：
      把每条数字线索编码成 exactly(邻域, n)，每条三连编码成
      at_most(三格, 2)，全局雷数编码成 exactly(全部, 剩余雷数)。
      然后求一个模型 M，再逐格假设 M[i] 取反求解：
          UNSAT -> 该格取值唯一 -> 得出结论
          SAT   -> 两种取值都可行 -> 推不出
      全部是**精确**结论，没有启发式，不猜。

    assume_cap: 未知格超过这个数就不做（避免实例过大，交给别的层）。
    """
    from sat import SAT, exactly, at_most

    unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    if not unk or len(unk) > assume_cap:
        return set(), set()

    idx = {c: i for i, c in enumerate(unk)}
    s = SAT()
    vs = [s.new_var() for _ in unk]

    def L(c):
        return vs[idx[c]] << 1

    ok = True

    # 数字线索：邻域内雷数恰好等于数字
    for u, need in numeric_cons(grid, w, h):
        if need < 0 or need > len(u):
            ok = False
            break
        exactly(s, [L(c) for c in u], need)
    if not ok:
        return set(), set()

    # 三连：三格至多两雷
    tc, forced, bad = triple_cons(grid, triples, None)
    if bad:
        return set(), set()
    for u, k in tc:
        at_most(s, [L(c) for c in u], k)

    # 全局雷数
    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    need_total = total - flags
    if need_total < 0 or need_total > len(unk):
        return set(), set()
    exactly(s, [v << 1 for v in vs], need_total)

    r = s.solve(deadline=deadline)
    if r is not True:
        return set(), set()
    model = s.model

    mines, safes = set(), set(forced)
    for i, cell in enumerate(unk):
        if deadline is not None and time.time() > deadline:
            break
        mv = model[vs[i]]
        alt = [(vs[i] << 1) | 1] if mv == 1 else [vs[i] << 1]
        r2 = s.solve(alt, deadline=deadline)
        if r2 is False:
            # 相反取值 UNSAT -> 该格唯一确定
            (mines if mv == 1 else safes).add(cell)
        elif r2 is None:
            break                     # 超时，本轮到此为止
    return mines, safes


def _native_round(z, grid, w, h, total, deadline):
    """Prove the backbone with incremental disjunctions of opposite values."""
    triples = all_triples(w, h)
    built = whole_constraints(grid, w, h, triples, total)
    if not built:
        return set(), set()
    cells, constraints, forced = built
    vs = [z.Bool(f"t{i}") for i in range(len(cells))]
    s = z.SolverFor("QF_FD")
    for kind, mask, k in constraints:
        lits = [v for i, v in enumerate(vs) if mask >> i & 1]
        if kind == "num":
            s.add(z.PbEq([(v, 1) for v in lits], k))
        else:  # all non-singleton triples simplify to one negative clause
            s.add(z.Or([z.Not(v) for v in lits]))
    index = {p: i for i, p in enumerate(cells)}
    for p in forced:
        s.add(z.Not(vs[index[p]]))
    def check():
        left = deadline - time.monotonic()
        if left <= 0:
            return z.unknown
        s.set(timeout=max(1, int(1000 * left)))
        return s.check()
    if check() != z.sat:
        return set(), set()
    model = s.model()
    initial = [z.is_true(model.eval(v, model_completion=True)) for v in vs]
    candidates = list(range(len(vs)))
    opposite = [z.Not(v) if bit else v for v, bit in zip(vs, initial)]
    while candidates:
        s.add(z.Or([opposite[i] for i in candidates]))
        outcome = check()
        if outcome == z.unsat:
            return ({cells[i] for i in candidates if initial[i]},
                    {cells[i] for i in candidates if not initial[i]})
        if outcome != z.sat:
            break
        model = s.model()
        candidates = [i for i in candidates if initial[i] ==
                      z.is_true(model.eval(vs[i], model_completion=True))]
    return set(), set()


def deduce_round(grid, w, h, total, triples=None, budget=6.0):
    """一轮推理，返回 (必然雷, 必然安全)。

    budget: 时间预算（秒）。

    层次按「先强后弱」排：
      0) SAT/CDCL  —— 主引擎，精确反证，大多数局面这一步就够
      1) 线索聚簇  —— 极小盘面时省掉 SAT 建库开销
      2) 跨簇三连传播
      3) 局部窗口
      4) 全局雷数
    probe_deduce（旧的反证层）已被 SAT 取代，保留代码作为参考与兜底，
    但默认不再调用 —— 它在 8x8 上要 6 秒还推不出来。
    """
    if triples is None:
        triples = all_triples(w, h)

    deadline = time.time() + budget
    mines, safes = set(), set()

    # 0) SAT 主引擎
    m, s = sat_deduce(grid, w, h, triples, total, deadline=deadline)
    mines |= m
    safes |= s

    # 1) 聚簇（便宜，且能在 SAT 未覆盖时补漏）
    m, s, bad = cluster_deduce(grid, w, h, triples)
    if not bad:
        mines |= m
        safes |= s

    # 2) 跨簇三连传播
    safes |= cross_triple_safe(grid, triples)

    # 3) 局部窗口
    m, s = window_deduce(grid, w, h, triples, total)
    mines |= m
    safes |= s

    # 4) 全局雷数
    m, s = global_count(grid, w, h, total)
    mines |= m
    safes |= s

    conflict = mines & safes
    mines -= conflict
    safes -= conflict
    mines = {c for c in mines if grid[c[1]][c[0]] == "#"}
    safes = {c for c in safes if grid[c[1]][c[0]] == "#"}
    conflict = mines & safes
    return mines - conflict, safes - conflict


def solve(grid, w, h, total, max_rounds=60, budget=6.0, total_budget=None):
    """返回当前可证明的雷和安全格；调用方翻开安全格后应传入新盘面。

    Z3 可用时，一次调用只返回廉价规则的结果或一次完整模型反证的结果。
    单次反证预算为 min(budget, total_budget)，超时不猜测。无 Z3 时沿用
    原来的逐轮 SAT/枚举兜底，最多 max_rounds 轮。
    """
    if total_budget is None:
        total_budget = budget * 2
    if max_rounds <= 0 or total_budget <= 0 or budget <= 0:
        return set(), set()
    from variant_sat_utils import _load_z3
    z = _load_z3()
    if z is not None:
        # Return cheap moves immediately: revealing safes supplies new clues.
        mines, safes = global_count(grid, w, h, total)
        safes |= cross_triple_safe(grid, all_triples(w, h))
        for cells, n in numeric_cons(grid, w, h):
            if n == 0:
                safes.update(cells)
            elif n == len(cells):
                mines.update(cells)
        if mines or safes:
            return mines - safes, safes - mines
        return _native_round(z, grid, w, h, total,
                             time.monotonic() + min(budget, total_budget))
    work = [list(row) for row in grid]
    triples = all_triples(len(work[0]), len(work))
    all_m, all_s = set(), set()
    deadline = time.time() + total_budget

    for _ in range(max_rounds):
        left = deadline - time.time()
        if left <= 0:
            break
        m, s = deduce_round(work, w, h, total, triples,
                            budget=min(budget, left))
        m = {c for c in m if work[c[1]][c[0]] == "#"} - all_s
        s = {c for c in s if work[c[1]][c[0]] == "#"} - all_m
        c = m & s
        m -= c
        s -= c
        if not m and not s:
            break
        for (x, y) in m:
            work[y][x] = "F"
            all_m.add((x, y))
        for (x, y) in s:
            work[y][x] = "_"
            all_s.add((x, y))
    return all_m, all_s
