"""一代 [O] 连接 变体求解器。

规则（反编译 + 1200 个谜题库盘面双重验证，0 例外）：

  [O] 连接，三条同时成立：
    (1) 所有非雷格在四方向上互相连通
    (2) 所有雷在四方向上连通到盘外
    (3) 禁止对角「X」形：2x2 里对角两格是雷、另一对角两格非雷

  `violates()` 对这 1200 个盘面全部判合法，规则理解无误。

默认 solve 使用增量连通割：
  solve_cegar 从数字、总雷数和 X 形约束起步，按需加入保留全部合法
  模型的连通割。它只查询与合法基准解相反的取值；一个合法反例会
  同时排除所有与基准不同的格，避免重复查询。只有底层 SAT 明确返回
  UNSAT 才证明某格唯一；耗尽时间或迭代上限只表示未知。

  solve_distance 保留距离标记实现作为参考。它在有已知安全根时精确
  编码两种连通性；没有已知安全格时，保守省略安全区连通性，可能少
  推结论，但不会把未知格误选成安全根。默认路径会校验完整连通性。

参考编码 —— **距离标记法（distance labeling）**：

  这是连通性的标准 SAT 编码，比单商品流简单得多，也不容易写错。

  设活跃格集合 A（非雷区，或雷区）。选一个源点 r。
  给每个格子 c 一个整数标记 d(c)，取值 0..n：
    - d(r) = 0
    - 若 c 活跃且 c != r，则必须存在邻居 nb 活跃，且 d(nb) = d(c) - 1
    - 不活跃的格子可以把标记设成任意值（不参与）

  正确性：
    * 若所有活跃格都满足上式，则从任意活跃格沿 d 递减走，
      每步 d 减 1 且停在活跃格上，必然有限步到 d=0，
      而 d=0 只有 r（唯一），所以每个活跃格都能走到 r => 连通。
    * 反之若 A 连通，按到 r 的 BFS 距离赋值即满足。

  所以这是**精确等价**，不是近似。变量数 O(n^2)。

  「d(c) = k 时存在邻居 d = k-1」用子句表达：
      d(c) >= k  AND  d(c) <= k   ->  OR over nb [ d(nb) >= k-1 AND d(nb) <= k-1 ]
  用 unary 表示 d(c) >= k，配合单调性即可。

  已翻开的格子在这里当作常量：已知是雷的格子不进非雷区，反之亦然。
"""

import time

from sat import SAT, exactly

DIRS4 = [(1, 0), (-1, 0), (0, 1), (0, -1)]


def neighbors4(x, y, w, h):
    out = []
    for dx, dy in DIRS4:
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h:
            out.append((nx, ny))
    return out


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


def numeric_cons(grid, w, h):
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


# ---------------------------------------------------------------- 校验器

def violates(mines, w, h, edge_outside=True):
    """检查完整雷图是否违反 [O]。None = 合法。

    edge_outside=False 时跳过「雷必须接盘外」这一条，
    用于验证「雷区是否连通」这条较弱的性质。
    """
    for y in range(h - 1):
        for x in range(w - 1):
            a = (x, y) in mines
            b = (x + 1, y) in mines
            c = (x, y + 1) in mines
            d = (x + 1, y + 1) in mines
            if a and d and not b and not c:
                return "X"
            if b and c and not a and not d:
                return "X"

    safe = [(x, y) for y in range(h) for x in range(w) if (x, y) not in mines]
    if safe:
        seen = {safe[0]}
        stack = [safe[0]]
        while stack:
            x, y = stack.pop()
            for (nx, ny) in neighbors4(x, y, w, h):
                if (nx, ny) not in mines and (nx, ny) not in seen:
                    seen.add((nx, ny))
                    stack.append((nx, ny))
        if len(seen) != len(safe):
            return "safe-disconnected"

    if mines and edge_outside:
        seen = set()
        stack = []
        for (x, y) in mines:
            if x == 0 or y == 0 or x == w - 1 or y == h - 1:
                seen.add((x, y))
                stack.append((x, y))
        while stack:
            x, y = stack.pop()
            for (nx, ny) in neighbors4(x, y, w, h):
                if (nx, ny) in mines and (nx, ny) not in seen:
                    seen.add((nx, ny))
                    stack.append((nx, ny))
        if seen != mines:
            return "mine-not-outside"
    return None


def _components4(nodes, w, h):
    """Return four-neighbor components of a set of grid cells."""
    remaining = set(nodes)
    components = []
    while remaining:
        start = remaining.pop()
        component = {start}
        stack = [start]
        while stack:
            x, y = stack.pop()
            for neighbor in neighbors4(x, y, w, h):
                if neighbor in remaining:
                    remaining.remove(neighbor)
                    component.add(neighbor)
                    stack.append(neighbor)
        components.append(component)
    return components


def _cegar_local_connectivity_cuts(grid, w, h, unk, vs, idx):
    """Return necessary local clauses for safe and mine connectivity.

    With a fixed safe cell, every unknown safe cell needs a safe neighbor.
    Every interior unknown mine needs a mine neighbor to reach the board edge.
    These clauses do not prove full connectivity, but cheaply prune isolated
    candidates before CEGAR starts enumerating complete models.
    """
    known_safe = any(
        (x, y) not in idx and grid[y][x] != "F"
        for y in range(h) for x in range(w))
    clauses = []
    for cell in unk:
        x, y = cell
        neighbors = neighbors4(x, y, w, h)

        if known_safe and not any(grid[ny][nx] not in ("#", "F")
                                  for nx, ny in neighbors):
            clauses.append([vs[idx[cell]] << 1] + [
                (vs[idx[neighbor]] << 1) | 1
                for neighbor in neighbors if neighbor in idx])

        if x not in (0, w - 1) and y not in (0, h - 1) and not any(
                grid[ny][nx] == "F" for nx, ny in neighbors):
            clauses.append([(vs[idx[cell]] << 1) | 1] + [
                vs[idx[neighbor]] << 1
                for neighbor in neighbors if neighbor in idx])
    return clauses


