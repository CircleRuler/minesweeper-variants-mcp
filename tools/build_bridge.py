#!/usr/bin/env python3
"""使用游戏自带的 Mono/.NET 4.x 参考程序集构建 AIBridge.dll。"""
import argparse
import glob
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "game_data" / "_bridge" / "AIBridge.dll"
SOURCE_DIR = ROOT / "tools" / "bridge_src"
DOTNET = shutil.which("dotnet") or r"C:\Program Files\dotnet\dotnet.exe"


def find_csc():
    result = subprocess.run([DOTNET, "--list-sdks"], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError("找不到 dotnet SDK: " + result.stderr.strip())
    for line in reversed(result.stdout.splitlines()):
        version, separator, base = line.strip().partition(" [")
        if not separator:
            continue
        csc = Path(base.rstrip("]")) / version / "Roslyn" / "bincore" / "csc.dll"
        if csc.is_file():
            return csc
    raise RuntimeError("dotnet SDK 中找不到 Roslyn csc.dll")


def build(generation="1", output=OUTPUT):
    refs = ROOT / "game_data" / ("mv" + str(generation)) / ".mono" / "assemblies" / "Release"
    if not refs.is_dir():
        raise ValueError("缺少游戏程序集目录: %s（先解包对应代的原版 PCK）" % refs)
    sources = sorted(SOURCE_DIR.glob("*.cs"))
    if not sources:
        raise ValueError("找不到桥接源码: " + str(SOURCE_DIR))
    required = ("mscorlib.dll", "System.dll", "System.Core.dll", "netstandard.dll", "GodotSharp.dll")
    missing = [name for name in required if not (refs / name).is_file()]
    if missing:
        raise ValueError("游戏参考程序集不完整: " + ", ".join(missing))

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(suffix=".dll", dir=output.parent)
    os.close(fd)
    temporary = Path(temp_name)
    try:
        command = [str(DOTNET), str(find_csc()), "/nologo", "/target:library", "/unsafe+",
                   "/nostdlib+", "/out:" + str(temporary), "/debug-", "/langversion:7.3"]
        command.extend("/r:" + str(refs / name) for name in required)
        command.extend(str(source) for source in sources)
        result = subprocess.run(command, capture_output=True, text=True)
        if result.stdout.strip():
            print(result.stdout[-3000:])
        if result.returncode:
            raise RuntimeError(result.stderr[-3000:] or "C# 编译失败")
        os.replace(temporary, output)
        print("桥接已编译:", output)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation", choices=("1", "2"), default="1",
                        help="选取游戏原生参考程序集版本（默认 1）")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    try:
        build(args.generation, args.output)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, "编译失败: %s\n" % exc)


if __name__ == "__main__":
    main()
