"""打 [2H]6x6（2 代）。

流程：
  1. forceset 进关，轮询等 Solver 就绪
  2. 循环：hint 给出 safe/mines -> 插旗 + 翻格
  3. 全部翻开后调用 finish 结算
每步校验状态，丢失则报告而不是盲目继续。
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

from capture import shot

GAME = r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants 2"
LEVEL = "[2H]6x6"
W = 6
TOTAL_MINES = 14

def parse_view(text):
    pid, w, h, rows = None, 0, 0, []
    inb = False
    for ln in text.splitlines():
        s = ln.rstrip()
        if s.startswith("id="):
            pid = s[3:].strip(); inb = False
        elif s.startswith("size="):
            try:
                w, h = map(int, s[5:].split("x")); inb = True
            except Exception:
                pass
        elif s.startswith("legend"):
            inb = False
        elif inb and len(s) == w:
            rows.append(s)
    return pid, w, h, rows

def get_board(timeout=12.0):
    """轮询直到拿到完整棋盘。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        v = bridge_cmd("view")
        if "id=" in v and "ERR" not in v:
            pid, w, h, rows = parse_view(v)
            if rows and len(rows) == h:
                return pid, w, h, rows
        time.sleep(0.3)
    return None, 0, 0, []

def show(grid, title=""):
    print(f"  {title}", flush=True)
    for r in grid:
        print("    " + r, flush=True)

def parse_hint(h):
    safe, mines = [], []
    for ln in h.splitlines():
        if ln.startswith("safe="):
            safe = [x for x in ln[5:].split() if x]
        elif ln.startswith("mines="):
            mines = [x for x in ln[6:].split() if x]
    return safe, mines

p, n, ok = launch(GAME)
print(f"桥接就绪={ok}", flush=True)
for _ in range(30):
    time.sleep(0.4)
    if bridge_cmd("sets").splitlines()[0] != "count=0":
        break

print(bridge_cmd(f"forceset {LEVEL}").strip(), flush=True)
pid, w, h, grid = get_board()
if not grid:
    print("!! 进关失败")
    p.kill()
    raise SystemExit(1)

for ln in bridge_cmd("rules").splitlines():
    if ln.startswith("["):
        print("  规则:", ln, flush=True)

print(f"\n关卡 {pid}  {w}x{h}", flush=True)
show(grid, "开局")
time.sleep(1.0)
print("截图1:", shot(p.pid, str(REPO.parent / "game_data" / "shots" / "h6_01_start.png")), flush=True)

revealed = flagged = hints = 0
for step in range(300):
    pid, w, h, grid = get_board()
    if not grid:
        print(f"[{step}] 状态丢失，停止", flush=True)
        break

    flat = "".join(grid)
    if "#" not in flat:
        print(f"\n[{step}] 棋盘全部翻开", flush=True)
        break

    h1 = bridge_cmd("hint1")
    hints += 1
    safe, mines = parse_hint(h1)

    if not safe and not mines:
        remain = flat.count("#")
        # 玩家可见的兜底推理：已插旗数 == 总雷数 => 剩余格全是安全的
        flags_now = flat.count("F")
        if flags_now >= TOTAL_MINES and remain > 0:
            print(f"\n[{step}] hint 停手，但已插旗 {flags_now} == 总雷数 {TOTAL_MINES}", flush=True)
            print(f"        => 剩余 {remain} 格必定安全，直接翻开", flush=True)
            unk = [(x, y) for y, row in enumerate(grid) for x, ch in enumerate(row) if ch == "#"]
            boom = False
            for (x, y) in unk:
                out = bridge_cmd(f"click {x} {y}")
                revealed += 1
                if "bomb" in out.lower() or "died" in out.lower():
                    print(f"  !! ({x},{y}) 踩雷 —— 兜底推理有误", flush=True)
                    boom = True
                    break
            if boom:
                break
            continue

        print(f"\n[{step}] hint 推不动，剩 {remain} 格未翻开", flush=True)
        print(f"        hint1 原始: {h1.strip()[:120]}", flush=True)
        show(grid, "卡住局面")
        break

    acted = False
    if mines:
        x, y = mines[0].split(",")
        r = bridge_cmd(f"flag {x} {y}")
        if "ERR" not in r:
            flagged += 1
            acted = True
    if safe:
        x, y = safe[0].split(",")
        out = bridge_cmd(f"click {x} {y}")
        if "bomb" in out.lower() or "died" in out.lower():
            print(f"  !! [{step}] 踩雷 ({x},{y})", flush=True)
            break
        revealed += 1
        acted = True

    if not acted:
        print(f"[{step}] 操作失败", flush=True)
        break

    if step % 5 == 0:
        print(f"  [{step}] 翻{revealed} 旗{flagged} 提示{hints}", flush=True)

pid, w, h, grid = get_board()
won = bool(grid) and "#" not in "".join(grid)
if won:
    print("结算:", bridge_cmd("finish").strip(), flush=True)
    time.sleep(0.5)
    pid2, _, _, g2 = get_board()
    if g2:
        grid = g2

print(f"\n{'✅ 通关' if won else '未通关'}：翻{revealed} 旗{flagged} 提示{hints}次", flush=True)
if grid:
    show(grid, "最终")
time.sleep(1.2)
print("截图2:", shot(p.pid, str(REPO.parent / "game_data" / "shots" / "h6_02_done.png")), flush=True)
p.kill()
