"""2 代回归：确认本轮改动没有破坏 2 代。"""
import json
import os
import subprocess
import sys
import time

import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent

sys.path.insert(0, str(REPO / "mcp"))
sys.path.insert(0, str(REPO / "solvers"))
from launcher import launch

GAME2 = os.environ.get("AIBRIDGE_GAME_DIR2", r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants 2")
FAILS = []


def ok(cond, label, detail=""):
    print(f"  {'✅' if cond else '❌'} {label}" + (f"  {detail}" if detail else ""), flush=True)
    if not cond:
        FAILS.append(label)


class Mcp:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, str(REPO / "mcp" / "mcp_server.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True,
                                  encoding='utf-8', bufsize=1)
        self.n = 0

    def call(self, name, args=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": "tools/call",
                                       "params": {"name": name,
                                                  "arguments": args or {}}}) + "\n")
        self.p.stdin.flush()
        ln = self.p.stdout.readline()
        r = json.loads(ln)
        txt = r["result"]["content"][0]["text"] if r.get("result") else "{}"
        try:
            return json.loads(txt)
        except Exception:
            return {"_raw": txt}


p, n, good = launch(GAME2)
print(f"[launcher] bridge={good} alerts={n}", flush=True)
if not good:
    raise SystemExit("桥接未就绪")
m = Mcp()
try:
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
    ok(not h1.get("error"), "get_hint1 可用", f"safe={h1.get('safe')} mines={h1.get('mines')}")

    print("\n=== 2 代 插旗校验 ===", flush=True)
    # 在安全格插旗（2 代是否也拒绝）
    safe_cell = None
    for y, row in enumerate(g):
        for x, ch in enumerate(row):
            if ch not in "#" and (x, y) != rc:
                safe_cell = (x, y)
                break
        if safe_cell:
            break
    if safe_cell:
        r = m.call("flag_cell", {"x": safe_cell[0], "y": safe_cell[1]})
        print(f"     安全格 {safe_cell} 插旗 -> result={r.get('result')} "
              f"msg={r.get('message')}", flush=True)

finally:
    m.p.kill()
    p.kill()

print("\n" + "=" * 50, flush=True)
print(f"{'✅ 2 代全部通过' if not FAILS else '❌ 失败: ' + str(FAILS)}", flush=True)
