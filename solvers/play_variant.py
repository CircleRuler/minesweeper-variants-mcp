"""支持 [Q]、[T]、[D]、[B]、[M]、[L]、[N]、[X]、[P]、[E] 等扫雷变体的自动推理器。

[T]、纯 [Q]、纯 [D]、纯 [B]、纯 [M][@c]、纯 [L]、纯 [N][@c]、纯 [X]、纯 [P] 和纯 [E] 使用独立求解器；
复合规则只启用已逐题验证的 [D][X] 和 [Q][T]，其余组合保守停止。
"""

import os
import re
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)                       # tsolve 与本文件同目录
sys.path.insert(0, os.path.join(_HERE, "..", "mcp"))   # launcher

from launcher import launch, bridge_cmd
import tsolve
import vsolve
import wsolve
import qsolve
import dsolve
import bsolve
import msolve
import lsolve
import nsolve
import xsolve
import psolve
import esolve
import osolve
import ahksolve
import prime_solvers
import wprimesolve
import xprimesolve
import rainbowsolve
import csolve9
import ssolve
import pairsolve

GAME = r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants"
LIMIT = 20


def parse_view_details(text):
    pid, w, h, rows = None, 0, 0, []
    details = []
    clue_rules = {}
    past_legend = False
    for ln in text.splitlines():
        if ln.startswith("id="):
            pid = ln[3:].strip()
        elif ln.startswith("size="):
            w, h = map(int, ln[5:].split("x"))
        elif ln.startswith("legend"):
            if not (supports_weighted_solver(pid) or supports_cave_solver(pid)
                    or supports_new_solver(pid) or supports_rainbow_solver(pid)
                    or supports_v_solver(pid) or supports_ring_solver(pid)
                    or supports_snake_solver(pid)):
                break
            past_legend = True
        elif past_legend and ln.startswith("clue "):
            # 多位、带符号和数墙线索在桥接详情中。
            match = re.fullmatch(r"clue (-?[0-9]+),(-?[0-9]+)=(.*)", ln)
            if match:
                x, y = map(int, match.group(1, 2))
                value = match.group(3).strip()
                details.append((x, y, value))
        elif past_legend and ln.startswith("clue-rule "):
            match = re.fullmatch(r"clue-rule (-?[0-9]+),(-?[0-9]+)=(.+?)(?:;code=([A-Z]))?", ln)
            if match:
                x, y = map(int, match.group(1, 2))
                tag = match.group(3).strip()
                code = match.group(4)
                clue_rules[(x, y)] = (tag, code) if code else tag
        elif not past_legend and pid and w and len(ln) == w:
            rows.append(list(ln))
    for x, y, value in details:
        if 0 <= y < min(h, len(rows)) and 0 <= x < min(w, len(rows[y])):
            marker = rows[y][x]
            valid_scalar = bool(re.fullmatch(r"-?[0-9]+", value))
            valid_m_scalar = bool(re.fullmatch(r"[0-9]+", value))
            valid_ring = marker in ("R", "S", "T") and bool(
                re.fullmatch(r"[0-9]+(?:[ |][0-9]+)*", value))
            if marker == "?" and valid_scalar:
                rows[y][x] = value
            elif marker == "M" and valid_m_scalar:
                rows[y][x] = value
            elif marker in ("R", "S", "T") and valid_ring:
                rows[y][x] = value
    values = {}
    for x, y, value in details:
        values[(x, y)] = value
    return pid, w, h, rows, clue_rules, values


def parse_view(text):
    return parse_view_details(text)[:4]


def show(grid, title=""):
    print(f"  {title}", flush=True)
    for r in grid:
        print("    " + "".join(r), flush=True)


def nb(x, y, w, h):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                yield nx, ny


def parse_rules(text):
    """从 rules 文本判断是否有 2x2 约束。

    [T]（无三连）走独立求解器 tsolve，不走这里的 2x2 逻辑。
    """
    return "无方" in text or "2x2" in text.replace(" ", "")


# Enable only after a complete, independently checked corpus replay.
VERIFIED_PAIRS = frozenset(("[D][X]", "[Q][T]", "[Q][X]", "[T][X]"))


