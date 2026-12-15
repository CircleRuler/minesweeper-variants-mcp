"""二代批量完美通关：14 种变体 × 4 尺寸 × 3 关，用 hint 快速推。

二代变体名和一代不同，都是 2 前缀：
  [V] [2#] [2A] [2B] [2C] [2F] [2G] [2H] [2L] [2M] [2P] [2S] [2T] [2X]

关键：每局翻完后必须调 finish，否则游戏不写存档。
"""
import os
import sys
import time
import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'mcp'))
from launcher import launch, bridge_cmd

GAME = os.environ.get(
    "AIBRIDGE_GAME_DIR2",
    r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants 2")

# 二代基础变体 = [V] + [2+单字母]，共 18 个。
# 带 # + & ^ 或撇号的（[2#] [&] [2B'] 等）是特殊变体，不在此列。
VARIANTS = ["2E"]
SIZES = [5, 6, 7, 8]
PER_SET = 3


def parse_view(text):
    pid, w, h, rows = None, 0, 0, []
    inb = False
    for ln in text.splitlines():
        if ln.startswith("id="):
            pid = ln[3:].strip()
        elif ln.startswith("size="):
            w, h = map(int, ln[5:].split("x"))
            inb = True
        elif ln.startswith("legend"):
            inb = False
        elif inb and len(ln) == w:
            rows.append(list(ln))
    return pid, w, h, rows


def parse_hint(text):
    safe, mines = [], []
    for ln in text.splitlines():
        if ln.startswith("safe="):
            safe = [tuple(map(int, c.split(",")))
                    for c in ln[5:].split() if "," in c]
        elif ln.startswith("mines="):
            mines = [tuple(map(int, c.split(",")))
                     for c in ln[6:].split() if "," in c]
    return safe, mines


def play_one(setname, index):
    """打一关。返回 (结果, pid, 详情)。结果: ok / stuck / bad / skip"""
    out = ""
    for _try in range(3):
        try:
            out = bridge_cmd(f"forceset {setname} {index}", timeout=60)
            break
        except Exception:
            if _try == 2:
                return "skip", None, "forceset 超时"
            time.sleep(2)

    if "ERR" in out:
        return "skip", None, out.strip()[:50]
    picked = [l.split("=", 1)[1] for l in out.splitlines() if l.startswith("picked=")]
    if not picked:
        return "skip", None, "no picked"
    pid = picked[0]
    time.sleep(1.2)
    bridge_cmd("reset")
    time.sleep(0.3)

    pv, w, h, grid = parse_view(bridge_cmd("view"))
    if not pv or not grid:
        return "skip", pid, "no board"
    total = int(pid.rsplit("-", 2)[1])

    for step in range(200):
        pv, w, h, grid = parse_view(bridge_cmd("view"))
        if not grid or "#" not in "".join("".join(r) for r in grid):
            break
        flags = sum(1 for r in grid for c in r if c == "F")
        unk = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
        remain = total - flags

        safe, mines = parse_hint(bridge_cmd("hint", timeout=25))
        safe = [c for c in safe if 0 <= c[1] < h and 0 <= c[0] < w and grid[c[1]][c[0]] == "#"]
        mines = [c for c in mines if 0 <= c[1] < h and 0 <= c[0] < w and grid[c[1]][c[0]] == "#"]

        # 注意：某些变体（如 [2E] 加密）的实际雷数 != 规则文本里的「总雷数」
        #（实测 27 vs 20），所以 total 变成负数时说明它不可信，
        # 此时不再用「全局雷数」兜底，只信 hint。
        total_reliable = remain >= 0
        if not safe and not mines and total_reliable:
            if remain == 0:
                safe = list(unk)
            elif remain == len(unk):
                mines = list(unk)

        if not safe and not mines:
            bridge_cmd("autofinish", timeout=20)
            pv2, _, _, g2 = parse_view(bridge_cmd("view"))
            if g2 and "#" not in "".join("".join(r) for r in g2):
                bridge_cmd("finish", timeout=20)
                return "ok", pid, f"{step}轮+autofinish"
            return "stuck", pid, f"剩{len(unk)}格/{remain}雷"

        for (x, y) in sorted(mines):
            bridge_cmd(f"flag {x} {y}")
        for (x, y) in sorted(safe):
            o = bridge_cmd(f"click {x} {y}")
            if "bomb" in o.lower():
                return "bad", pid, f"踩雷({x},{y})"

    # 收尾：必须调 finish 才写存档
    pv, w, h, grid = parse_view(bridge_cmd("view"))
    if grid and "#" not in "".join("".join(r) for r in grid):
        out = bridge_cmd("finish", timeout=20)
        if "Win()" in out or "IsFinished=True" in out:
            return "ok", pid, "通关+finish"
        return "stuck", pid, "已翻完但 finish 失败"
    return "stuck", pid, "超轮数"


def main():
    p, n, ok = launch(GAME)
    if not ok:
        raise SystemExit("桥接未就绪")
    print("bridge ok", flush=True)

    stats = {"ok": 0, "stuck": 0, "bad": 0, "skip": 0}
    problems = []
    t_start = time.time()
    try:
        for _ in range(40):
            time.sleep(0.4)
            if "count=0" not in bridge_cmd("sets"):
                break

        for v in VARIANTS:
            line = []
            for size in SIZES:
                setname = f"[{v}]{size}x{size}"
                got = 0
                idx = 0
                tried = 0
                while got < PER_SET and tried < PER_SET + 6:
                    res, pid, why = play_one(setname, idx)
                    tried += 1
                    idx += 1
                    stats[res] += 1
                    if res == "ok":
                        got += 1
                    elif res in ("stuck", "bad"):
                        problems.append((setname, pid, res, why))
                line.append(f"{size}x{size}:{got}/{PER_SET}")
            print(f"[{v}]  " + "  ".join(line), flush=True)
    finally:
        dur = time.time() - t_start
        print("\n" + "=" * 60, flush=True)
        print(f"通关 {stats['ok']}  卡住 {stats['stuck']}  "
              f"踩雷 {stats['bad']}  跳过 {stats['skip']}   用时 {dur/60:.1f} 分钟",
              flush=True)
        if problems:
            print("有问题的关卡:", flush=True)
            for x in problems[:20]:
                print("  ", x, flush=True)
        p.kill()


if __name__ == "__main__":
    main()
