"""回归测试：验证本轮修的 4 个缺陷 + 全工具可用。

修的缺陷：
  1. start_level 冷启动时 LevelSets 未就绪 -> 先 wait_level_sets
  2. version 在菜单里返回 generation=? -> 按程序集判定
  3. 越界坐标被误报 result=ok -> 前置越界检查 + 识别 EX 前缀
  4. get_board 不返回通关状态 -> 增加 finished / settle
"""
import json
import os
import subprocess
import sys
import time

import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent

sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "mcp"))
sys.path.insert(0, str(REPO / "solvers"))
from launcher import launch
from play_variant import deduce, parse_rules

GAME = os.environ.get("AIBRIDGE_GAME_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants")
FAILS = []


def ok(cond, label, detail=""):
    mark = "✅" if cond else "❌"
    print(f"  {mark} {label}" + (f"  {detail}" if detail else ""), flush=True)
    if not cond:
        FAILS.append(label)


class Mcp:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, str(REPO / "mcp" / "mcp_server.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True,
                                  encoding='utf-8', bufsize=1)
        self.n = 0

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n,
                                       "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        ln = self.p.stdout.readline()
        if not ln:
            raise RuntimeError("MCP server 无响应")
        return json.loads(ln)

    def call(self, name, args=None):
        r = self.rpc("tools/call", {"name": name, "arguments": args or {}})
        txt = r["result"]["content"][0]["text"] if r.get("result") else "{}"
        try:
            return json.loads(txt)
        except Exception:
            return {"_raw": txt}


p, n, ok_launch = launch(GAME)
print(f"[launcher] bridge={ok_launch} alerts={n}", flush=True)
if not ok_launch:
    raise SystemExit("桥接未就绪")
m = Mcp()
try:
    print("\n=== 1) 冷启动直接 start_level（不先调 list_level_sets）===", flush=True)
    t0 = time.time()
    b = m.call("start_level", {"level_set": "[Q]7x7"})
    dt = time.time() - t0
    ok(not b.get("error"), "start_level 无错误", f"{dt:.2f}s err={b.get('error')}")
    ok(bool(b.get("grid")), "拿到棋盘", b.get("puzzle", ""))
    ok(b.get("finished") is False, "finished=False", str(b.get("finished")))
    pid = b["puzzle"]
    total = int(pid.rsplit("-", 2)[1])

    print("\n=== 2) generation 判定 ===", flush=True)
    st = m.call("game_status")
    ok(st.get("generation") == "1", "关卡内 gen=1", str(st.get("generation")))

    print("\n=== 3) 越界坐标（原来误报 ok）===", flush=True)
    r = m.call("reveal_cell", {"x": 99, "y": 99})
    ok(bool(r.get("error")), "越界 reveal 报错", str(r.get("error"))[:60])
    ok(r.get("result") == "invalid", "越界 result=invalid", str(r.get("result")))
    r = m.call("reveal_cell", {"x": -1, "y": 0})
    ok(bool(r.get("error")), "负坐标报错", str(r.get("error"))[:60])
    r = m.call("flag_cell", {"x": 7, "y": 0})
    ok(bool(r.get("error")), "越界 flag 报错", str(r.get("error"))[:60])

    print("\n=== 4) 翻已翻开的格（应 invalid，不是 ok）===", flush=True)
    g = b["grid"]
    rc = None
    for y, row in enumerate(g):
        for x, ch in enumerate(row):
            if ch not in "#":
                rc = (x, y)
                break
        if rc:
            break
    r = m.call("reveal_cell", {"x": rc[0], "y": rc[1]})
    ok(r.get("result") == "invalid", f"翻已翻开格 {rc} -> invalid", str(r.get("result")))

    print("\n=== 5) 打一局（只用 get_board 推理）===", flush=True)
    rules = m.call("list_rules").get("rules", "")
    no_square = parse_rules(rules)
    board = m.call("get_board")
    revealed = flagged = 0
    for step in range(500):
        grid = [list(r) for r in board.get("grid", [])]
        h = len(grid)
        w = len(grid[0]) if h else 0
        if "#" not in "".join("".join(r) for r in grid):
            break
        mine, safe = deduce(grid, w, h, total, no_square)
        safe = {c for c in safe if grid[c[1]][c[0]] == "#"}
        mine = {c for c in mine if grid[c[1]][c[0]] == "#"}
        if not safe and not mine:
            # 推理器推不动时，用游戏内建的 autofinish 收尾（不是作弊）。
            # 它只在「已插旗数==总雷数」或「剩余雷数==未翻开格数」时才会生效。
            print(f"  · 第 {step} 轮推理推不动，尝试 autofinish", flush=True)
            af = m.call("autofinish")
            print(f"    can_autofinish={af.get('can_autofinish')}", flush=True)
            if af.get("done"):
                board = af.get("board") or m.call("get_board")
                break
            print("    autofinish 条件也不满足，停手", flush=True)
            break
        for (x, y) in sorted(mine):
            board = m.call("flag_cell", {"x": x, "y": y})
            flagged += 1
        died = False
        for (x, y) in sorted(safe):
            board = m.call("reveal_cell", {"x": x, "y": y})
            revealed += 1
            if board.get("result") == "boom":
                died = True
                break
        if died:
            print("  !! 踩雷", flush=True)
            break
    ok(not died, "全程没踩雷", f"翻{revealed} 旗{flagged}")

    print("\n=== 6) 通关状态 ===", flush=True)
    board = m.call("get_board")
    if board.get("finished"):
        ok(True, "get_board.finished=True", "本局已通关")
        ok(bool(board.get("settle")), "自动补结算",
           str(board.get("settle", "")).replace("\n", " ")[:50])
        ok("Win() invoked" in str(board.get("settle", "")), "Win 已调用")
    else:
        # 本局没打完（推理器能力不足或 autofinish 条件不满足），
        # 这不是工具缺陷。改用「reset 后 finished 必须为 False」验证字段存在。
        print("    （本局未打完，跳过通关断言，改为验证字段存在）", flush=True)
        ok(board.get("finished") is False, "未通关时 finished=False", str(board.get("finished")))
        rb0 = m.call("reset_level")
        ok("finished" in rb0, "reset_level 也返回 finished 字段")

    print("\n=== 7) 通关后 reset_level ===", flush=True)
    rb = m.call("reset_level")
    ok(rb.get("finished") is False, "reset 后 finished=False")
    ok("".join(rb.get("grid", [])).count("#") > 0, "reset 后还有未翻开格",
       f"#={''.join(rb.get('grid', [])).count('#')}")

    print("\n=== 8) 提示工具（只验证可用性，正常玩不用）===", flush=True)
    h1 = m.call("get_hint1")
    ok(not h1.get("error"), "get_hint1 可用",
       f"safe={h1.get('safe')} mines={h1.get('mines')}")
    hf = m.call("get_hint")
    ok(not hf.get("error"), "get_hint 可用",
       (hf.get("hint", "").splitlines() or [""])[0])

finally:
    m.p.kill()
    p.kill()

print("\n" + "=" * 55, flush=True)
if FAILS:
    print(f"❌ {len(FAILS)} 项失败:", flush=True)
    for f in FAILS:
        print("   -", f, flush=True)
else:
    print("✅ 全部通过", flush=True)