def _cegar_connectivity_cuts(mine_unknown, grid, w, h, unk, vs, idx):
    """Build valid cut clauses for disconnected safe and mine components.

    Every active member c of a rootless component S needs an active boundary
    cell on its path to the root: not-active(c) OR active(boundary(S)). Adding
    this per member is stronger than allowing any one cell in S to deactivate.
    A fixed active member reduces the condition to the boundary clause alone.
    A fixed safe cell roots safe-region cuts; mines use the virtual outside.
    """
    allcells = {(x, y) for y in range(h) for x in range(w)}
    flags = {(x, y) for y in range(h) for x in range(w)
             if grid[y][x] == "F"}
    mines = flags | set(mine_unknown)
    cuts = []

    known_safe = [c for c in allcells
                  if c not in idx and grid[c[1]][c[0]] != "F"]
    if known_safe:
        root = known_safe[0]
        for component in _components4(allcells - mines, w, h):
            if root in component:
                continue
            boundary = {n for c in component for n in neighbors4(c[0], c[1], w, h)
                        if n not in component}
            boundary_lits = [(vs[idx[c]] << 1) | 1
                             for c in sorted(boundary) if c in idx]
            if any(c not in idx for c in component):
                # A fixed safe cell in S cannot disappear: its path to root
                # must cross this boundary in every legal assignment.
                cuts.append(boundary_lits)
            else:
                for c in sorted(component):
                    cuts.append([vs[idx[c]] << 1] + boundary_lits)

    for component in _components4(mines, w, h):
        if any(x == 0 or y == 0 or x == w - 1 or y == h - 1
               for x, y in component):
            continue
        boundary = {n for c in component for n in neighbors4(c[0], c[1], w, h)
                    if n not in component}
        boundary_lits = [vs[idx[c]] << 1 for c in sorted(boundary) if c in idx]
        if component & flags:
            # A fixed mine must still reach OUT, regardless of changes to
            # the unknown members currently sharing this component.
            cuts.append(boundary_lits)
        else:
            for c in sorted(component):
                cuts.append([(vs[idx[c]] << 1) | 1] + boundary_lits)

    return cuts


def _vertex_separator(allowed, removable, target, w, h, *, root=None, outside=False):
    """Return an unknown-cell vertex cut between target and a fixed root.

    The graph contains every cell that could be active under the current
    observations. Unknown vertices have unit capacity; fixed active cells and
    the target have infinite capacity. A finite minimum cut therefore contains
    only unknown cells whose activation is necessary for every potential path.
    """
    cells = [(x, y) for y in range(h) for x in range(w)]
    cell_id = {cell: i for i, cell in enumerate(cells)}
    source, sink = 2 * len(cells), 2 * len(cells) + 1
    inf = len(removable) + 1
    graph = [[] for _ in range(sink + 1)]

    def add_edge(a, b, capacity):
        graph[a].append([b, capacity, len(graph[b])])
        graph[b].append([a, 0, len(graph[a]) - 1])

    for cell in allowed:
        i = cell_id[cell]
        capacity = 1 if cell in removable and cell != target else inf
        add_edge(2 * i, 2 * i + 1, capacity)
        for neighbor in neighbors4(cell[0], cell[1], w, h):
            if neighbor in allowed:
                add_edge(2 * i + 1, 2 * cell_id[neighbor], inf)

    if outside:
        for cell in allowed:
            x, y = cell
            if x == 0 or y == 0 or x == w - 1 or y == h - 1:
                add_edge(source, 2 * cell_id[cell], inf)
    else:
        add_edge(source, 2 * cell_id[root], inf)
    add_edge(2 * cell_id[target] + 1, sink, inf)

    total = 0
    while True:
        level = [-1] * len(graph)
        level[source] = 0
        queue = [source]
        for node in queue:
            for neighbor, capacity, _ in graph[node]:
                if capacity and level[neighbor] < 0:
                    level[neighbor] = level[node] + 1
                    queue.append(neighbor)
        if level[sink] < 0:
            break
        cursor = [0] * len(graph)

        def send(node, amount):
            if node == sink:
                return amount
            while cursor[node] < len(graph[node]):
                edge = graph[node][cursor[node]]
                neighbor, capacity, reverse = edge
                if capacity and level[neighbor] == level[node] + 1:
                    pushed = send(neighbor, min(amount, capacity))
                    if pushed:
                        edge[1] -= pushed
                        graph[neighbor][reverse][1] += pushed
                        return pushed
                cursor[node] += 1
            return 0

        while True:
            pushed = send(source, inf)
            if not pushed:
                break
            total += pushed
            if total >= inf:
                return None

    reachable = {source}
    queue = [source]
    for node in queue:
        for neighbor, capacity, _ in graph[node]:
            if capacity and neighbor not in reachable:
                reachable.add(neighbor)
                queue.append(neighbor)
    return {cell for cell in removable
            if 2 * cell_id[cell] in reachable
            and 2 * cell_id[cell] + 1 not in reachable}


