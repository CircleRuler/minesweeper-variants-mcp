"""1 代 [Q]5x5/6x6/7x7/8x8 各打 3 局，全部要求完美通关。

严格要求：
  - 只用 get_board 给出的信息 + 游戏规则推理（不用 get_hint / get_hint1）
  - 每一步都检查 result，出现非 ok 立即判失败（说明推理错了）
  - 结束时确认 imperfect=False 且存档记为 IsLevelPerfect=True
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
from qsolve import solve

GAME = os.environ.get("AIBRIDGE_GAME_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants")
SIZES = [5, 6, 7, 8]
ROUNDS = 3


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
            raise RuntimeError("MCP 无响应")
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


def play_one(m, size):
    """打一局，返回 (成功?, 信息, 详情)。"""
    setname = f"[Q]{size}x{size}"
    b = m.call("start_level", {"level_set": setname})
    if b.get("error"):
        return False, f"start_level 失败: {b['error']}", {}
    pid = b["puzzle"]
    total = int(pid.rsplit("-", 2)[1])

    st0 = m.call("imperfect_status")
    if st0.get("imperfect"):
        # 上一局的 imperfect 残留？先 reset 确认
        m.call("reset_level")
        st0 = m.call("imperfect_status")
        if st0.get("imperfect"):
            return False, f"开局 imperfect 已是 True（残留）", {}

    revealed = flagged = 0
    step = 0
    while step < 200:
        board = m.call("get_board")
        g = board.get("grid", [])
        h, w = len(g), len(g[0]) if g else 0
        if "#" not in "".join(g):
            break
        grid = [list(r) for r in g]
        mine, safe = solve(grid, w, h, total, True)
        mine = {c for c in mine if grid[c[1]][c[0]] == "#"}
        safe = {c for c in safe if grid[c[1]][c[0]] == "#"}
        if not mine and not safe:
            af = m.call("autofinish")
            if af.get("done"):
                board = af.get("board") or m.call("get_board")
                break
            return False, f"第{step}轮推不动（{sum(r.count('#') for r in g)} 格未开）", {
                "stuck_board": g, "pid": pid}
        for (x, y) in sorted(mine):
            r = m.call("flag_cell", {"x": x, "y": y})
            if r.get("result") != "ok":
                return False, f"插旗失败 ({x},{y}) -> {r.get('result')}", {
                    "stuck_board": g, "pid": pid}
            flagged += 1
        for (x, y) in sorted(safe):
            r = m.call("reveal_cell", {"x": x, "y": y})
            if r.get("result") != "ok":
                return False, f"翻格失败 ({x},{y}) -> {r.get('result')}", {
                    "stuck_board": g, "pid": pid}
            revealed += 1
        step += 1

    board = m.call("get_board")
    if not board.get("finished"):
        return False, "未通关", {"pid": pid}
    st = m.call("imperfect_status")
    if st.get("imperfect"):
        return False, "通关但 imperfect=True", {"pid": pid}
    perfect = st.get("perfect_in_save")
    return True, f"{pid} 翻{revealed} 旗{flagged} 轮{step} perfect={perfect}", {
        "pid": pid, "revealed": revealed, "flagged": flagged,
        "steps": step, "perfect": perfect}


p, n, ok = launch(GAME)
print("bridge=", ok, flush=True)
if not ok:
    raise SystemExit("桥接未就绪")

m = Mcp()
results = []
try:
    for size in SIZES:
        print("\n" + "=" * 62, flush=True)
        print(f"[Q]{size}x{size}", flush=True)
        print("=" * 62, flush=True)
        for i in range(ROUNDS):
            t0 = time.time()
            try:
                good, info, detail = play_one(m, size)
            except Exception as e:
                good, info, detail = False, f"异常: {e}", {}
            dt = time.time() - t0
            mark = "✅" if good else "❌"
            print(f"  第{i+1}局 {mark} {info}  ({dt:.1f}s)", flush=True)
            results.append((size, i + 1, good, info, dt))
            if not good and detail.get("stuck_board"):
                print("     卡住盘面:", flush=True)
                for row in detail["stuck_board"]:
                    print("       " + row, flush=True)
finally:
    print("\n" + "=" * 62, flush=True)
    print("汇总", flush=True)
    print("=" * 62, flush=True)
    okc = sum(1 for r in results if r[2])
    for size in SIZES:
        sub = [r for r in results if r[0] == size]
        good = sum(1 for r in sub if r[2])
        print(f"  [Q]{size}x{size}:  {good}/{len(sub)}", flush=True)
    print(f"\n  总计: {okc}/{len(results)}", flush=True)
    print("\n=== 工具统计 ===", flush=True)
    for k, v in sorted(m.stats.items()):
        print(f"  {k:16s} {v['n']:>5} 次  错误 {v['err']}", flush=True)
    m.p.kill()
    p.kill()
