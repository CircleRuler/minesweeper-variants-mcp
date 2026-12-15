"""2 代回归：确认本轮改动没有破坏 2 代。"""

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

GAME2 = os.environ.get("AIBRIDGE_GAME_DIR2", r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants 2")
FAILS = []

def ok(cond, label, detail=""):
    print(f"  {'✅' if cond else '❌'} {label}" + (f"  {detail}" if detail else ""), flush=True)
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
        if "error" in r:
            raise RuntimeError("MCP JSON-RPC 错误: " + str(r["error"]))
        txt = r["result"]["content"][0]["text"]
        try:
            return json.loads(txt)
        except Exception:
            return {"_raw": txt}

p, n, good = launch(GAME2)
print(f"[launcher] bridge={good} alerts={n}", flush=True)
if not good:
    stop_process(p)
    raise SystemExit("桥接未就绪")
m = None
try:
    m = Mcp()
    print("\n=== 2 代 冷启动 start_level ===", flush=True)
    b = m.call("start_level", {"level_set": "[2H]6x6"})
    ok(not b.get("error"), "start_level 无错误", str(b.get("error")))
    ok(bool(b.get("grid")), "拿到棋盘", b.get("puzzle", ""))
    ok(b.get("finished") is False, "finished=False")
    for row in b.get("grid", []):
        print("     ", row, flush=True)

    print("\n=== 2 代 generation ===", flush=True)
    st = m.call("game_status")
    ok(st.get("generation") == "2", "gen=2", str(st.get("generation")))

    print("\n=== 2 代 越界 ===", flush=True)
    w, h = b["width"], b["height"]
    r = m.call("reveal_cell", {"x": w, "y": 0})
    ok(bool(r.get("error")), f"越界 x={w} 报错", str(r.get("error"))[:50])
    ok(r.get("result") == "invalid", "result=invalid", str(r.get("result")))

    print("\n=== 2 代 翻已翻开格 ===", flush=True)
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

    print("\n=== 2 代 规则 / 提示 ===", flush=True)
    rules = m.call("list_rules").get("rules", "")
    ok("2H" in rules or "横" in rules, "规则可读",
       [l for l in rules.splitlines() if l.startswith("[")][:1])
    h1 = m.call("get_hint1")
    check_hint1(h1)

    print("\n=== 2 代 插旗校验 ===", flush=True)
    # A revealed safe cell cannot accept a flag. The generic refusal must not
    # be exposed as hidden mine/safe information (not_a_mine).
    safe_cell = None
    for y, row in enumerate(g):
        for x, ch in enumerate(row):
            if ch not in "#F" and (x, y) != rc:
                safe_cell = (x, y)
                break
        if safe_cell:
            break
    safe_cell = safe_cell or rc
    ok(safe_cell is not None, "存在已翻开的安全格用于插旗拒绝测试")
    if safe_cell is not None:
        r = m.call("flag_cell", {"x": safe_cell[0], "y": safe_cell[1]})
        ok(r.get("result") == "invalid", "已开安全格插旗返回 invalid", str(r.get("result")))
        ok(r.get("result") != "not_a_mine", "二代通用拒绝不会泄露 not_a_mine", str(r.get("message")))

    print("\n=== 2 代 原生重置与局标识 ===", flush=True)
    previous_round = b.get("round_id")
    rb = m.call("reset_level")
    ok(rb.get("result") == "ok" and not rb.get("error"), "reset_level 成功", str(rb.get("error") or ""))
    ok(rb.get("puzzle") == b.get("puzzle"), "重置保持当前关卡")
    ok(rb.get("finished") is False, "重置后 finished=False")
    ok(bool(previous_round) and bool(rb.get("round_id")) and rb["round_id"] != previous_round,
       "重置产生新的 round_id", f"{previous_round} -> {rb.get('round_id')}")
    ok("#" in "".join(rb.get("grid", [])), "重置后仍有未翻开格")

    print("\n=== 2 代 通关与结算（使用游戏内提示，仅验证 MCP，不计为求解器成绩）===", flush=True)
    board = rb
    revealed = flagged = 0
    for step in range(100):
        if board.get("finished") is True:
            break
        hint = m.call("get_hint1")
        check_hint1(hint)
        if hint.get("error"):
            break
        actions = [("reveal_cell", cell) for cell in hint.get("safe") or []]
        actions += [("flag_cell", cell) for cell in hint.get("mines") or []]
        if not actions:
            # Native autofinish includes the final mine-count deduction for [2H].
            finish = m.call("autofinish")
            ok(not finish.get("error"), "无单步提示时 autofinish 无错误", str(finish.get("error") or ""))
            board = finish.get("board") or m.call("get_board")
            if finish.get("error") or board.get("finished") is not True:
                ok(False, "无单步提示时游戏能够自动收尾", str(finish))
            break
        tool, coordinate = actions[0]
        x, y = map(int, coordinate.split(","))
        board = m.call(tool, {"x": x, "y": y})
        ok(not board.get("error") and board.get("result") == "ok",
           f"提示动作 {step + 1} 执行成功", f"{tool} {coordinate}: {board.get('result')}")
        if board.get("error") or board.get("result") != "ok":
            break
        if tool == "reveal_cell":
            revealed += 1
        else:
            flagged += 1
    board = m.call("get_board")
    ok(not board.get("error"), "二代通关读盘无错误", str(board.get("error") or ""))
    ok(board.get("finished") is True, "二代必须实际通关（最多 100 步）", f"翻{revealed} 旗{flagged}")
    if board.get("finished") is True:
        pid = board.get("puzzle")
        round_id = board.get("round_id")
        settle = str(board.get("settle", ""))
        ok("Win() invoked" in settle or "already-settled" in settle,
           "二代游戏确认本局已结算", settle.replace("\n", " ")[:100])
        saved = m.call("imperfect_status", {"puzzle": pid})
        bits = saved.get("raw_bits")
        ok(not saved.get("error") and isinstance(bits, int) and bool(bits & 4),
           "二代存档已通关位被记录", str(bits))
        for repeat in range(2):
            repeated = m.call("get_board")
            saved_again = m.call("imperfect_status", {"puzzle": pid})
            ok(repeated.get("finished") is True and not repeated.get("error")
               and repeated.get("round_id") == round_id,
               f"二代重复读盘 {repeat + 1} 保持本局通关")
            ok("already-settled" in str(repeated.get("settle", "")),
               f"二代重复读盘 {repeat + 1} 不再结算", str(repeated.get("settle")))
            ok(bits is not None and not saved_again.get("error") and saved_again.get("raw_bits") == bits,
               f"二代重复读盘 {repeat + 1} 不增加存档重玩次数",
               f"{bits} -> {saved_again.get('raw_bits')}")
        m.close()
        m = None
        m = Mcp()
        repeated = m.call("get_board")
        saved_again = m.call("imperfect_status", {"puzzle": pid})
        ok(repeated.get("finished") is True and not repeated.get("error")
           and repeated.get("round_id") == round_id,
           "二代 MCP 重启后仍读到本局通关")
        ok("already-settled" in str(repeated.get("settle", "")),
           "二代 MCP 重启后同一局不会重复触发 Win", str(repeated.get("settle")))
        ok(bits is not None and not saved_again.get("error") and saved_again.get("raw_bits") == bits,
           "二代 MCP 重启后读盘不增加存档重玩次数",
           f"{bits} -> {saved_again.get('raw_bits')}")

finally:
    try:
        if m is not None:
            m.close()
    finally:
        stop_process(p)

print("\n" + "=" * 50, flush=True)
print(f"{'✅ 2 代全部通过' if not FAILS else '❌ 失败: ' + str(FAILS)}", flush=True)

sys.exit(1 if FAILS else 0)