def _cegar_separator_cuts(grid, w, h, unk, vs, idx):
    """Seed target-guarded cuts from the fixed observation topology.

    These are necessary connectivity conditions for every target cell, not
    merely the disconnected components seen in one SAT model.
    """
    allcells = {(x, y) for y in range(h) for x in range(w)}
    unknown = set(unk)
    flags = {(x, y) for y in range(h) for x in range(w)
             if grid[y][x] == "F"}
    fixed_safe = allcells - unknown - flags
    cuts = []

    if fixed_safe:
        root = min(fixed_safe, key=lambda c: (c[1], c[0]))
        safe_graph = allcells - flags
        targets = [(cell, cell in unknown) for cell in sorted(unknown)]
        targets.extend((cell, False) for cell in sorted(fixed_safe - {root}))
        for target, conditional in targets:
            separator = _vertex_separator(
                safe_graph, unknown, target, w, h, root=root)
            if separator is None:
                continue
            clause = []
            if conditional:
                clause.append(vs[idx[target]] << 1)
            clause.extend((vs[idx[cell]] << 1) | 1
                          for cell in sorted(separator))
            cuts.append(clause)

    mine_graph = unknown | flags
    mine_targets = [(cell, cell in unknown) for cell in sorted(mine_graph)]
    for target, conditional in mine_targets:
        separator = _vertex_separator(
            mine_graph, unknown, target, w, h, outside=True)
        if separator is None:
            continue
        clause = []
        if conditional:
            clause.append((vs[idx[target]] << 1) | 1)
        clause.extend(vs[idx[cell]] << 1 for cell in sorted(separator))
        cuts.append(clause)

    return cuts


def _cegar_model_separator_cuts(mine_unknown, grid, w, h, unk, vs, idx):
    """Return model-guided necessary cuts for rootless active components.

    The allowed graph contains all currently active cells and the inactive
    unknown frontier. Only frontier cells are removable in the vertex cut.
    Unknowns outside the graph are guarded: if they stay inactive and a target
    stays active, every legal path must cross the separator.
    """
    allcells = {(x, y) for y in range(h) for x in range(w)}
    unknown = set(unk)
    flags = {(x, y) for y in range(h) for x in range(w)
             if grid[y][x] == "F"}
    mines = flags | set(mine_unknown)
    cuts = []

    # Safe components connect to a fixed known-safe root.
    known_safe = allcells - unknown - flags
    if known_safe:
        safe_active = allcells - mines
        root = min(known_safe, key=lambda c: (c[1], c[0]))
        frontier = {n for c in safe_active for n in neighbors4(c[0], c[1], w, h)
                    if n in unknown and n not in safe_active}
        allowed = safe_active | frontier
        excluded = unknown - allowed
        for component in _components4(safe_active, w, h):
            if root in component:
                continue
            targets = sorted(component, key=lambda c: (c[1], c[0]))
            for target in targets:
                separator = _vertex_separator(
                    allowed, frontier, target, w, h, root=root)
                if separator is None:
                    continue
                # Excluded mines becoming safe invalidates this conditional
                # cut; otherwise an active target needs a safe separator.
                clause = [(vs[idx[c]] << 1) | 1 for c in sorted(excluded)]
                if target in unknown:
                    clause.append(vs[idx[target]] << 1)
                clause.extend((vs[idx[c]] << 1) | 1 for c in sorted(separator))
                cuts.append(clause)

    # Mine components connect to any board-edge cell (the virtual outside).
    mine_active = mines
    mine_frontier = {n for c in mine_active for n in neighbors4(c[0], c[1], w, h)
                     if n in unknown and n not in mine_active}
    mine_allowed = mine_active | mine_frontier
    mine_excluded = unknown - mine_allowed
    for component in _components4(mine_active, w, h):
        if any(x == 0 or y == 0 or x == w - 1 or y == h - 1
               for x, y in component):
            continue
        targets = sorted(component, key=lambda c: (c[1], c[0]))
        for target in targets:
            separator = _vertex_separator(
                mine_allowed, mine_frontier, target, w, h, outside=True)
            if separator is None:
                continue
            # Excluded safe cells becoming mines invalidates this conditional
            # cut; otherwise an active target needs a mine separator.
            clause = [vs[idx[c]] << 1 for c in sorted(mine_excluded)]
            if target in unknown:
                clause.append((vs[idx[target]] << 1) | 1)
            clause.extend(vs[idx[c]] << 1 for c in sorted(separator))
            cuts.append(clause)

    return cuts


# ---------------------------------------------------------------- 距离标记编码

