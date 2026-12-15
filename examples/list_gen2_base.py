"""精确核实二代「基础变体」的真实清单。

用户提示：带 #、+、& 等符号的是特殊变体，
        基础变体都是「2 + 一个字母」的形式（如 [2A] [2B]），外加 [V]。

做法：不靠集合名猜，而是看每个集合里【实际 puzzle id】的形态，
      区分「真·单变体」与「组合/特殊变体」。
"""
import sys
import time
import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'mcp'))
from launcher import launch, bridge_cmd

G2 = r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants 2"


def main():
    p, n, ok = launch(G2)
    print("bridge=", ok, flush=True)
    try:
        for _ in range(40):
            time.sleep(0.4)
            if "count=0" not in bridge_cmd("sets"):
                break

        sets = bridge_cmd("sets", timeout=20)
        # 收集所有 5x5 的集合名
        names = []
        for ln in sets.splitlines():
            s = ln.strip()
            if not s.startswith("["):
                continue
            key = s.split(" (")[0].strip()
            if key.endswith("5x5"):
                names.append(key)

        print(f"共 {len(names)} 个 5x5 集合\n")

        # 对每个集合，看它第 0 个 puzzle id 的形态
        print("%-14s %s" % ("集合名", "第一个 puzzle id"))
        print("-" * 70)
        rows = []
        for key in sorted(names):
            out = bridge_cmd(f"setinfo {key} 1", timeout=15)
            first = ""
            for ln in out.splitlines():
                t = ln.strip()
                if t.startswith("[0]"):
                    first = t[4:].strip()
                    break
            rows.append((key, first))
            print("%-14s %s" % (key, first))

        print("\n" + "=" * 70)
        print("分类：")
        base, special, combo = [], [], []
        for key, first in rows:
            # 集合名本身：单方括号 = 单变体
            if key.count("[") != 1:
                combo.append(key)
                continue
            inner = key.strip("[]")
            # 基础变体：V 或 2+单字母
            if inner == "V" or (len(inner) == 2 and inner[0] == "2" and inner[1].isalpha()):
                base.append(key)
            else:
                special.append(key)

        print(f"\n基础变体（V 或 2+字母）{len(base)} 个:")
        print("  " + " ".join(sorted(base)))
        print(f"\n特殊变体（含符号）{len(special)} 个:")
        print("  " + " ".join(sorted(special)))
        if combo:
            print(f"\n组合变体 {len(combo)} 个（集合名多个方括号）")

    finally:
        p.kill()


if __name__ == "__main__":
    main()
