"""不用 get_hint，按正常玩法打一局 [V]8x8。

正常玩法就是这个流程：
  1. 开局没有可推信息时，选一处猜（真人也会这么做）
  2. 之后凡是有确定信息，就用可靠推理推进
  3. 直到通关
踩雷就重开，这也是真人的玩法。
"""

import json
import os
import pathlib
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "mcp"))
sys.path.insert(0, str(REPO / "solvers"))
from launcher import launch, bridge_cmd

GAME = os.environ.get("AIBRIDGE_GAME_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants")
LIMIT = 16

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

def build_cons(grid, w, h):
    """收集约束。

    注意 Q（问号）是玩家的标记，内部状态仍等于未翻开；
    但游戏求解器在计算「未知格」时只把 '#' 当作未翻开。
    为与游戏一致，这里也只把 '#' 算作未知格，'Q' 视为已排除。
    """
    cons = []
    for y in range(h):
        for x in range(w):
            c = grid[y][x]
            if not c.isdigit():
                continue
            n = int(c)
            unk, flg = [], 0
            for nx, ny in nb(x, y, w, h):
                cc = grid[ny][nx]
                if cc == "#":
                    unk.append((nx, ny))
                elif cc == "F":
                    flg += 1
            need = n - flg
            if unk and 0 <= need <= len(unk):
                cons.append((frozenset(unk), need))
    return cons

def clusters(cons):
    out, used = [], [False] * len(cons)
    for i in range(len(cons)):
        if used[i]:
            continue
        cells = set(cons[i][0])
        grp = [cons[i]]
        used[i] = True
        changed = True
        while changed:
            changed = False
            for j in range(len(cons)):
                if used[j]:
                    continue
                if cells & set(cons[j][0]):
                    cells |= set(cons[j][0])
                    grp.append(cons[j])
                    used[j] = True
                    changed = True
        out.append((sorted(cells), grp))
    return out

def solve_cluster(cells, grp, cap=200000):
    """对一簇约束做带剪枝的回溯搜索，返回 (必雷, 必安全)。

    按格子的约束密度排序，逐个赋值并在每步检查所有已饱和约束，
    这样 20 格左右完全跑得动。
    """
    n = len(cells)
    if n == 0:
        return set(), set()

    idx = {c: i for i, c in enumerate(cells)}
    # 转成索引掩码
    masks = []
    for cs, need in grp:
        m = 0
        for c in cs:
            m |= 1 << idx[c]
        masks.append((m, need))

    # 每个格子参与的约束
    by_cell = [[] for _ in range(n)]
    for mi, (m, need) in enumerate(masks):
        for i in range(n):
            if m & (1 << i):
                by_cell[i].append(mi)

    # 按约束数量降序排列，优先处理受限多的
    order = sorted(range(n), key=lambda i: -len(by_cell[i]))
    pos = {cell_idx: k for k, cell_idx in enumerate(order)}

    always = [(1 << n) - 1]   # 所有解中都为雷（用容器避免 nonlocal 麻烦）
    never = [(1 << n) - 1]    # 所有解中都非雷
    found = [0]

    cnt = [0] * len(masks)          # 当前已赋雷数
    assigned = [0] * len(masks)     # 当前已赋值格数

    full = (1 << n) - 1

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
            ok = True
            touched = []
            for mi in by_cell[ci]:
                m, need = masks[mi]
                cnt[mi] += val
                assigned[mi] += 1
                touched.append(mi)
                remain_cells = bin(m).count("1") - assigned[mi]
                if cnt[mi] > need or cnt[mi] + remain_cells < need:
                    ok = False
                    break
            if ok:
                dfs(k + 1, bits | (bit if val else 0))
            for mi in touched:
                cnt[mi] -= val
                assigned[mi] -= 1
            if found[0] > cap:
                return

    dfs(0, 0)

    if found[0] == 0:
        return set(), set()

    must_mine = {cells[i] for i in range(n) if always[0] & (1 << i)}
    must_safe = {cells[i] for i in range(n) if never[0] & (1 << i)}
    return must_mine, must_safe

