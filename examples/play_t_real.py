"""在真实游戏里跑一局 1 代 [T]（无三连），全走桥接、不用 hint。

用法：
    python scratch/play_t_real.py             # 默认 [T]7x7
    python scratch/play_t_real.py [T]8x8

验证点：
  1. rules 文本能被 is_no_triple 正确识别
  2. tsolve 在真实盘面（含 GetClueNumber 算出来的数字）上给出的结论不出错
  3. 整局能通关且不踩雷
"""
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "mcp"))
sys.path.insert(0, os.path.join(REPO, "solvers"))

from launcher import launch, bridge_cmd
from play_variant import parse_view, show, is_no_triple
import tsolve

GAME = r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants"


def main():
    setname = sys.argv[1] if len(sys.argv) > 1 else "[T]7x7"
    p, n, ok = launch(GAME)
    print(f"bridge={ok} alerts={n}", flush=True)
    if not ok:
        print("桥接未就绪")
        return

    try:
        for _ in range(40):
            time.sleep(0.4)
            if "count=0" not in bridge_cmd("sets"):
                break

        out = bridge_cmd(f"forceset {setname}")
        print(out.strip()[:200], flush=True)
        time.sleep(1.2)

        rules = bridge_cmd("rules")
        no_triple = is_no_triple(rules)
        print(f"is_no_triple={no_triple}", flush=True)
        for ln in rules.splitlines():
            if ln.startswith("["):
                print("   ", ln, flush=True)
        if not no_triple:
            print("⚠ 这个集合没被判成 [T]，脚本仍继续但结果仅供参考")

        pid, w, h, grid = parse_view(bridge_cmd("view"))
        total = int(pid.rsplit("-", 2)[1]) if pid and pid.count("-") >= 2 else 0
        print(f"\n关卡 {pid}  {w}x{h}  雷数 {total}", flush=True)
        show(grid, "开局")

        revealed = flagged = 0
        prev = None
        for step in range(300):
            pid, w, h, grid = parse_view(bridge_cmd("view"))
            sig = "".join("".join(r) for r in grid)
            if "#" not in sig:
                print("\n✅ 通关", flush=True)
                break
            if sig == prev:
                print(f"[{step}] 无进展，停", flush=True)
                break
            prev = sig

            t0 = time.time()
            mine, safe = tsolve.solve(grid, w, h, total)
            dt = time.time() - t0
            mine = {c for c in mine if grid[c[1]][c[0]] == "#"}
            safe = {c for c in safe if grid[c[1]][c[0]] == "#"}

            if not mine and not safe:
                print(f"[{step}] 推不动（{dt:.1f}s）", flush=True)
                show(grid, "卡住")
                break

            for (x, y) in sorted(mine):
                bridge_cmd(f"flag {x} {y}")
                flagged += 1

            died = None
            for (x, y) in sorted(safe):
                r = bridge_cmd(f"click {x} {y}")
                revealed += 1
                low = r.lower()
                if "bomb" in low or "dead" in low or "boom" in low:
                    died = (x, y)
                    break
            if died:
                print(f"!! 推理错，踩雷于 {died}", flush=True)
                show(grid, "踩雷前")
                break

            print(f"  [{step}] 翻 {revealed} 旗 {flagged}  ({dt:.1f}s)", flush=True)

        pid, w, h, grid = parse_view(bridge_cmd("view"))
        won = "#" not in "".join("".join(r) for r in grid)
        print(f"\n{'✅ 通关' if won else '未通关'}：翻 {revealed} 旗 {flagged}", flush=True)
        show(grid, "最终")
        imp = bridge_cmd("imperfect")
        print("imperfect:", imp.strip()[:200], flush=True)
    finally:
        p.kill()


if __name__ == "__main__":
    main()
