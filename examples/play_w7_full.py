"""再打一局 [W]7x7，用 autofinish 收尾，并完整测试所有 11 个工具。"""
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
from launcher import launch, bridge_cmd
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


p, n, ok = launch(GAME)
print("bridge=", ok, flush=True)
if not ok:
    raise SystemExit("桥接未就绪")
m = Mcp()
try:
    # ---- 1) game_status ----
    st = m.call("game_status")
    print(f"[game_status] gen={st.get('generation')} scene={st.get('scene')}", flush=True)

    # ---- 2) list_level_sets ----
    ls = m.call("list_level_sets", {"filter": "W"})
    w7 = [s for s in ls.get("level_sets", []) if s["name"] == "[W]7x7"]
    print(f"[list_level_sets] [W]7x7 = {w7}", flush=True)

    # ---- 3) start_level ----
    b = m.call("start_level", {"level_set": "[W]7x7"})
    if b.get("error"):
        raise SystemExit("start_level 失败: " + str(b["error"]))
    pid = b["puzzle"]
    total = int(pid.rsplit("-", 2)[1])
    print(f"\n[start_level] {pid}  {b['width']}x{b['height']}  雷={total}", flush=True)
    show(b, "开局")

    # ---- 4) list_rules ----
    for ln in (m.call("list_rules").get("rules") or "").splitlines():
        if ln.startswith("["):
            print("   ", ln, flush=True)

    # ---- 5) get_board ----
    bd = m.call("get_board")
    print(f"[get_board] 行数={len(bd.get('grid', []))} clues={len(bd.get('clues') or {})} "
          f"finished={bd.get('finished')}", flush=True)

    # ---- 推理打 ----
    revealed = flagged = 0
    step = 0
    bad = False
    while step < 600:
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
                print(f"  ❌ 误判雷 ({x},{y})", flush=True)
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
        if step % 5 == 0:
            b2 = m.call("get_board")
            print(f"  [{step}] 翻{revealed} 旗{flagged} "
                  f"未开{sum(r.count('#') for r in b2['grid'])}", flush=True)

    bd = m.call("get_board")
    print(f"\n推理结束：翻{revealed} 旗{flagged} 未开{sum(r.count('#') for r in bd['grid'])}",
          flush=True)

    # ---- 6) autofinish ----
    if not bd.get("finished"):
        print("\n>>> autofinish 收尾", flush=True)
        af = m.call("autofinish")
        print(f"   can={af.get('can_autofinish')} done={af.get('done')}", flush=True)
        bd = af.get("board") or m.call("get_board")
        show(bd, "autofinish 后")

    print(f"\n{'✅ 通关' if bd.get('finished') else '❌ 未通关'}", flush=True)
    print(f"   settle = {str(bd.get('settle','')).replace(chr(10),' ')}", flush=True)

    # ---- 7) reset_level ----
    rb = m.call("reset_level")
    print(f"\n[reset_level] 未翻开={''.join(rb.get('grid',[])).count('#')} "
          f"finished={rb.get('finished')}", flush=True)

    # ---- 8/9) hint ----
    h1 = m.call("get_hint1")
    print(f"[get_hint1] safe={h1.get('safe')} mines={h1.get('mines')}", flush=True)
    hf = m.call("get_hint")
    print(f"[get_hint] {(hf.get('hint','').splitlines() or [''])[0]}", flush=True)
finally:
    print("\n=== 11 个工具调用统计 ===", flush=True)
    for k, v in sorted(m.stats.items()):
        print(f"  {k:16s} {v['n']:>4} 次  错误 {v['err']}", flush=True)
    m.p.kill()
    p.kill()
