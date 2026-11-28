#!/usr/bin/env python3
"""给 1 代和 2 代都构建注入后的程序集。

前置：
  - 已解包游戏 pck 到 mv1/ 和 mv2/（含 .mono/assemblies/Release/*.dll）
  - 已构建 AIBridge.dll（见 build_bridge.py）

产物：
  work/injected_gen1.dll  <- 1 代 Minesweeper Variants.dll 注入版
  work/injected_gen2.dll  <- 2 代 Minesweeper Variants 2.dll 注入版

用法: python build_both.py
"""
import os
import pathlib
import shutil
import subprocess

REPO = pathlib.Path(__file__).resolve().parent.parent
WORK = REPO / "work"
BRIDGE = WORK / "AIBridge.dll"
INJECT_SRC = REPO / "tools" / "inject_src"

DOTNET = shutil.which("dotnet") or r"C:\Program Files\dotnet\dotnet.exe"


def build_injected(src_dll, out_dll):
    cmd = [DOTNET, "run", "--project", str(INJECT_SRC),
           "--", str(src_dll), str(BRIDGE), str(out_dll)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(r.stdout.strip())
    if r.returncode != 0:
        print(r.stderr[-2000:])
        raise SystemExit("注入失败: " + str(src_dll))


def main():
    WORK.mkdir(exist_ok=True)
    if not BRIDGE.exists():
        raise SystemExit("缺少 %s，请先运行 build_bridge.py" % BRIDGE)

    jobs = [
        ("1", REPO / "mv1" / ".mono" / "assemblies" / "Release" / "Minesweeper Variants.dll",
         WORK / "injected_gen1.dll"),
        ("2", REPO / "mv2" / ".mono" / "assemblies" / "Release" / "Minesweeper Variants 2.dll",
         WORK / "injected_gen2.dll"),
    ]
    for ver, src, out in jobs:
        if not src.exists():
            raise SystemExit("缺少 %s 代原始程序集: %s（请先解包 pck）" % (ver, src))
        print("=== %s 代 ===" % ver)
        build_injected(src, out)
        print("-> %s" % out)


if __name__ == "__main__":
    main()