def add_connected(sat, cells, source, active_lit, adj, maxd=None):
    """距离标记法：所有 active 格都能沿 active 邻格走到 source。

    记号约定（整个函数严格照此，避免下标混淆）：
        ge(c, k)  =  字面量「d(c) >= k」，k >= 1；k <= 0 恒真（None）

    编码：
      (1) 单调      d(c) >= k+1  ->  d(c) >= k
      (2) 上界      NOT d(c) >= maxd
      (3) 不活跃    d(c) = 0（即所有 ge(c,k) 为假）
      (4) 只有源点  d = 0：源点强制 d=0；其余活跃格强制 d >= 1
      (5) 递减      若 c 活跃、c != source、d(c) = k+1，
                    则存在活跃邻居 nb 使 d(nb) = k

    「d = k 恰好」写成  ge(c,k)  且  NOT ge(c,k+1)。
    注意 ge(c,0) 恒真，所以 k=0 时「d = 0」只剩 NOT ge(c,1)。

    正确性：
      满足 (1)-(5) 时，从任意活跃格沿 (5) 走，距离严格减 1 且始终停在
      活跃格上，有限步到达 d=0；由 (4) 活跃格里 d=0 的只有 source，
      所以都连到 source => 连通。
      反过来连通图上按 BFS 距离赋值即满足全部条件。精确等价。
    """
    n = len(cells)
    if n == 0:
        return 0
    if maxd is None:
        maxd = n

    def is_const(a):
        return isinstance(a, tuple)

    # (邻居, k) -> 「d(邻居)=k 且活跃」的 Tseitin 变量，跨格子复用
    opt_cache = {}

    # d[c][k-1] 表示 d(c) >= k，k = 1..maxd
    d = {}
    nv = 0
    for c in cells:
        d[c] = []
        for _ in range(maxd):
            d[c].append(sat.new_var())
            nv += 1

    def ge(c, k):
        """字面量「d(c) >= k」。k <= 0 恒真 -> None；k > maxd 恒假 -> ('const', False)"""
        if k <= 0:
            return None
        if k > maxd:
            return ("const", False)
        return d[c][k - 1] << 1

    def add_clause_safe(lits):
        out = []
        for l in lits:
            if l is None:
                continue                       # 恒真字面量，跳过
            if isinstance(l, tuple):
                if l[1] is True:
                    return                     # 子句恒真
                continue                       # 恒假字面量，丢掉
            out.append(l)
        sat.add_clause(out)

    # (1) 单调：ge(c,k+1) -> ge(c,k)  即  (¬ge(c,k+1) ∨ ge(c,k))
    #
    # 这里曾经写成 `ge(c,k+1) and (ge(c,k+1) ^ 1)`，Python 的 and 会返回
    # 第二个操作数，等于把「变量编号」当字面量传下去，整条编码全乱。
    # 单调性的正确写法就是取反后放进子句。
    for c in cells:
        for k in range(1, maxd):
            add_clause_safe([ge(c, k + 1) ^ 1, ge(c, k)])

    # (2) 上界
    for c in cells:
        add_clause_safe([ge(c, maxd) ^ 1])

    # (3) 不活跃 -> d = 0，即  (active(c) ∨ ¬ge(c,k))
    #
    # 曾经写成 [a ^ 1, ge ^ 1]，那是「¬active ∨ ¬ge」，
    # 含义反了：变成「活跃格必须 d=0」。这就是此前所有失败的根因。
    for c in cells:
        a = active_lit(c)
        for k in range(1, maxd + 1):
            if is_const(a):
                if a[1] is False:
                    add_clause_safe([ge(c, k) ^ 1])
            else:
                add_clause_safe([a, ge(c, k) ^ 1])

    # (4) 只有源点 d = 0
    if source is not None:
        for k in range(1, maxd + 1):
            add_clause_safe([ge(source, k) ^ 1])      # 源点 d=0
        for c in cells:
            if c == source:
                continue
            a = active_lit(c)
            if is_const(a) and a[1] is False:
                continue
            cond = [] if is_const(a) else [a ^ 1]
            add_clause_safe(cond + [ge(c, 1)])        # 其余活跃格 d>=1

    # (5) 递减条件
    for c in cells:
        if source is not None and c == source:
            continue
        a = active_lit(c)
        if is_const(a) and a[1] is False:
            continue
        a_neg = [] if is_const(a) else [a ^ 1]

        for k in range(0, maxd):
            # 条件：d(c) = k+1   <=>  ge(c,k+1) 且 NOT ge(c,k+2)
            lo = ge(c, k + 1)
            hi = ge(c, k + 2)
            if isinstance(hi, tuple) and hi[1] is False:
                cond = [lo] if lo is not None else []
                # d(c) 不可能 >= k+2，那 d(c)=k+1 就是 ge(c,k+1) 为真
            else:
                cond = []
                if lo is not None:
                    cond.append(lo)
                if hi is not None:
                    cond.append(hi ^ 1)
            if not cond:
                # d(c) = k+1 恒成立（只可能发生在 k+1 = 0，即 k=-1，不会到这里）
                pass

            # 每个邻居构成一个「选项」：
            #     active(nb)  AND  d(nb) = k
            # 这是一组**合取**，必须用辅助变量打包成单个字面量，
            # 再把「条件 -> OR over 选项」写成子句。
            #
            # 曾经把合取的字面量直接塞进析取子句，等于把条件弱化成
            # 「邻居活跃 或 d>=k 或 d<k+1」——「邻居活跃」通常恒真，
            # 整条约束就此失效，不连通的盘面全被判成可满足。
            # 每个邻居构成一个「合取选项」：
            #     active(nb)  AND  d(nb) = k
            # 约束是  条件 -> (选项1 OR 选项2 OR ...)
            #
            # 这是「析取里含合取」（DNF），不能直接写成 CNF，
            # 必须给每个选项一个变量（Tseitin）。
            #
            # 但同一个 (邻居, k) 的「d(nb)=k」条件在不同格子、不同 k 下
            # 会被反复求值。用缓存避免重复建变量 —— 之前 8x8 上
            # 辅助变量涨到 1.7 万个（距离变量只有 4187），主因就是没有缓存。
            opt_lits = []
            for nb in adj(c):
                if nb not in d:
                    continue
                parts = []
                an = active_lit(nb)
                if is_const(an):
                    if an[1] is False:
                        continue
                else:
                    parts.append(an)
                g1 = ge(nb, k)
                if isinstance(g1, tuple):
                    if g1[1] is False:
                        continue
                elif g1 is not None:
                    parts.append(g1)
                g2 = ge(nb, k + 1)
                if isinstance(g2, tuple):
                    if g2[1] is True:
                        continue
                elif g2 is not None:
                    parts.append(g2 ^ 1)

                if not parts:
                    opt_lits = None
                    break
                if len(parts) == 1:
                    opt_lits.append(parts[0])
                    continue
                key = (nb, k)
                if key in opt_cache:
                    opt_lits.append(opt_cache[key])
                    continue
                aux = sat.new_var()
                nv += 1
                alit = aux << 1
                for pp in parts:
                    sat.add_clause([alit ^ 1, pp])
                opt_cache[key] = alit
                opt_lits.append(alit)

            if opt_lits is None:
                continue
            if not opt_lits:
                add_clause_safe(a_neg + [x ^ 1 for x in cond])
                continue
            add_clause_safe(a_neg + [x ^ 1 for x in cond] + opt_lits)
    return nv