def deduce(grid, w, h, total):
    """综合推理：单格 + 簇穷举 + 全局雷数，结论合并（不是二选一）。

    关键：不能因为有单格结论就跳过穷举，否则会漏掉大量可推格。
    """
    cons = build_cons(grid, w, h)
    mine, safe = set(), set()

    # 1) 单格
    for cs, need in cons:
        if need == 0:
            safe |= cs
        elif need == len(cs):
            mine |= cs

    # 2) 簇穷举（始终执行，补充单格推不出的部分）
    for cells, grp in clusters(cons):
        am, nm = solve_cluster(cells, grp)
        mine |= am
        safe |= nm

    # 3) 全局雷数
    flags = sum(1 for y in range(h) for x in range(w) if grid[y][x] == "F")
    unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
    remain = total - flags
    if unk:
        if remain == 0:
            safe |= set(unk)
        elif remain == len(unk):
            mine |= set(unk)

    return mine, safe - mine

def pick_guess(grid, w, h):
    """猜一手：选未知格中，相邻已翻开格数最少的（尽量落在空白区）。"""
    best, bestscore = None, -1
    for y in range(h):
        for x in range(w):
            if grid[y][x] != "#":
                continue
            opened = 0
            for nx, ny in nb(x, y, w, h):
                if grid[ny][nx].isdigit() or grid[ny][nx] == "O":
                    opened += 1
            if opened == 0:
                return (x, y)
            if opened > bestscore:
                bestscore, best = opened, (x, y)
    return best

def play_once(attempt):
    bridge_cmd("play [V]8x8")
    time.sleep(2.0)
    bridge_cmd("reset")
    time.sleep(0.4)

    pid, w, h, grid = parse_view(bridge_cmd("view"))
    total = int(pid.rsplit("-", 2)[1]) if pid and pid.count("-") >= 2 else 26
    print(f"\n=== 第 {attempt} 次尝试：{pid} {w}x{h} 雷数 {total} ===", flush=True)
    show(grid, "初始")

    revealed = flagged = guesses = 0
    prev_sig = None
    for step in range(300):
        pid, w, h, grid = parse_view(bridge_cmd("view"))
        sig = "".join("".join(r) for r in grid)
        if "#" not in sig:
            return True, revealed, flagged, guesses, grid
        if sig == prev_sig:
            print(f"  [{step}] 棋盘没变化，停止", flush=True)
            break
        prev_sig = sig

        mine, safe = deduce(grid, w, h, total)

        # 只保留真正还未知的格子，避免重复点击已翻开的格
        safe = {(x, y) for (x, y) in safe if grid[y][x] == "#"}
        mine = {(x, y) for (x, y) in mine if grid[y][x] == "#"}
        # 已经插旗的不用再插
        mine = {(x, y) for (x, y) in mine if grid[y][x] != "F"}

        if not safe and not mine:
            g = pick_guess(grid, w, h)
            if g is None:
                break
            guesses += 1
            print(f"  [{step}] 无确定信息，猜测 {g}", flush=True)
            out = bridge_cmd(f"click {g[0]} {g[1]}")
            revealed += 1
            if "bomb" in out.lower() or "died" in out.lower():
                print(f"  猜测踩雷 {g}", flush=True)
                return False, revealed, flagged, guesses, grid
            time.sleep(0.15)
            continue

        for (x, y) in sorted(mine):
            bridge_cmd(f"flag {x} {y}")
            flagged += 1
        dead = False
        for (x, y) in sorted(safe):
            out = bridge_cmd(f"click {x} {y}")
            revealed += 1
            if "bomb" in out.lower() or "died" in out.lower():
                print(f"  !! 推理踩雷 ({x},{y})", flush=True)
                dead = True
                break
        if dead:
            return False, revealed, flagged, guesses, grid
        if step % 10 == 0:
            print(f"  [{step}] 翻{revealed} 旗{flagged}", flush=True)

    return False, revealed, flagged, guesses, grid

p, n, ok = launch(GAME)
print(f"桥接就绪={ok}", flush=True)

for attempt in range(1, 8):
    won, rv, fl, gu, grid = play_once(attempt)
    print(f"  结果：{'通关' if won else '失败'} 翻{rv} 旗{fl} 猜{gu}", flush=True)
    if won:
        show(grid, "最终棋盘")
        break

p.kill()