def verified_pair(puzzle_id, w, h):
    match = re.fullmatch(r"((?:\[[A-Z]\]){2})([5-8])x([5-8])-[0-9]+-[0-9]+", puzzle_id or "")
    if (match and match[1] in VERIFIED_PAIRS
            and int(match[2]) == w == h == int(match[3])):
        return match[1]
    return None


def has_multiple_rules(puzzle_id):
    return len([tag for tag in re.findall(r"\[([^\]]+)\]", puzzle_id or "")
                if not tag.startswith("@")]) >= 2


def supports_square_solver(puzzle_id):
    """Only exact standalone [Q] puzzles use qsolve.

    Composite rules are deliberately excluded here; they keep the existing
    conservative dispatch path.
    """
    return bool(puzzle_id and re.fullmatch(
        r"\[Q\]\d+x\d+-\d+-[0-9A-Za-z]+", puzzle_id))


def is_no_triple(text):
    """判断是不是 [T] 无三连（排除 [T'] 必三连，两者的约束方向相反）。"""
    if "[T']" in text or "必三连" in text:
        return False
    return "[T]" in text or "无三连" in text


def is_domino_variant(text):
    """判断是否包含 [D] 的「每颗雷恰有一个四邻雷」规则。"""
    return "[D]" in text


def supports_domino_solver(puzzle_id):
    """当前求解器只覆盖纯 [D]，复合线索规则先不自动推断。"""
    return bool(puzzle_id and re.match(r"^\[D\]\d+x\d+-", puzzle_id))


def is_balanced_variant(text):
    """判断是否包含 [B] 行列均衡规则，排除不同规则 [B']。"""
    return "[B]" in text


def supports_balanced_solver(puzzle_id):
    """当前 B 求解器只覆盖纯 [B]，复合线索规则先不自动推断。"""
    return bool(puzzle_id and re.match(r"^\[B\]\d+x\d+-", puzzle_id))


def is_weighted_variant(text):
    """判断是否包含 [M] 的按邻雷颜色加权线索规则，排除 [M']。"""
    return "[M]" in text


def supports_weighted_solver(puzzle_id):
    """仅覆盖明确采用棋盘着色的纯 [M][@c]，不猜测其它颜色或组合。"""
    return bool(puzzle_id and re.fullmatch(r"\[M\]\[@c\]\d+x\d+-\d+-\d+", puzzle_id))


def is_liar_variant(text):
    """判断是否包含 [L] 偏差一线索规则，不把 [L'] 当作 [L]。"""
    return "[L]" in text


def supports_liar_solver(puzzle_id):
    """仅支持纯 [L] 的普通八邻域偏差一线索。"""
    return bool(puzzle_id and re.fullmatch(r"\[L\][0-9]+x[0-9]+-[0-9]+-[0-9]+", puzzle_id))


def is_negative_variant(text):
    """Detect [N] signed checkerboard clues, excluding [N'] by exact token."""
    return "[N]" in text


def supports_negative_solver(puzzle_id):
    """Only the standalone chessboard-colored [N][@c] format is supported."""
    return bool(puzzle_id and re.fullmatch(r"\[N\]\[@c\]\d+x\d+-\d+-\d+", puzzle_id))


def is_cross_variant(text):
    """Detect the large-cross [X] clue rule while excluding [X']."""
    return bool(re.search(r"\[X\](?!')", text))


def supports_cross_solver(puzzle_id):
    """Only exact standalone [X] puzzles are supported."""
    return bool(puzzle_id and re.fullmatch(r"\[X\]\d+x\d+-\d+-\d+", puzzle_id))


def is_tapa_count_variant(text):
    """Detect [P] clues, which count contiguous mine groups around a clue."""
    return "[P]" in text


def supports_tapa_count_solver(puzzle_id):
    """Only standalone [P] puzzles have supported ring-group clues."""
    return bool(puzzle_id and re.fullmatch(r"\[P\]\d+x\d+-\d+-\d+", puzzle_id))


def is_cave_variant(text):
    """Detect the [E] cave rule while leaving [E'] as a separate variant."""
    return bool(re.search(r"\[E\](?!')", text))