# ---------------------------------------------------------------- 主求解

def add_connected_outside(sat, cells, active_lit, adj, maxd=None, w=None, h=None):
    """雷区「连到盘外」的编码。

    把盘外当成一个虚拟节点 OUT，**让 OUT 与所有边界格双向相邻**，
    然后对 cells + [OUT] 跑一次普通的连通性编码，源点是 OUT。

    注意 OUT 必须出现在边界格的邻接表里，否则普通格子永远走不到 OUT，
    编码会把所有合法解都判成 UNSAT（这个坑踩过一次）。

    cells 里的格子按 (x, y) 给出；边界 = x 为 0 或 w-1，或 y 为 0 或 h-1。
    """
    if not cells:
        return 0
    cells = list(cells)
    cellset = set(cells)
    if w is None:
        w = max(c[0] for c in cells) + 1
    if h is None:
        h = max(c[1] for c in cells) + 1

    border = [c for c in cells
              if c[0] == 0 or c[1] == 0 or c[0] == w - 1 or c[1] == h - 1]

    OUT = ("OUT", 0)
    ext = cells + [OUT]

    def act(c):
        if c == OUT:
            return ("const", True)
        return active_lit(c)

    def adj2(c):
        if c == OUT:
            return list(border)
        nbs = [n for n in adj(c) if n in cellset]
        if c in border:
            nbs = nbs + [OUT]          # 边界格与盘外相邻
        return nbs

    return add_connected(sat, ext, OUT, act, adj2,
                         maxd=maxd or (len(ext) + 1))


def _build(grid, w, h, total, extra=None):
    """建距离标记 SAT；无已知安全根时保守放宽安全区连通性。"""
    unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    idx = {c: i for i, c in enumerate(unk)}
    allcells = [(x, y) for y in range(h) for x in range(w)]

    s = SAT()
    vs = [s.new_var() for _ in unk]

    def M(c):
        return vs[idx[c]] << 1

    def SAFE(c):
        return (vs[idx[c]] << 1) | 1

    # 数字线索
    for u, need in numeric_cons(grid, w, h):
        if need < 0 or need > len(u):
            return None
        exactly(s, [M(c) for c in u], need)

    # 总雷数
    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    need_total = total - flags
    if need_total < 0 or need_total > len(unk):
        return None
    exactly(s, [v << 1 for v in vs], need_total)

    if extra:
        for u, need in extra:
            exactly(s, [M(c) for c in u], need)

    # (3) X 形
    for y in range(h - 1):
        for x in range(w - 1):
            a, b = (x, y), (x + 1, y)
            cc, dd = (x, y + 1), (x + 1, y + 1)
            for (m1, m2, s1, s2) in ((a, dd, b, cc), (b, cc, a, dd)):
                lits = []
                dead = False
                for cell, neg in ((m1, True), (m2, True), (s1, False), (s2, False)):
                    cx, cy = cell
                    v = grid[cy][cx]
                    if cell in idx:
                        lits.append((vs[idx[cell]] << 1) | (1 if neg else 0))
                    else:
                        is_mine = (v == "F")
                        holds = (not is_mine) if neg else is_mine
                        if holds:
                            dead = True
                            break
                if not dead:
                    s.add_clause(lits)

    def active_mine(c):
        x, y = c
        if c in idx:
            return vs[idx[c]] << 1
        return ("const", grid[y][x] == "F")

    def active_safe(c):
        x, y = c
        if c in idx:
            return (vs[idx[c]] << 1) | 1
        return ("const", grid[y][x] != "F")

    allset = set(allcells)

    def adj_all(c):
        return [n for n in neighbors4(c[0], c[1], w, h) if n in allset]

    # (1) 非雷区连通。源点必须是已知安全格。
    #     若当前没有已知安全格，不能把未知格强行当根：那会排除
    #     「该格其实是雷」的合法解，并可能产生错误的确定推理。此时
    #     暂时省略这条约束，相当于放宽模型；在放宽后的模型里仍成立的
    #     确定结论，在真实模型里也成立。首次安全格翻开后会恢复精确约束。
    safe_known = [c for c in allcells if c not in idx and grid[c[1]][c[0]] != "F"]
    if safe_known:
        src_safe = safe_known[0]
        # maxd 的上界：非雷区最多有 (格子数 - 雷数) 个活跃格，
        # 任何简单路径的长度都不会超过活跃格数。
        # 用这个当上界比用格子数小得多（7x7 里 29 vs 49），
        # 变量数线性下降。注意不能更小 —— 蛇形路径可能接近活跃格数。
        # 活跃非雷格 = 全部格子 - 全部雷（已插的旗 + 还要放的）
        n_mine_total = flags + need_total
        maxd_safe = max(2, len(allcells) - n_mine_total)
        safe_candidates = [c for c in allcells if grid[c[1]][c[0]] != "F"]
        add_connected(s, safe_candidates, src_safe, active_safe, adj_all,
                      maxd=maxd_safe)

    # (2) 雷区连到盘外
    # 雷区同理：最多 need_total 个活跃格。
    mine_candidates = [c for c in allcells if c in idx or grid[c[1]][c[0]] == "F"]
    add_connected_outside(s, mine_candidates, active_mine, adj_all,
                          # 活跃雷格 = 已插的旗 + 还要放的雷。
                          # 之前写成 need_total + 1 是错的：need_total 只是
                          # 「还要放几颗」，中局 flags 很大时会把上界压得过小，
                          # 导致连通性被误判成不可满足 -> 推出错误结论。
                          maxd=flags + need_total + 1, w=w, h=h)
    return s, unk, vs, idx


