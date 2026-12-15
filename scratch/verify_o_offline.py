"""离线验证 [O]：从谜题库跑盘面，不启动游戏。

用法：
    python scratch/verify_o_offline.py [每尺寸个数]   # 默认 30（=120 局）

判定标准（与 [T] 一致）：
  - 任何一次误判（把雷判安全 / 把安全判雷）立即报错并中止
  - 推到底算通关，中途推不动算卡住
"""
import argparse
import os
import pathlib
import re
import sys
import time

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "solvers"))
import osolve

PUZZLE_FILE = pathlib.Path(os.environ.get(
    "AIBRIDGE_PUZZLE",
    str(REPO / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt")))
PAT = re.compile(r"\[O\](\d+)x(\d+)-(\d+)-\d+")
DIRS8 = [(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dx, dy) != (0, 0)]


def load_puzzles(per_size=30):
    """按尺寸各取 per_size 个（题库按尺寸分块，不能直接取前 N 条）。"""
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


def render(truth, state, w, h):
    """按桥接 view 的口径渲染。已翻开的线索格算出数字。"""
    g = []
    for y in range(h):
        row = []
        for x in range(w):
            st = state[y][x]
            if st in "#FQ":
                row.append(st)
            elif st == "O":
                n = sum(1 for dx, dy in DIRS8
                        if 0 <= x + dx < w and 0 <= y + dy < h and truth[y + dy][x + dx])
                row.append(str(n))
            else:
                row.append("_")
        g.append(row)
    return g


def initial_state(body, w, h):
    return [["#" if "a" <= body[y * w + x] <= "z" else body[y * w + x]
             for x in range(w)] for y in range(h)]


def truth_of(body, w, h):
    return [[body[y * w + x] == "f" for x in range(w)] for y in range(h)]


def play_one(body, w, h, total, budget=60.0, total_budget=200.0, solve_fn=None):
    solve_fn = solve_fn or osolve.solve
    truth = truth_of(body, w, h)
    state = initial_state(body, w, h)
    reveals = flags = rounds = 0
    t_start = time.time()

    for _ in range(200):
        grid = render(truth, state, w, h)
        left = [(x, y) for y in range(h) for x in range(w) if state[y][x] == "#"]
        if not left:
            return {"won": True, "reveals": reveals, "flags": flags,
                    "rounds": rounds, "t": time.time() - t_start}

        remaining = total_budget - (time.time() - t_start)
        if remaining <= 0:
            return {"timeout": True, "rounds": rounds, "left": len(left),
                    "t": time.time() - t_start}

        m, s = solve_fn(grid, w, h, total, budget=budget,
                        total_budget=min(budget * 3, 90, remaining), per_cell=2.0)
        rounds += 1

        for (x, y) in m:
            if not truth[y][x]:
                return {"error": f"误判成雷 {x},{y}（实际安全）", "grid": grid}
        for (x, y) in s:
            if truth[y][x]:
                return {"error": f"误判成安全 {x},{y}（实际是雷）", "grid": grid}

        m = {c for c in m if state[c[1]][c[0]] == "#"}
        s = {c for c in s if state[c[1]][c[0]] == "#"}
        if not m and not s:
            if time.time() - t_start >= total_budget:
                return {"timeout": True, "rounds": rounds, "left": len(left),
                        "t": time.time() - t_start}
            return {"stuck": True, "rounds": rounds, "reveals": reveals,
                    "flags": flags, "left": len(left), "grid": grid,
                    "t": time.time() - t_start}

        for (x, y) in m:
            state[y][x] = "F"
            flags += 1
        for (x, y) in s:
            if truth[y][x]:
                return {"error": f"踩雷 {x},{y}", "rounds": rounds}
            state[y][x] = "O" if body[y * w + x] == "o" else "Q"
            reveals += 1
    return {"error": "轮次耗尽", "rounds": rounds}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("per_size", nargs="?", type=int, default=30)
    parser.add_argument("--ids", nargs="+", help="仅跑指定的谜题编号")
    parser.add_argument("--solver", choices=("default", "legacy", "cuts"), default="default")
    parser.add_argument("--budget", type=float, default=60.0)
    parser.add_argument("--total-budget", type=float, default=200.0)
    args = parser.parse_args()
    if args.per_size <= 0 or args.budget <= 0 or args.total_budget <= 0:
        parser.error("样本数和时间预算必须大于0")
    puzzles = load_puzzles(300 if args.ids else args.per_size)
    if args.ids:
        wanted = set(args.ids)
        puzzles = [p for p in puzzles if p[0] in wanted]
        missing = wanted - {p[0] for p in puzzles}
        if missing:
            parser.error("题库中没有: " + ", ".join(sorted(missing)))
    solve_fn = (getattr(osolve, "solve_cegar") if args.solver == "cuts"
                else getattr(osolve, "solve_distance", osolve.solve) if args.solver == "legacy"
                else osolve.solve)
    print(f"载入 {len(puzzles)} 个纯 [O] 盘面，solver={args.solver}，"
          f"每盘预算={args.total_budget:g}s\n", flush=True)

    stats = {"won": 0, "stuck": 0, "error": 0, "timeout": 0}
    bad = []
    t0 = time.time()
    for i, (pid, w, h, total, body) in enumerate(puzzles, 1):
        try:
            r = play_one(body, w, h, total, args.budget, args.total_budget, solve_fn)
        except Exception as e:
            import traceback
            stats["error"] += 1
            print(f"💥 {pid}: 异常 {type(e).__name__}: {e}", flush=True)
            traceback.print_exc()
            raise SystemExit(1) from e
        if r.get("error"):
            stats["error"] += 1
            bad.append((pid, r))
            print(f"❌ {pid}: {r['error']}", flush=True)
            break
        elif r.get("timeout"):
            stats["timeout"] += 1
            print(f"⏰ {pid}: 超时，第 {r['rounds']} 轮，剩 {r['left']} 格 "
                  f"（{r['t']:.0f}s）", flush=True)
        elif r.get("stuck"):
            stats["stuck"] += 1
            print(f"⏸  {pid}: 卡在第 {r['rounds']} 轮，剩 {r['left']} 格，"
                  f"已翻 {r['reveals']} 旗 {r['flags']}（{r['t']:.0f}s）", flush=True)
        else:
            stats["won"] += 1
            print(f"✅ {pid}: {r['rounds']} 轮，{r['t']:.3f}s", flush=True)
            if i % 10 == 0:
                el = time.time() - t0
                print(f"  … {i}/{len(puzzles)}  通关 {stats['won']} "
                      f"卡住 {stats['stuck']} 超时 {stats['timeout']} "
                      f"错 {stats['error']}  {el:.0f}s", flush=True)

    print(f"\n{'='*60}")
    print(f"总计 {sum(stats.values())}/{len(puzzles)}   通关 {stats['won']}   卡住 {stats['stuck']}   "
          f"超时 {stats['timeout']}   误判 {stats['error']}")
    print(f"耗时 {time.time()-t0:.1f}s")
    if bad:
        pid, r = bad[0]
        print(f"\n首个错误：{pid} {r['error']}")
        for row in r.get("grid", []):
            print("  " + "".join(row))
    if stats["error"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