def is_cave2_variant(text):
    """Detect [E'], which has a different rule and no supported solver."""
    return "[E']" in text


def supports_cave_solver(puzzle_id):
    """Only standalone [E] puzzles use the cave-ray solver."""
    return bool(puzzle_id and re.fullmatch(r"\[E\]\d+x\d+-\d+-\d+", puzzle_id))


def _pure_prime_id(puzzle_id, tag):
    return bool(puzzle_id and re.fullmatch(
        re.escape(tag) + r"\d+x\d+-\d+-[0-9A-Za-z]+", puzzle_id))


def supports_new_solver(puzzle_id):
    return any(_pure_prime_id(puzzle_id, tag) for tag in
               ("[A]", "[D']", "[E']", "[H]", "[K]", "[T']", "[W']", "[X']"))


def supports_ahk_solver(puzzle_id):
    return any(_pure_prime_id(puzzle_id, tag) for tag in ("[A]", "[H]", "[K]"))


def supports_prime_solver(puzzle_id):
    return any(_pure_prime_id(puzzle_id, tag) for tag in ("[D']", "[E']", "[T']"))


def supports_ring_prime_solver(puzzle_id):
    return any(_pure_prime_id(puzzle_id, tag) for tag in ("[W']", "[X']"))


def supports_rainbow_solver(puzzle_id):
    return bool(puzzle_id and re.fullmatch(
        r"(?:\[#\]|\[#'\])\[@c\]\d+x\d+-\d+-[0-9A-Za-z]+", puzzle_id))


def supports_o_solver(puzzle_id):
    return _pure_prime_id(puzzle_id, "[O]")


def supports_c_solver(puzzle_id):
    """Only standalone [C] puzzles use the eight-connected mine solver."""
    return bool(puzzle_id and re.fullmatch(r"\[C\]\d+x\d+-\d+-\d+", puzzle_id))


def supports_v_solver(puzzle_id):
    """Only standalone [V] puzzles use the ordinary clue solver."""
    return bool(puzzle_id and re.fullmatch(r"\[V\]\d+x\d+-\d+-\d+", puzzle_id))


def supports_ring_solver(puzzle_id):
    """Only standalone [W] puzzles use the Tapa clue solver.

    [S] is the separate snake variant; S clue markers belong to [P].
    [W'] is handled by its own longest-ring solver.
    """
    return bool(puzzle_id and re.fullmatch(r"\[W\]\d+x\d+-\d+-\d+", puzzle_id))


def supports_snake_solver(puzzle_id):
    """Only standalone [S] puzzles use the snake path solver."""
    return bool(puzzle_id and re.fullmatch(r"\[S\]\d+x\d+-\d+-\d+", puzzle_id))


def block2x2(board_size):
    """所有 2x2 块的格子列表。"""
    w, h = board_size
    out = []
    for y in range(h - 1):
        for x in range(w - 1):
            out.append([(x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1)])
    return out


def deduce(grid, w, h, total, no_square):
    """综合推理。

    [Q] 变体的关键是：36 个 2x2 约束会让整个棋盘连成一个巨大连通分量，
    所以不能像普通扫雷那样按「连通簇」切分。改成：
      A) 数字约束单独聚簇（局部，通常很小）
      B) 2x2 约束单独做「块级」推理（局部，每块 4 格）
      C) 全局剩余雷数
    """
    mine, safe = set(), set()

    # ---------- A) 数字约束 ----------
    cons = []
    for y in range(h):
        for x in range(w):
            c = grid[y][x]
            if not c.isdigit():
                continue
            n = int(c)
            unk, flg = [], 0
            for a, b in nb(x, y, w, h):
                cc = grid[b][a]
                if cc == "#":
                    unk.append((a, b))
                elif cc == "F":
                    flg += 1
            need = n - flg
            if unk and need >= 0:
                cons.append((frozenset(unk), ("exact", need)))
                if need == 0:
                    safe |= set(unk)
                elif need == len(unk):
                    mine |= set(unk)

    # 数字约束聚簇（不含 2x2，规模通常很小）
    if cons:
        m2, s2 = cluster_solve(cons)
        mine |= m2
        safe |= s2

    # ---------- B) 2x2 块级推理 ----------
    if no_square:
        for blk in block2x2((w, h)):
            unk = [c for c in blk if grid[c[1]][c[0]] == "#"]
            known = sum(1 for c in blk if grid[c[1]][c[0]] == "F")
            if known >= 1:
                continue          # 该块已满足
            if len(unk) == 1:
                mine.add(unk[0])  # 只剩一格，必须是雷
            # 若一块里除了某格全是已知非雷也不成立（省略，交由穷举）

        # 用相邻块做联合推理（2x2 窗口平移）
        m3, s3 = block_pair_solve(grid, w, h)
        mine |= m3
        safe |= s3

    # ---------- C) 全局雷数 ----------
    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    unk_all = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    remain = total - flags
    if unk_all:
        if remain == 0:
            safe |= set(unk_all)
        elif remain == len(unk_all):
            mine |= set(unk_all)

    return mine - safe, safe - mine


