#!/usr/bin/env python3
"""编译 AIBridge.dll。

关键点：必须引用【游戏自带】的 .NET 4.x 程序集来编译。
如果引用 .NET 10 的 mscorlib，生成的程序集引用的是 10.0.0.0，
而游戏跑在 Mono 6.12（.NET 4.x）上，加载时会报
  System.Console 10.0.0.0 / System.Private.CoreLib 10.0.0.0 not found

前置：把游戏 pck 解包到 mv1/（需要其中的 .mono/assemblies/Release/*.dll）
用法: python build_bridge.py
"""
import glob
import os
import pathlib
import shutil
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
REFS = REPO / "mv1" / ".mono" / "assemblies" / "Release"
OUT = REPO / "work" / "AIBridge.dll"
SRC = REPO / "tools" / "bridge_src" / "*.cs"

DOTNET = shutil.which("dotnet") or r"C:\Program Files\dotnet\dotnet.exe"


def find_csc():
    """找 Roslyn 的 csc.dll。优先用 dotnet --list-sdks 里最新的。"""
    r = subprocess.run([DOTNET, "--list-sdks"], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("找不到 dotnet SDK")
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    if not lines:
        raise SystemExit("dotnet 没有列出 SDK")
    ver, _, base = lines[-1].partition(" [")
    base = base.rstrip("]")
    csc = pathlib.Path(base) / ver / "Roslyn" / "bincore" / "csc.dll"
    if not csc.exists():
        raise SystemExit("找不到 csc.dll: %s" % csc)
    return str(csc)


def main():
    if not REFS.exists():
        raise SystemExit("缺少游戏程序集目录: %s（请先解包 pck 到 mv1/）" % REFS)
    srcs = glob.glob(str(SRC))
    if not srcs:
        raise SystemExit("找不到源码: %s" % SRC)

    OUT.parent.mkdir(exist_ok=True)
    args = [DOTNET, find_csc(), "/nologo", "/target:library", "/unsafe+", "/nostdlib+",
            "/out:" + str(OUT), "/debug-", "/langversion:7.3"]

    for n in ("mscorlib.dll", "System.dll", "System.Core.dll",
              "netstandard.dll", "GodotSharp.dll"):
        p = REFS / n
        if not p.exists():
            print("MISSING", n)
            sys.exit(1)
        args.append("/r:" + str(p))

    args.extend(srcs)
    r = subprocess.run(args, capture_output=True, text=True)
    print("exit", r.returncode)
    if r.stdout.strip():
        print(r.stdout[-3000:])
    if r.stderr.strip():
        print(r.stderr[-3000:])
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()
