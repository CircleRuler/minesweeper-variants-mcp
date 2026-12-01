"""离线全量验证：从谜题库直接跑 [T] 的 1200 个盘面，不启动游戏。

做法：
  1) 从 all_puzzles_dedup.txt 取所有纯 [T] 盘面
  2) 按游戏 GetInitialState 的规则还原初始可见状态
       小写字母 -> '#'（未翻开）
       大写字母 -> 原字符（已翻开）
  3) 渲染成桥接 view 的格式（已翻开的 'O' 换成数字），喂给 tsolve
  4) 每步核对：求解器说「必是雷 / 必安全」的格子必须和答案盘面一致
  5) 一路推到底，统计能不打挂、能推完的比例

任何一次误判（把雷判成安全、或把安全判成雷）都会立刻打印并中止该盘。
"""
import os
import pathlib
import re
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "solvers"))
import tsolve

# 谜题库不在仓库里（它是游戏本体资源），需要指定解包后的路径。
# 默认找仓库旁边的 game_data/mv1，可用环境变量 AIBRIDGE_PUZZLE 覆盖。
PUZZLE_FILE = pathlib.Path(
    os.environ.get("AIBRIDGE_PUZZLE",
                   str(REPO / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt")))
PAT = re.compile(r"\[T\](\d+)x(\d+)-(\d+)-\d+")

DIRS8 = [(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dx, dy) != (0, 0)]


def load_puzzles(per_size=30):
    """按尺寸各取 per_size 个（默认 5x5/6x6/7x7/8x8 各 30 = 120 个）。

    题库是按尺寸分块排列的，直接取前 120 条会全是 5x5，
    所以必须按尺寸分别计数。
    """
    buckets = {}
    for ln in open(PUZZLE_FILE, encoding="utf-8"):
        p = ln.rstrip("\n").split("\t")
        if len(p) < 2:
            continue
        m = PAT.fullmatch(p[0])
        if not m:
            continue
        w, h, mines = int(m.group(1)), int(m.group(2)), int(m.group(3))
        body = p[1]
        if len(body) != w * h:
            continue
        b = buckets.setdefault((w, h), [])
        if len(b) < per_size:
            b.append((p[0], w, h, mines, body))
    out = []
    for k in sorted(buckets):
        out.extend(buckets[k])
    return out


def clue_number(raw, w, h):
    """游戏 GetClueNumber 对 'O' 的口径：8 邻域雷数。"""
    return sum(1 for dx, dy in DIRS8
               if 0 <= raw[1] + dy < h and 0 <= raw[0] + dx < w
               ) if False else None


def render(truth, state, w, h):
    """按桥接 view 的口径渲染可见盘面。

    truth[y][x] : True 表示是雷
    state[y][x] : '#' 未翻开 / 'F' 旗 / 'Q' 问号 / 其它=已翻开
    已翻开的格子若本身是线索格（原料字符是大写 O），显示成数字。
    """
    grid = []
    for y in range(h):
        row = []
        for x in range(w):
            st = state[y][x]
            if st in "#FQ":
                row.append(st)
            else:
                n = 0
                for dx, dy in DIRS8:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h and truth[ny][nx]:
                        n += 1
                row.append(str(n) if st == "O" else "_")
        grid.append(row)
    return grid


def initial_state(body, w, h):
    """游戏 GetInitialState：小写 -> '#'，大写原样。"""
    state = []
    for y in range(h):
        row = []
        for x in range(w):
            c = body[y * w + x]
            row.append("#" if ("a" <= c <= "z") else c)
        state.append(row)
    return state


def truth_of(body, w, h):
    return [[body[y * w + x] == "f" for x in range(w)] for y in range(h)]


def check(grid, truth, mine, safe, w, h):
    """核对求解器结论。返回错误描述或 None。"""
    for (x, y) in mine:
        if not truth[y][x]:
            return f"误判成雷 {x},{y}（实际安全）"
    for (x, y) in safe:
        if truth[y][x]:
            return f"误判成安全 {x},{y}（实际是雷）"
    return None


def play_one(body, w, h, total):
    truth = truth_of(body, w, h)
    state = initial_state(body, w, h)

    reveals = flags = rounds = 0
    for _ in range(200):
        grid = render(truth, state, w, h)
        # 全部未知格都解决掉 = 通关
        left = [(x, y) for y in range(h) for x in range(w) if state[y][x] == "#"]
        if not left:
            return {"won": True, "reveals": reveals, "flags": flags, "rounds": rounds}

        t0 = time.time()
        mine, safe = tsolve.solve(grid, w, h, total)
        dt = time.time() - t0
        rounds += 1

        err = check(grid, truth, mine, safe, w, h)
        if err:
            return {"error": err, "grid": grid, "rounds": rounds}
        if dt > 30:
            return {"error": f"单轮耗时 {dt:.1f}s（太慢）", "rounds": rounds}

        mine = {c for c in mine if state[c[1]][c[0]] == "#"}
        safe = {c for c in safe if state[c[1]][c[0]] == "#"}
        if not mine and not safe:
            return {"stuck": True, "rounds": rounds, "reveals": reveals,
                    "flags": flags, "left": len(left), "grid": grid}

        for (x, y) in mine:
            state[y][x] = "F"
            flags += 1
        for (x, y) in safe:
            if truth[y][x]:
                return {"error": f"踩雷 {x},{y}", "rounds": rounds}
            state[y][x] = "O" if body[y * w + x] == "o" else "Q"
            reveals += 1
    return {"error": "轮次耗尽", "rounds": rounds}


def main():
    # 默认 5x5/6x6/7x7/8x8 各 30 个 = 120 个（用户指定口径，别跑满 1200）
    per_size = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    puzzles = load_puzzles(per_size)
    print(f"载入 {len(puzzles)} 个纯 [T] 盘面（每尺寸 {per_size} 个）\n", flush=True)

    stats = {"won": 0, "stuck": 0, "error": 0}
    bad = []
    t0 = time.time()
    for i, (pid, w, h, total, body) in enumerate(puzzles, 1):
        r = play_one(body, w, h, total)
        if r.get("error"):
            stats["error"] += 1
            bad.append((pid, r))
            print(f"❌ {pid}: {r['error']}", flush=True)
        elif r.get("stuck"):
            stats["stuck"] += 1
            print(f"⏸  {pid}: 卡在第 {r['rounds']} 轮，"
                  f"剩 {r['left']} 格，已翻 {r['reveals']} 旗 {r['flags']}", flush=True)
        else:
            stats["won"] += 1
            if i % 50 == 0:
                el = time.time() - t0
                print(f"  … {i}/{len(puzzles)}  通关 {stats['won']} "
                      f"卡住 {stats['stuck']} 错 {stats['error']}  {el:.0f}s", flush=True)

    print(f"\n{'='*60}")
    print(f"总计 {len(puzzles)}   通关 {stats['won']}   "
          f"卡住 {stats['stuck']}   误判/报错 {stats['error']}")
    print(f"耗时 {time.time()-t0:.1f}s")
    if bad:
        print("\n首个错误详情：")
        pid, r = bad[0]
        print(pid, r["error"])
        for row in r.get("grid", []):
            print("  " + "".join(row))


if __name__ == "__main__":
    main()