def block_pair_solve(grid, w, h, radius=2):
    """对每个 2x2 块与其邻域做小规模穷举，得到该邻域内的必然结论。

    邻域半径 2 => 5x5 区域（最多 25 格）。未知格太多时自动缩小半径，
    保证枚举规模可控。
    """
    mine, safe = set(), set()
    for by in range(h - 1):
        for bx in range(w - 1):
            for r in (radius, 1, 0):
                x0 = max(0, bx - r)
                y0 = max(0, by - r)
                x1 = min(w, bx + 1 + r)
                y1 = min(h, by + 1 + r)
                cells = [(x, y) for y in range(y0, y1) for x in range(x0, x1)]
                unk = [c for c in cells if grid[c[1]][c[0]] == "#"]
                if not unk:
                    break
                if len(unk) > 18:
                    continue          # 太大，缩小半径重试
                blocks = []
                for yy in range(y0, y1 - 1):
                    for xx in range(x0, x1 - 1):
                        blk = [(xx, yy), (xx + 1, yy), (xx, yy + 1), (xx + 1, yy + 1)]
                        if any(c[1] >= h or c[0] >= w for c in blk):
                            continue
                        known = sum(1 for c in blk if grid[c[1]][c[0]] == "F")
                        if known >= 1:
                            continue
                        blocks.append(blk)
                if not blocks:
                    break

                in_region = set(cells)
                numc = []
                for y in range(y0, y1):
                    for x in range(x0, x1):
                        c = grid[y][x]
                        if not c.isdigit():
                            continue
                        n = int(c)
                        nu = [p for p in nb(x, y, w, h) if grid[p[1]][p[0]] == "#"]
                        nf = sum(1 for p in nb(x, y, w, h) if grid[p[1]][p[0]] == "F")
                        if not nu:
                            continue
                        if any(p not in in_region for p in nu):
                            continue
                        numc.append((nu, n - nf))

                m, s = enum_region(unk, blocks, numc)
                mine |= m
                safe |= s
                break
    return mine, safe


def enum_region(unk, blocks, numc, cap=100000):
    """枚举邻域内未知格的雷分布，返回必然雷/必然安全。"""
    n = len(unk)
    if n == 0:
        return set(), set()
    idx = {c: i for i, c in enumerate(unk)}

    bmask = []
    for blk in blocks:
        m = 0
        for c in blk:
            if c in idx:
                m |= 1 << idx[c]
        bmask.append(m)
    nmask = []
    for nu, need in numc:
        m = 0
        for c in nu:
            if c in idx:
                m |= 1 << idx[c]
        nmask.append((m, need))

    always, never, found = (1 << n) - 1, (1 << n) - 1, 0
    full = (1 << n) - 1
    for bits in range(1 << n):
        ok = True
        for m in bmask:
            if (bits & m) == 0:
                ok = False
                break
        if ok:
            for m, need in nmask:
                if bin(bits & m).count("1") != need:
                    ok = False
                    break
        if not ok:
            continue
        found += 1
        always &= bits
        never &= bits ^ full
        if found > cap:
            return set(), set()
    if found == 0:
        return set(), set()
    return ({unk[i] for i in range(n) if always & (1 << i)},
            {unk[i] for i in range(n) if never & (1 << i)})