def _base_local(sat, grid, w, h, total, unk, idx, vs):
    """加入数字线索、总雷数、X 形三类局部约束。返回 need_total 或 None。"""
    for u, need in numeric_cons(grid, w, h):
        if need < 0 or need > len(u):
            return None
        exactly(sat, [vs[idx[c]] << 1 for c in u], need)

    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    need_total = total - flags
    if need_total < 0 or need_total > len(unk):
        return None
    exactly(sat, [v << 1 for v in vs], need_total)

    for y in range(h - 1):
        for x in range(w - 1):
            a, b = (x, y), (x + 1, y)
            cc, dd = (x, y + 1), (x + 1, y + 1)
            for (m1, m2, s1, s2) in ((a, dd, b, cc), (b, cc, a, dd)):
                lits = []
                dead = False
                for cell, neg in ((m1, True), (m2, True), (s1, False), (s2, False)):
                    cx, cy = cell
                    if cell in idx:
                        lits.append((vs[idx[cell]] << 1) | (1 if neg else 0))
                    else:
                        is_mine = (grid[cy][cx] == "F")
                        holds = (not is_mine) if neg else is_mine
                        if holds:
                            dead = True
                            break
                if not dead:
                    sat.add_clause(lits)
    return need_total


def _cegar_find(grid, w, h, total, deadline, max_iter=6000):
    """用 CEGAR 找一个合法解。

    为什么要它：完整编码 8x8 开局求首解要 57 秒（14971 次冲突），
    而 CEGAR 只要 4 秒（1267 次）。连通性约束对 CDCL 极不友好，
    「求解 -> 校验 -> 阻塞违规模型」反而更快。

    返回 (mines, unk, vs) 或 (None, None, None)。
    """
    unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    if not unk:
        return None, None, None
    idx = {c: i for i, c in enumerate(unk)}

    s = SAT()
    vs = [s.new_var() for _ in unk]
    if _base_local(s, grid, w, h, total, unk, idx, vs) is None:
        return None, None, None

    flags = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "F"}
    for _ in range(max_iter):
        if time.time() > deadline:
            return None, None, None
        r = s.solve(deadline=deadline)
        if r is not True:
            return None, None, None
        mine = {unk[i] for i in range(len(unk)) if s.model[vs[i]] == 1}
        if violates(mine | flags, w, h) is None:
            return mine, unk, vs
        cuts = _cegar_connectivity_cuts(mine, grid, w, h, unk, vs, idx)
        if cuts:
            for clause in cuts:
                s.add_clause(clause)
        else:
            # With no known-safe root, retain the conservative full-model block.
            # It avoids choosing an unknown cell as a permanent safe root.
            s.add_clause([((vs[i] << 1) | 1) if s.model[vs[i]] == 1
                          else (vs[i] << 1) for i in range(len(unk))])
    return None, None, None


