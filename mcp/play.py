#!/usr/bin/env python3
"""启动游戏 + 桥接，然后进入交互式 REPL，方便直接调指令。

用法：
    python play.py            # 启动并进入交互模式
    python play.py --no-launch  # 游戏已在运行，只连桥接
"""
import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from launcher import launch, bridge_cmd, bridge_ready


def main():
    if "--no-launch" not in sys.argv:
        print("启动游戏中…")
        proc, dismissed, ok = launch(verbose=True)
        if not ok:
            print("桥接未就绪，请检查游戏目录")
            return 1
        print("桥接就绪（关掉了 %d 个告警框）" % dismissed)
    else:
        proc = None
        if not bridge_ready():
            print("连不上桥接，游戏是不是没开？")
            return 1

    print("""
可用指令：
    scene            当前场景
    levels [过滤]    列出关卡集
    play [V]5x5      开始关卡
    state            读棋盘
    click X Y        翻开格子
    flag X Y         插旗
    reset            重来
    rules            规则说明
    hint             求解器提示
    quit             退出
""")

    while True:
        try:
            line = input("14mv> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line in ("quit", "exit", "q"):
            break
        try:
            out = bridge_cmd(line)
            # play 会切场景，等棋盘真正出现再读
            if line.startswith("play "):
                for _ in range(30):
                    time.sleep(0.3)
                    st = bridge_cmd("state")
                    if "ERR no PuzzleGrid" not in st:
                        bridge_cmd("reset")
                        break
                out = bridge_cmd("scene")
            print(out)
        except Exception as e:
            print("错误:", e)

    if proc is not None:
        if proc.poll() is None:
            proc.terminate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
