"""用 MCP 工具打一局 1 代 [Q]7x7，顺带检验每个工具。

严格走 MCP 协议（stdio），不直接用桥接、不用 hint。
推理逻辑 = play_variant.deduce（我自己的推理，非游戏提示）。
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
from launcher import launch
from play_variant import deduce, parse_rules

GAME = os.environ.get("AIBRIDGE_GAME_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants")

class Mcp:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, str(REPO / "mcp" / "mcp_server.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True,
                                  encoding='utf-8', bufsize=1)
        self.n = 0
        self.stats = {}

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n,
                                       "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("MCP server 无响应")
        return json.loads(line)

    def call(self, name, args=None):
        t0 = time.time()
        r = self.rpc("tools/call", {"name": name, "arguments": args or {}})
        dt = time.time() - t0
        txt = r["result"]["content"][0]["text"] if r.get("result") else "{}"
        try:
            out = json.loads(txt)
        except Exception:
            out = {"_raw": txt}
        s = self.stats.setdefault(name, {"n": 0, "err": 0, "t": 0.0})
        s["n"] += 1
        s["t"] += dt
        if out.get("error"):
            s["err"] += 1
        return out

    def kill(self):
        self.p.kill()

def show(grid, title=""):
    print(f"  {title}", flush=True)
    for r in grid:
        print("    " + r, flush=True)

def main():
    p, n, ok = launch(GAME)
    print(f"[launcher] bridge={ok} alerts={n}", flush=True)
    if not ok:
        raise SystemExit("桥接未就绪")

    m = Mcp()
    try:
        st = m.call("game_status")
        print(f"[game_status] gen={st.get('generation')} scene={st.get('scene')}", flush=True)

        b = m.call("start_level", {"level_set": "[Q]7x7"})
        if b.get("error"):
            raise SystemExit("start_level 失败: " + str(b["error"]))
        pid = b["puzzle"]
        total = int(pid.rsplit("-", 2)[1])
        print(f"[start_level] {pid}  {b['width']}x{b['height']}  雷={total}", flush=True)
        show(b["grid"], "开局")

        rules = m.call("list_rules").get("rules", "")
        no_square = parse_rules(rules)
        print(f"[list_rules] no_square={no_square}", flush=True)
        for ln in rules.splitlines():
            if ln.startswith("["):
                print("   ", ln, flush=True)

        # --- 工具边界测试（不冒险）：翻已翻开的格 / 越界坐标 ---
        print("\n--- 边界测试 ---", flush=True)
        revealed_cell = None
        for y, row in enumerate(b["grid"]):
            for x, ch in enumerate(row):
                if ch not in "#":
                    revealed_cell = (x, y)
                    break
            if revealed_cell:
                break
        r1 = m.call("reveal_cell", {"x": revealed_cell[0], "y": revealed_cell[1]})
        print(f"  翻已翻开格 {revealed_cell} -> result={r1.get('result')} "
              f"msg={r1.get('message')}", flush=True)
        r2 = m.call("reveal_cell", {"x": 99, "y": 99})
        print(f"  越界 (99,99) -> result={r2.get('result')} err={r2.get('error')}", flush=True)

        # --- 正式开打 ---
        print("\n--- 开打（只用 get_board 自己推理）---", flush=True)
        board = m.call("get_board")
        revealed = flagged = 0
        steps = 0
        prev = None
        for step in range(500):
            grid = [list(r) for r in board.get("grid", [])]
            h = len(grid)
            w = len(grid[0]) if h else 0
            sig = "".join("".join(r) for r in grid)
            if "#" not in sig:
                print(f"\n✅ 全部翻开", flush=True)
                break
            if sig == prev:
                print(f"[{step}] 推理无进展，停手", flush=True)
                break
            prev = sig

            mine, safe = deduce(grid, w, h, total, no_square)
            safe = {c for c in safe if grid[c[1]][c[0]] == "#"}
            mine = {c for c in mine if grid[c[1]][c[0]] == "#"}
            if not safe and not mine:
                print(f"[{step}] 推不动", flush=True)
                show(["".join(r) for r in grid], "卡住")
                break

            for (x, y) in sorted(mine):
                board = m.call("flag_cell", {"x": x, "y": y})
                flagged += 1
                if board.get("error"):
                    print(f"  !! flag {x},{y} err={board['error']}", flush=True)

            died = None
            for (x, y) in sorted(safe):
                board = m.call("reveal_cell", {"x": x, "y": y})
                revealed += 1
                if board.get("result") == "boom":
                    died = (x, y)
                    break
            if died:
                print(f"!! 踩雷 {died} —— 推理出错", flush=True)
                show(board.get("grid", []), "踩雷")
                break
            steps = step

        # --- 终局 ---
        board = m.call("get_board")
        grid = board.get("grid", [])
        won = grid and "#" not in "".join(grid)
        print(f"\n{'✅ 通关' if won else '❌ 未通关'}：推理{steps+1}轮 翻{revealed} 旗{flagged}",
              flush=True)
        show(grid, "最终盘面")
        if won:
            print("  settle =", board.get("settle"), flush=True)
            print("  puzzle =", board.get("puzzle"), flush=True)

        # --- 通关后再测 reset_level ---
        print("\n--- 通关后 reset_level ---", flush=True)
        rb = m.call("reset_level")
        rg = rb.get("grid", [])
        print(f"  重置后 # 数={''.join(rg).count('#')} err={rb.get('error')}", flush=True)
        show(rg, "重置后")

    finally:
        print("\n=== 工具调用统计 ===", flush=True)
        tot = 0
        for k, v in sorted(m.stats.items()):
            tot += v["n"]
            print(f"  {k:14s} 调用{v['n']:>4}  错误{v['err']:>3}  "
                  f"总耗时{v['t']:6.2f}s  均{v['t']/v['n']*1000:6.0f}ms", flush=True)
        print(f"  合计 {tot} 次调用", flush=True)
        m.kill()
        p.kill()

if __name__ == "__main__":
    main()