def solve_distance(grid, w, h, total, max_rounds=80, budget=20.0,
                   total_budget=None, per_cell=6.0):
    """距离标记参考路径，返回 (必然雷, 必然安全)。

    没有已知安全格时，_build 会省略安全区连通性以保留所有合法模型；
    此时结论仍可靠，但可能少于完整 [O] 模型的确定格。

    两阶段架构（这是性能的关键）：

      阶段一：CEGAR 快速找一个合法解。
              完整编码求首解太慢（8x8 开局 57 秒），CEGAR 4 秒就够。

      阶段二：用完整编码（距离标记）做逐格反证。
              本参考路径使用距离编码。默认 solve_cegar 则用
              有效连通割做反证：只有 SAT 明确返回 UNSAT 才证明无解，
              超时或迭代用尽绝不能当作 UNSAT。

              但有了阶段一的解做基准，精确编码验证起来很快
              （实测给完整赋值只需 0.3 秒），真正贵的只有
              「假设取反 -> 需要搜索证明无解」的那些格，
              所以对每格单独限时，超时就跳过（推不出，但不推错）。
    """
    if total_budget is None:
        total_budget = budget * 3
    deadline = time.time() + total_budget

    unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    if not unk:
        return set(), set()

    # 阶段一：CEGAR 找一个近似解，只用来**预设相位**。
    #
    # 注意：绝不能把它当假设（guide）传给 solve()。之前这么干过，
    # 等于把「这个解成立」当前提，之后反证其它取值会立刻 UNSAT，
    # 于是每格都被误判成「唯一确定」，8x8 一次错 20 格。
    #
    # 正确用法是预设相位：只影响 CDCL 第一次分支时优先试哪个值，
    # 不构成任何约束，正确性完全不受影响。
    # 效果是让精确编码不必从零搜索（8x8 开局首解从 57 秒降下来）。
    mine0 = _cegar_find(
        grid, w, h, total,
        deadline=min(time.time() + max(budget, 10), deadline))[0]
    # CEGAR 只是「加速找解」，不是必需步骤。
    # 它靠逐个阻塞违规模型前进，中局时违规模型可能极多，
    # 迭代上限内找不到合法解就会返回 None（实测 5x5 中局常见）。
    # 这时不能直接放弃 —— 精确编码本身往往能解出来。
    # 只有精确编码也失败，才真的推不动。

    # 阶段二：精确编码 + 逐格反证
    built = _build(grid, w, h, total)
    if built is None:
        return set(), set()
    s, unk, vs, idx = built

    # 用 CEGAR 解预设相位
    if mine0 is not None:
        for i, c in enumerate(unk):
            s.set_phase(vs[i], 1 if c in mine0 else 0)

    all_m, all_s = set(), set()

    clue_cells = [(x, y) for y in range(h) for x in range(w)
                  if grid[y][x].isdigit()]

    def score(c):
        if not clue_cells:
            return 99
        return min(max(abs(c[0] - q[0]), abs(c[1] - q[1])) for q in clue_cells)

    # 排序策略：与线索八邻相接的格子优先（score=1），依此类推。
    #
    # 实测证据：8x8 开局里唯一能推出的 (2,1) 正好挨着线索 (1,1)。
    # 离线索近的格子受约束最多，最可能有结论；
    # 远处格子信息量太少，验证它们纯属烧预算。
    pending = sorted(range(len(unk)), key=lambda i: score(unk[i]))

    # 每轮只验证「受约束最多」的那批格子。
    #
    # 依据：8x8 开局 56 个未知格里，真正能推出结论的只有挨着线索的那一个。
    # 把 56 格全验一遍要 100+ 秒，而其中绝大多数注定推不出。
    # 优先验 score 最小的一批（与线索八邻相接），
    # 一旦这批出不来结论，更远的格子更不可能 —— 直接收工。
    if pending:
        best = score(unk[pending[0]])
        pending = [i for i in pending if score(unk[i]) <= best + 1]

    # 引导只放「已经确定」的格子，绝不能把 CEGAR 的完整解当假设塞进来。
    #
    # 踩过的坑：把 CEGAR 找到的完整解当 guide 传进 solve()，
    # 等于把「这个解成立」当成前提。之后反证某格时，
    # 该假设与 guide 冲突会立刻 UNSAT —— 但那是 guide 造成的，
    # 不是真的无解，于是把每格都误判成「唯一确定」。
    # 实测 8x8 一次误判 20 格。
    guide = []

    r = s.solve(deadline=deadline)
    if r is not True:
        return set(), set()

    base = [1 if s.model[vs[i]] == 1 else 0 for i in range(len(unk))]

    for i in pending:
        if time.time() > deadline:
            break
        cell = unk[i]

        # 只检查与基准解相反的取值。基准解本身已经证明可满足，
        # guide 里新增的固定值也都来自该解；再次查询基准取值是冗余的。
        # 反向取值 UNSAT 才能证明原值唯一；SAT 或超时都不作结论。
        alt = 1 - base[i]
        sub = min(time.time() + per_cell, deadline)
        lit = (vs[i] << 1) if alt == 1 else ((vs[i] << 1) | 1)
        r2 = s.solve(guide + [lit], deadline=sub)
        if r2 is False:
            val = base[i]
            if val == 1:
                all_m.add(cell)
            else:
                all_s.add(cell)
            guide = guide + [(vs[i] << 1) if val == 1 else ((vs[i] << 1) | 1)]
    return all_m, all_s


# ---------------------------------------------------------------- 默认增量连通割反证

def _cegar_query(sat, grid, w, h, unk, vs, idx, flags, assumptions,
                 deadline, cut_cache, max_iter=6000,
                 use_model_separator=True):
    """在可复用的局部 SAT 上查询一个合法完整模型。

    返回 (True, unknown_mines)、(False, None) 或 (None, None)。
    True 必须通过完整 [O] 校验；False 只来自 SAT.solve 的 UNSAT；
    超时或迭代用尽均为 None。连接割和完整违规模型阻塞都不排除任何
    合法模型，所以在这些有效约束上证明 UNSAT 也能证明真实问题无解。
    """
    for _ in range(max_iter):
        if time.time() >= deadline:
            return None, None
        result = sat.solve(assumptions, deadline=deadline)
        if result is False:
            return False, None
        if result is not True:
            return None, None
        if time.time() >= deadline:
            return None, None
        mine = {unk[i] for i, variable in enumerate(vs)
                if sat.model[variable] == 1}
        if violates(mine | flags, w, h) is None:
            return True, mine

        added = False
        cuts = _cegar_connectivity_cuts(mine, grid, w, h, unk, vs, idx)
        if use_model_separator and w == h and w in (6, 7, 8):
            cuts.extend(_cegar_model_separator_cuts(
                mine, grid, w, h, unk, vs, idx))
        for clause in cuts:
            key = frozenset(clause)
            if key not in cut_cache:
                cut_cache.add(key)
                sat.add_clause(clause)
                added = True
        if not added:
            # 没有已知安全根时，不能随意选未知格作为根。阻塞刚刚检查
            # 为非法的完整赋值始终有效，也保证已有割重复时仍能前进。
            block = [(variable << 1) | int(cell in mine)
                     for cell, variable in zip(unk, vs)]
            cut_cache.add(frozenset(block))
            sat.add_clause(block)
    return None, None


