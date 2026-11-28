"""用联合求解器打 [W]6x6，并用【游戏自身】校验每一步。

重要：不再用 leakcheck 当基准 —— 它打印的是 [列][行]，
而 get_board 的 grid 是 [行][列]，两者相反，拿它验证只会自欺。

这里只信两件事：
  1. get_board 给出的 grid + clues（玩家视角）
  2. 游戏的反馈：踩雷 => 推理错；flag 返回 not_a_mine => 推理错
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
from wsolve import solve

GAME = os.environ.get("AIBRIDGE_GAME_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants")


class Mcp:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, str(REPO / "mcp" / "mcp_server.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True,
                                  encoding='utf-8', bufsize=1)
        self.n = 0
        self.stats = {}

    def call(self, name, args=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": "tools/call",
                                       "params": {"name": name,
                                                  "arguments": args or {}}}) + "\n")
        self.p.stdin.flush()
        ln = self.p.stdout.readline()
        if not ln:
            raise RuntimeError("MCP server 无响应")
        r = json.loads(ln)
        txt = r["result"]["content"][0]["text"] if r.get("result") else "{}"
        try:
            out = json.loads(txt)
        except Exception:
            out = {"_raw": txt}
        s = self.stats.setdefault(name, {"n": 0, "err": 0})
        s["n"] += 1
        if out.get("error"):
            s["err"] += 1
        return out


def show(board, title=""):
    g = board.get("grid", [])
    cl = board.get("clues") or {}
    print(f"  {title}", flush=True)
    for y, row in enumerate(g):
        cells = []
        for x, ch in enumerate(row):
            k = f"{x},{y}"
            cells.append(cl[k].replace("|", "/") if (ch in "TSR" and k in cl) else ch)
        print("    " + " | ".join(f"{c:>5s}" for c in cells), flush=True)


def main():
    p, n, ok = launch(GAME)
    print(f"[launcher] bridge={ok}", flush=True)
    if not ok:
        raise SystemExit("桥接未就绪")
    m = Mcp()
    try:
        b = m.call("start_level", {"level_set": "[W]6x6"})
        pid = b["puzzle"]
        total = int(pid.rsplit("-", 2)[1])
        print(f"\n[start_level] {pid}  {b['width']}x{b['height']}  雷={total}", flush=True)
        for ln in (m.call("list_rules").get("rules") or "").splitlines():
            if ln.startswith("["):
                print("   ", ln, flush=True)
        show(b, "开局")

        revealed = flagged = 0
        step = 0
        bad = False
        while step < 500:
            board = m.call("get_board")
            g = board.get("grid", [])
            cl = board.get("clues") or {}
            h, w = len(g), len(g[0]) if g else 0
            if "#" not in "".join(g):
                break

            grid = [list(r) for r in g]
            mine, safe = solve(grid, w, h, total, cl)
            mine_xy = {(c, r) for (r, c) in mine if grid[r][c] == "#"}
            safe_xy = {(c, r) for (r, c) in safe if grid[r][c] == "#"}

            if not mine_xy and not safe_xy:
                print(f"\n[{step}] 推不动了", flush=True)
                show(board, "卡住")
                break

            for (x, y) in sorted(mine_xy):
                r = m.call("flag_cell", {"x": x, "y": y})
                if r.get("result") == "ok":
                    flagged += 1
                elif r.get("result") == "not_a_mine":
                    print(f"  ❌ 推理错：({x},{y}) 不是雷", flush=True)
                    bad = True
                    break
            if bad:
                break

            for (x, y) in sorted(safe_xy):
                r = m.call("reveal_cell", {"x": x, "y": y})
                if r.get("result") == "ok":
                    revealed += 1
                elif r.get("result") == "boom":
                    print(f"  ❌ 踩雷 ({x},{y})", flush=True)
                    bad = True
                    break
            if bad:
                break

            step += 1

        board = m.call("get_board")
        won = board.get("finished")
        print(f"\n{'✅ 通关' if won else '❌ 未通关'}：{step} 轮  翻{revealed} 旗{flagged}",
              flush=True)
        show(board, "最终")
        if won:
            print("  settle =", str(board.get("settle", "")).replace("\n", " "), flush=True)
    finally:
        print("\n=== 工具统计 ===", flush=True)
        for k, v in sorted(m.stats.items()):
            print(f"  {k:14s} {v['n']:>4} 次  错误 {v['err']}", flush=True)
        m.p.kill()
        p.kill()


if __name__ == "__main__":
    main()
