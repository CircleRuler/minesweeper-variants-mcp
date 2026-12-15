"""回归测试：验证本轮修的 4 个缺陷 + 全工具可用。

修的缺陷：
  1. start_level 冷启动时 LevelSets 未就绪 -> 先 wait_level_sets
  2. version 在菜单里返回 generation=? -> 按程序集判定
  3. 越界坐标被误报 result=ok -> 前置越界检查 + 识别 EX 前缀
  4. get_board 不返回通关状态 -> 增加 finished / settle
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
FAILS = []

def ok(cond, label, detail=""):
    mark = "✅" if cond else "❌"
    print(f"  {mark} {label}" + (f"  {detail}" if detail else ""), flush=True)
    if not cond:
        FAILS.append(label)

def stop_process(process):
    """Reap each child before the next game can reuse the bridge port."""
    if process.poll() is None:
        process.kill()
    process.wait(timeout=10)
    for stream in (process.stdin, process.stdout, process.stderr):
        if stream is not None:
            stream.close()


def check_hint1(hint, label="get_hint1 最多一个动作"):
    count = len(hint.get("safe") or []) + len(hint.get("mines") or [])
    ok(not hint.get("error"), "get_hint1 可用", str(hint.get("error") or ""))
    ok(count <= 1, label, f"safe={hint.get('safe')} mines={hint.get('mines')}")


class Mcp:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, str(REPO / "mcp" / "mcp_server.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True,
                                  encoding='utf-8', bufsize=1)
        self.n = 0

    def close(self):
        stop_process(self.p)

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
        if "error" in r:
            raise RuntimeError("MCP JSON-RPC 错误: " + str(r["error"]))
        txt = r["result"]["content"][0]["text"]
        try:
            return json.loads(txt)
        except Exception:
            return {"_raw": txt}

p, n, ok_launch = launch(GAME)
print(f"[launcher] bridge={ok_launch} alerts={n}", flush=True)
if not ok_launch:
    stop_process(p)
    raise SystemExit("桥接未就绪")
m = None
try:
    m = Mcp()
    print("\n=== 1) 冷启动直接 start_level（不先调 list_level_sets）===", flush=True)
    t0 = time.time()
    b = m.call("start_level", {"level_set": "[Q]7x7"})
    dt = time.time() - t0
    ok(not b.get("error"), "start_level 无错误", f"{dt:.2f}s err={b.get('error')}")
    ok(bool(b.get("grid")), "拿到棋盘", b.get("puzzle", ""))
    ok(b.get("finished") is False, "finished=False", str(b.get("finished")))
    pid = b["puzzle"]
    total = int(pid.rsplit("-", 2)[1])

    print("\n=== 1b) 错旗后原生重置 ===", flush=True)
    one_step = m.call("get_hint1")
    check_hint1(one_step)
    safe_steps = one_step.get("safe") or []
    if safe_steps:
        x, y = map(int, safe_steps[0].split(","))
        wrong_flag = m.call("flag_cell", {"x": x, "y": y})
        ok(wrong_flag.get("result") == "not_a_mine", "一代安全格插旗被识别为非雷")
        before_reset = m.call("imperfect_status", {"puzzle": pid})
        ok(before_reset.get("imperfect") is True, "错旗会标记本局 imperfect")
        reset_after_mistake = m.call("reset_level")
        after_reset = m.call("imperfect_status", {"puzzle": pid})
        ok(reset_after_mistake.get("result") == "ok", "错误弹窗后调用原生重置")
        ok(bool(b.get("round_id")) and bool(reset_after_mistake.get("round_id"))
           and reset_after_mistake["round_id"] != b["round_id"], "重置产生新 round_id")
        ok(after_reset.get("imperfect") is False, "原生重置恢复完美资格")
        b = reset_after_mistake
    else:
        ok(False, "开局有可验证的单步安全提示", str(one_step))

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

    print("\n=== 5) 通关链路回归（Q 推理停滞时使用单步提示，仅用于回归）===", flush=True)
    rules = m.call("list_rules").get("rules", "")
    no_square = parse_rules(rules)
    board = m.call("get_board")
    revealed = flagged = 0
    died = False
    action_failed = False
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
            # This suite verifies tool/settlement behavior, not the Q solver's strength.
            print(f"  · 第 {step} 轮推理停滞，尝试 autofinish / 单步提示（仅回归）", flush=True)
            af = m.call("autofinish")
            ok(not af.get("error"), "autofinish 无错误", str(af.get("error") or ""))
            if af.get("done"):
                board = af.get("board") or m.call("get_board")
                break
            hint = m.call("get_hint1")
            check_hint1(hint)
            safe = {tuple(map(int, cell.split(","))) for cell in hint.get("safe") or []}
            mine = {tuple(map(int, cell.split(","))) for cell in hint.get("mines") or []}
            if hint.get("error") or not safe and not mine:
                ok(False, "回归通关有可执行下一步", str(hint))
                break
        for (x, y) in sorted(mine):
            board = m.call("flag_cell", {"x": x, "y": y})
            flagged += 1
            if board.get("error") or board.get("result") != "ok":
                ok(False, "推导的雷格可插旗", str(board))
                action_failed = True
                break
        if action_failed:
            break
        for (x, y) in sorted(safe):
            board = m.call("reveal_cell", {"x": x, "y": y})
            revealed += 1
            if board.get("result") == "boom":
                died = True
                break
            if board.get("error") or board.get("result") != "ok":
                ok(False, "推导的安全格可翻开", str(board))
                action_failed = True
                break
        if died or action_failed:
            break
    ok(not died, "全程没踩雷", f"翻{revealed} 旗{flagged}")

    print("\n=== 6) 通关状态 ===", flush=True)
    board = m.call("get_board")
    ok(not board.get("error"), "通关读盘无错误", str(board.get("error") or ""))
    ok(board.get("finished") is True, "get_board.finished=True（必须实际通关）")
    if board.get("finished") is True:
        settle = str(board.get("settle", ""))
        ok("Win() invoked" in settle or "already-settled" in settle,
           "游戏确认本局已结算", settle.replace("\n", " ")[:100])
        saved = m.call("imperfect_status", {"puzzle": pid})
        bits = saved.get("raw_bits")
        ok(isinstance(bits, int) and bool(bits & 4), "存档确认已通关", str(bits))
        for repeat in range(2):
            repeated = m.call("get_board")
            saved_again = m.call("imperfect_status", {"puzzle": pid})
            ok(repeated.get("finished") is True and not repeated.get("error"),
               f"重复读盘 {repeat + 1} 保持通关")
            ok("already-settled" in str(repeated.get("settle", "")),
               f"重复读盘 {repeat + 1} 不再结算", str(repeated.get("settle")))
            ok(bits is not None and saved_again.get("raw_bits") == bits,
               f"重复读盘 {repeat + 1} 不增加存档重玩次数",
               f"{bits} -> {saved_again.get('raw_bits')}")
        m.close()
        m = None
        m = Mcp()
        repeated = m.call("get_board")
        saved_again = m.call("imperfect_status", {"puzzle": pid})
        ok(repeated.get("finished") is True and not repeated.get("error"),
           "MCP 重启后仍读到已通关的同一局")
        ok("already-settled" in str(repeated.get("settle", "")),
           "MCP 重启后同一局不会重复触发 Win", str(repeated.get("settle")))
        ok(bits is not None and saved_again.get("raw_bits") == bits,
           "MCP 重启后读盘不增加存档重玩次数",
           f"{bits} -> {saved_again.get('raw_bits')}")

    print("\n=== 7) 通关后 reset_level ===", flush=True)
    previous_round = board.get("round_id")
    rb = m.call("reset_level")
    ok(rb.get("result") == "ok" and not rb.get("error"), "通关后重置成功", str(rb.get("error") or ""))
    ok(bool(previous_round) and bool(rb.get("round_id")) and rb["round_id"] != previous_round,
       "通关后重置产生新 round_id")
    ok(rb.get("finished") is False, "reset 后 finished=False")
    ok("".join(rb.get("grid", [])).count("#") > 0, "reset 后还有未翻开格",
       f"#={''.join(rb.get('grid', [])).count('#')}")

    print("\n=== 8) 提示工具（只验证可用性，正常玩不用）===", flush=True)
    h1 = m.call("get_hint1")
    check_hint1(h1)
    hf = m.call("get_hint")
    ok(not hf.get("error"), "get_hint 可用",
       (hf.get("hint", "").splitlines() or [""])[0])

finally:
    try:
        if m is not None:
            m.close()
    finally:
        stop_process(p)

print("\n" + "=" * 55, flush=True)
if FAILS:
    print(f"❌ {len(FAILS)} 项失败:", flush=True)
    for f in FAILS:
        print("   -", f, flush=True)
else:
    print("✅ 全部通过", flush=True)

sys.exit(1 if FAILS else 0)