def cluster_solve(cons):
    """只对数字约束聚簇求解。"""
    cells_of = [set(c[0]) for c in cons]
    used = [False] * len(cons)
    mine, safe = set(), set()
    for i in range(len(cons)):
        if used[i]:
            continue
        cells = set(cells_of[i])
        grp = [cons[i]]
        used[i] = True
        ch = True
        while ch:
            ch = False
            for j in range(len(cons)):
                if used[j]:
                    continue
                if cells & cells_of[j]:
                    cells |= cells_of[j]
                    grp.append(cons[j])
                    used[j] = True
                    ch = True
        m, s = solve_one_cluster(sorted(cells), grp)
        mine |= m
        safe |= s
    return mine, safe


def solve_one_cluster(cells, grp, cap=300000):
    n = len(cells)
    if n == 0 or n > LIMIT:
        return set(), set()

    idx = {c: i for i, c in enumerate(cells)}
    masks = []
    for cs, spec in grp:
        m = 0
        for c in cs:
            m |= 1 << idx[c]
        masks.append((m, spec))

    by = [[] for _ in range(n)]
    for mi, (m, spec) in enumerate(masks):
        for i in range(n):
            if m & (1 << i):
                by[i].append(mi)

    order = sorted(range(n), key=lambda i: -len(by[i]))
    full = (1 << n) - 1
    always, never, found = [full], [full], [0]

    cnt = [0] * len(masks)
    asg = [0] * len(masks)

    def ok_partial(mi):
        m, spec = masks[mi]
        total_cells = bin(m).count("1")
        left = total_cells - asg[mi]
        c = cnt[mi]
        if spec[0] == "exact":
            return c <= spec[1] and c + left >= spec[1]
        else:  # min
            return c + left >= spec[1]

    def dfs(k, bits):
        if found[0] > cap:
            return
        if k == n:
            always[0] &= bits
            never[0] &= bits ^ full
            found[0] += 1
            return
        ci = order[k]
        bit = 1 << ci
        for val in (0, 1):
            good = True
            t = []
            for mi in by[ci]:
                cnt[mi] += val
                asg[mi] += 1
                t.append(mi)
                if not ok_partial(mi):
                    good = False
                    break
            if good:
                dfs(k + 1, bits | (bit if val else 0))
            for mi in t:
                cnt[mi] -= val
                asg[mi] -= 1
            if found[0] > cap:
                return

    dfs(0, 0)
    if found[0] == 0:
        return set(), set()
    m = {cells[i] for i in range(n) if always[0] & (1 << i)}
    s = {cells[i] for i in range(n) if never[0] & (1 << i)}
    return m, s


