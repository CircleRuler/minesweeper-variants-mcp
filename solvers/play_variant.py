"""支持 [Q] 变体（每个 2x2 至少一个雷）的推理器。

推理手段：
  1. 数字单格约束
  2. 2x2 约束：每块至少 1 雷 -> 若某块只剩 1 未知格，它必是雷
                 若某块已有 >=1 雷，该块其它格不因此确定（只剪枝）
  3. 连通簇回溯穷举（同时施加 2x2 约束）
  4. 全局剩余雷数
"""

import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)                       # tsolve 与本文件同目录
sys.path.insert(0, os.path.join(_HERE, "..", "mcp"))   # launcher

from launcher import launch, bridge_cmd
import tsolve

GAME = r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants"
LIMIT = 20


def parse_view(text):
    pid, w, h, rows = None, 0, 0, []
    for ln in text.splitlines():
        if ln.startswith("id="):
            pid = ln[3:].strip()
        elif ln.startswith("size="):
            w, h = map(int, ln[5:].split("x"))
        elif ln.startswith("legend"):
            break
        elif pid and w and len(ln) == w:
            rows.append(list(ln))
    return pid, w, h, rows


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


def is_no_triple(text):
    """判断是不是 [T] 无三连（排除 [T'] 必三连，两者的约束方向相反）。"""
    if "[T']" in text or "必三连" in text:
        return False
    return "[T]" in text or "无三连" in text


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
    print(f"规则判定 no_square={no_square} no_triple={no_triple}", flush=True)
    for ln in rules.splitlines():
        if ln.startswith("["):
            print("   ", ln, flush=True)

    pid, w, h, grid = parse_view(bridge_cmd("view"))
    total = int(pid.rsplit("-", 2)[1]) if pid and pid.count("-") >= 2 else 0
    print(f"\n关卡 {pid}  {w}x{h}  雷数 {total}", flush=True)
    show(grid, "开局")

    revealed = flagged = guesses = 0
    prev = None
    for step in range(400):
        pid, w, h, grid = parse_view(bridge_cmd("view"))
        sig = "".join("".join(r) for r in grid)
        if "#" not in sig:
            print("\n✅ 通关", flush=True)
            break
        if sig == prev:
            print(f"[{step}] 无进展", flush=True)
            break
        prev = sig

        if no_triple:
            mine, safe = tsolve.solve(grid, w, h, total)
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