def solve_cegar(grid, w, h, total, max_rounds=80, budget=20.0,
                total_budget=None, per_cell=6.0,
                use_model_separator=True):
    """使用增量局部 SAT 和有效连通割返回 (必然雷, 必然安全)。

    一个合法基准模型证明了每格的基准取值可行；逐格只查询反向取值。
    只有反向查询明确 UNSAT 才作确定推断。每次找到合法反例时，它与
    基准不同的所有格同时被证明不确定，无需再逐一查询。反证查询产生
    的连通割全局有效，可在后续查询中共享；guide 仅含已经证明的结论。
    一轮没有进展时，最多做 max(1, max_rounds) 轮，时间片逐轮加倍，
    只重试尚未知的格，始终受全局预算约束；有进展则优先返回确定格。
    """
    if total_budget is None:
        total_budget = budget * 3
    deadline = time.time() + total_budget
    unk = [(x, y) for y in range(h) for x in range(w)
           if grid[y][x] == "#"]
    if not unk or time.time() >= deadline:
        return set(), set()
    idx = {cell: i for i, cell in enumerate(unk)}
    sat = SAT()
    vs = [sat.new_var() for _ in unk]
    if _base_local(sat, grid, w, h, total, unk, idx, vs) is None:
        return set(), set()
    flags = {(x, y) for y in range(h) for x in range(w)
             if grid[y][x] == "F"}
    local_cuts = (_cegar_local_connectivity_cuts(grid, w, h, unk, vs, idx)
                  if w < 8 or h < 8 else [])
    cut_cache = {frozenset(clause) for clause in local_cuts}
    if any(not sat.add_clause(clause) for clause in local_cuts):
        return set(), set()
    if w == h and w == 8:
        for clause in _cegar_separator_cuts(grid, w, h, unk, vs, idx):
            key = frozenset(clause)
            if key not in cut_cache:
                cut_cache.add(key)
                sat.add_clause(clause)
    base_deadline = min(time.time() + max(budget, 10.0), deadline)
    result, base_mines = _cegar_query(
        sat, grid, w, h, unk, vs, idx, flags, (), base_deadline, cut_cache,
        use_model_separator=use_model_separator)
    if result is not True:
        return set(), set()
    base = [cell in base_mines for cell in unk]

    clues = [(x, y) for y in range(h) for x in range(w)
             if grid[y][x].isdigit()]

    def score(cell):
        return min((max(abs(cell[0] - clue[0]), abs(cell[1] - clue[1]))
                    for clue in clues), default=99)

    pending = sorted(range(len(unk)), key=lambda i: score(unk[i]))
    not_forced = set()
    guide = []
    all_m, all_s = set(), set()
    time_slice = per_cell
    for _ in range(max(1, max_rounds)):
        unresolved = []
        for i in pending:
            if time.time() >= deadline:
                break
            if i in not_forced:
                continue
            # base=True 时反向是负字面量，base=False 时反向是正字面量。
            opposite = (vs[i] << 1) | int(base[i])
            sub_deadline = min(time.time() + time_slice, deadline)
            result, counterexample = _cegar_query(
                sat, grid, w, h, unk, vs, idx, flags, guide + [opposite],
                sub_deadline, cut_cache,
                use_model_separator=use_model_separator)
            if result is False:
                (all_m if base[i] else all_s).add(unk[i])
                guide.append(opposite ^ 1)
            elif result is True:
                not_forced.update(j for j, cell in enumerate(unk)
                                  if (cell in counterexample) != base[j])
            else:
                unresolved.append(i)
        # 已有确定格就先返回进展，让新线索简化下一次求解；只有完全
        # 没推进时，才把剩余预算用于重试未知查询，逐轮加倍时间片。
        if all_m or all_s or not unresolved or time.time() >= deadline:
            break
        pending = unresolved
        time_slice *= 2
    return all_m, all_s


def solve(grid, w, h, total, max_rounds=80, budget=20.0, total_budget=None,
          per_cell=6.0):
    """默认使用增量连通割；中尺寸无进展时用距离编码补查。"""
    if total_budget is None:
        total_budget = budget * 3
    started = time.time()

    # 6x6/7x7 先给旧 CEGAR 一个短时间片，保留它在容易局面上的低开销。
    # 如果没有立即推出动作，切到动态顶点分隔割；它能快速处理旧路径
    # 会长时间搜索的断连候选。最后把剩余预算给精确距离编码。
    # 三阶段共用同一截止时间，且只返回明确证明的动作。
    if w == h and w in (6, 7):
        deadline = started + total_budget
        primary_budget = min(3.0, total_budget * 0.15)
        mines, safe = solve_cegar(
            grid, w, h, total, max_rounds=max_rounds, budget=budget,
            total_budget=primary_budget, per_cell=per_cell,
            use_model_separator=False)
        if mines or safe:
            return mines, safe
        remaining = deadline - time.time()
        if remaining <= 0:
            return set(), set()
        model_budget = min(20.0, remaining)
        mines, safe = solve_cegar(
            grid, w, h, total, max_rounds=max_rounds, budget=budget,
            total_budget=model_budget, per_cell=per_cell,
            use_model_separator=True)
        if mines or safe:
            return mines, safe
        remaining = deadline - time.time()
        if remaining <= 0:
            return set(), set()
        return solve_distance(
            grid, w, h, total, max_rounds=max_rounds,
            budget=min(budget, remaining), total_budget=remaining,
            per_cell=per_cell)

    return solve_cegar(grid, w, h, total, max_rounds=max_rounds, budget=budget,
                       total_budget=total_budget, per_cell=per_cell)