def play(setname):
    p, n, ok = launch(GAME)
    print(f"桥接就绪={ok}", flush=True)

    # 等菜单把 LevelSets 建好（刚启动时是空的）
    for _ in range(40):
        time.sleep(0.4)
        sets = bridge_cmd("sets")
        if "count=0" not in sets:
            break
    cnt = [l for l in sets.splitlines() if l.startswith("count")]
    print("LevelSets:", cnt, flush=True)

    out = bridge_cmd(f"forceset {setname}")
    print(out.strip(), flush=True)
    time.sleep(1.0)

    rules = bridge_cmd("rules")
    no_square = parse_rules(rules)
    no_triple = is_no_triple(rules)
    domino = is_domino_variant(rules)
    balanced = is_balanced_variant(rules)
    weighted = is_weighted_variant(rules)
    liar = is_liar_variant(rules)
    negative = is_negative_variant(rules)
    cross = is_cross_variant(rules)
    tapa_count = is_tapa_count_variant(rules)
    cave = is_cave_variant(rules)
    cave2 = is_cave2_variant(rules)
    for ln in rules.splitlines():
        if ln.startswith("["):
            print("   ", ln, flush=True)

    pid, w, h, grid, clue_rules, clue_values = parse_view_details(bridge_cmd("view"))
    total = int(pid.rsplit("-", 2)[1]) if pid and pid.count("-") >= 2 else 0
    initial_pid = pid
    pair = verified_pair(pid, w, h)
    domino_supported = supports_domino_solver(pid)
    balanced = balanced or is_balanced_variant(pid or "")
    balanced_supported = supports_balanced_solver(pid)
    weighted = weighted or is_weighted_variant(pid or "")
    weighted_supported = supports_weighted_solver(pid)
    liar = liar or is_liar_variant(pid or "")
    liar_supported = supports_liar_solver(pid)
    negative = negative or is_negative_variant(pid or "")
    negative_supported = supports_negative_solver(pid)
    cross = cross or is_cross_variant(pid or "")
    cross_supported = supports_cross_solver(pid)
    tapa_count = tapa_count or is_tapa_count_variant(pid or "")
    tapa_count_supported = supports_tapa_count_solver(pid)
    cave = cave or is_cave_variant(pid or "")
    cave2 = cave2 or is_cave2_variant(pid or "")
    cave_supported = supports_cave_solver(pid)
    c_supported = supports_c_solver(pid)
    new_supported = supports_new_solver(pid)
    rainbow_supported = supports_rainbow_solver(pid)
    v_supported = supports_v_solver(pid)
    ring_supported = supports_ring_solver(pid)
    snake_supported = supports_snake_solver(pid)
    print(f"规则判定 no_square={no_square} no_triple={no_triple} domino={domino} balanced={balanced} weighted={weighted} liar={liar} negative={negative} cross={cross} tapa_count={tapa_count} cave={cave} cave2={cave2} c={c_supported} v={v_supported} ring={ring_supported} snake={snake_supported} new={new_supported} rainbow={rainbow_supported}", flush=True)
    if (cave or cave2) and not cave_supported:
        print("当前 E 求解器只覆盖纯 [E]；含 [E] 或 [E'] 的其它关卡会保守停在无推断状态。", flush=True)
    if cross and not cross_supported and not pair:
        print("当前 X 求解器只覆盖纯 [X]；本局将保守停在无推断状态。", flush=True)
    if tapa_count and not tapa_count_supported:
        print("当前 P 求解器只覆盖纯 [P]；本局将保守停在无推断状态。", flush=True)
    if negative and not negative_supported:
        print("当前 N 求解器只覆盖纯 [N][@c]；本局将保守停在无推断状态。", flush=True)
    if liar and not liar_supported:
        print("当前 L 求解器只覆盖纯 [L]；本局将保守停在无推断状态。", flush=True)
    if weighted and not weighted_supported:
        print("当前 M 求解器只覆盖纯 [M][@c]；本局将保守停在无推断状态。", flush=True)
    if balanced and not balanced_supported:
        print("当前 B 求解器不覆盖复合规则线索；本局将保守停在无推断状态。", flush=True)
    if domino and not domino_supported and not pair:
        print("当前 D 求解器不覆盖复合规则线索；本局将保守停在无推断状态。", flush=True)
    print(f"\n关卡 {pid}  {w}x{h}  雷数 {total}", flush=True)
    show(grid, "开局")

    revealed = flagged = guesses = 0
    prev = None
    for step in range(400):
        pid, w, h, grid, clue_rules, clue_values = parse_view_details(bridge_cmd("view"))
        if pid != initial_pid:
            print("关卡已切换，本次推理停止。", flush=True)
            break
        sig = "".join("".join(r) for r in grid)
        if "#" not in sig:
            print("\n✅ 通关", flush=True)
            break
        if sig == prev:
            print(f"[{step}] 无进展", flush=True)
            break
        prev = sig

        if pair and verified_pair(pid, w, h) == pair:
            mine, safe, status = pairsolve.solve_detailed(grid, w, h, total, pair)
            if status != "complete":
                reason = {"no-backend": "缺少此组合所需的 Z3 推理组件",
                          "timeout": "本轮用时达到上限", "no-forced": "没有能确定的格子",
                          "inconsistent": "盘面与规则矛盾", "malformed": "盘面格式不受支持"}
                print(f"[{step}] {pair} 停止：{reason.get(status, status)}。不猜格。", flush=True)
                break
        elif has_multiple_rules(pid):
            print(f"[{step}] 未验证的规则组合或棋盘尺寸，本局不推断。", flush=True)
            break
        elif supports_o_solver(pid):
            mine, safe = osolve.solve(grid, w, h, total)
        elif rainbow_supported:
            mine, safe = rainbowsolve.solve(grid, w, h, total, clue_rules, clue_values)
        elif new_supported and supports_ahk_solver(pid):
            tag = re.match(r"^\[([^]]+)", pid).group(1)
            mine, safe = ahksolve.solve(grid, w, h, total, tag)
        elif new_supported and supports_prime_solver(pid):
            tag = re.match(r"^\[([^]]+\'?)\]", pid).group(1)
            mine, safe = prime_solvers.solve(grid, w, h, total, tag)
        elif new_supported and supports_ring_prime_solver(pid):
            tag = re.match(r"^\[([^]]+\'?)\]", pid).group(1)
            solver = wprimesolve if tag == "W'" else xprimesolve
            mine, safe = solver.solve(grid, w, h, total)
        elif c_supported:
            mine, safe = csolve9.solve(grid, w, h, total)
        elif v_supported:
            mine, safe = vsolve.solve(grid, w, h, total)
        elif snake_supported:
            mine, safe = ssolve.solve(grid, w, h, total)
        elif ring_supported:
            # The bridge keeps [W]/[S]/[R] clue values in the details section
            # while the one-character grid marker identifies the clue kind.
            ring_clues = {f"{x},{y}": value
                          for (x, y), value in clue_values.items()}
            mine, safe = wsolve.solve(grid, w, h, total, ring_clues)
        elif (cave or cave2) and not cave_supported:
            mine, safe = set(), set()
        elif tapa_count and not tapa_count_supported:
            mine, safe = set(), set()
        elif cross and not cross_supported:
            mine, safe = set(), set()
        elif negative and not negative_supported:
            mine, safe = set(), set()
        elif negative:
            mine, safe = nsolve.solve(grid, w, h, total)
        elif liar and not liar_supported:
            mine, safe = set(), set()
        elif weighted and not weighted_supported:
            mine, safe = set(), set()
        elif balanced and not balanced_supported:
            mine, safe = set(), set()
        elif domino and not domino_supported:
            mine, safe = set(), set()
        elif liar:
            mine, safe = lsolve.solve(grid, w, h, total)
        elif weighted:
            mine, safe = msolve.solve(grid, w, h, total)
        elif balanced:
            mine, safe = bsolve.solve(grid, w, h, total)
        elif supports_square_solver(pid):
            mine, safe = qsolve.solve(grid, w, h, total, True)
        elif no_triple:
            mine, safe = tsolve.solve(grid, w, h, total)
        elif domino:
            mine, safe = dsolve.solve(grid, w, h, total)
        elif cross:
            mine, safe = xsolve.solve(grid, w, h, total)
        elif tapa_count:
            mine, safe = psolve.solve(grid, w, h, total)
        elif cave:
            mine, safe = esolve.solve(grid, w, h, total)
        else:
            mine, safe = deduce(grid, w, h, total, no_square)
        safe = {c for c in safe if grid[c[1]][c[0]] == "#"}
        mine = {c for c in mine if grid[c[1]][c[0]] == "#"}

        if not safe and not mine:
            print(f"[{step}] 推不动", flush=True)
            show(grid, "卡住")
            break

        for (x, y) in sorted(mine):
            bridge_cmd(f"flag {x} {y}")
            flagged += 1

        died = None
        for (x, y) in sorted(safe):
            out2 = bridge_cmd(f"click {x} {y}")
            revealed += 1
            if "bomb" in out2.lower() or "died" in out2.lower():
                died = (x, y)
                break
        if died:
            # 踩雷后盘面已结束，必须停下（继续推理只会连锁报错）
            print(f"!! 推理错 {died} —— 本局作废", flush=True)
            break

        if step % 5 == 0:
            print(f"  [{step}] 翻{revealed} 旗{flagged}", flush=True)

    pid, w, h, grid = parse_view(bridge_cmd("view"))
    won = "#" not in "".join("".join(r) for r in grid)
    print(f"\n{'✅ 通关' if won else '未通关'}：翻{revealed} 旗{flagged}", flush=True)
    show(grid, "最终")
    return p


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "[Q]7x7"
    proc = play(target)
    proc.kill()
