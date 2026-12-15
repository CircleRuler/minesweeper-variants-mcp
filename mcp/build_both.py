#!/usr/bin/env python3
"""离线构建注入器，再从原版程序集生成 injected_gen1/2.dll 与校验清单。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = ROOT / "game_data" / "_bridge" / "AIBridge.dll"
DOTNET = shutil.which("dotnet") or r"C:\Program Files\dotnet\dotnet.exe"
PROJECT = ROOT / "tools" / "inject_src" / "inject.csproj"
INJECTOR = PROJECT.parent / "bin" / "Release" / "net10.0" / "aiinject.dll"
WORK = ROOT / "game_data" / "work"


def run(command):
    cli_home = WORK / ".dotnet_cli_home"
    cli_home.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["DOTNET_CLI_HOME"] = str(cli_home)
    env["DOTNET_SKIP_FIRST_TIME_EXPERIENCE"] = "1"
    env["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
    result = subprocess.run([str(p) for p in command], capture_output=True, text=True, env=env)
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "命令失败: " + str(command))


def build_injector(no_build=False):
    if no_build:
        if not INJECTOR.is_file():
            raise ValueError("--no-build 需要已有注入器；请先不带此选项运行 mcp/build_both.py")
        return
    cecil = ROOT / "game_data" / "tools" / "Mono.Cecil.dll"
    if not cecil.is_file():
        raise ValueError("缺少本地依赖: " + str(cecil))
    # 项目只有本地 Reference；指定空源，首次生成 assets 也不访问网络。
    source = WORK / "empty-nuget"
    source.mkdir(parents=True, exist_ok=True)
    run([DOTNET, "restore", PROJECT, "--source", source, "--ignore-failed-sources"])
    run([DOTNET, "build", PROJECT, "--no-restore", "--configuration", "Release", "--nologo"])


def build_injected(src_dll, out_dll, generation):
    src, out = Path(src_dll), Path(out_dll)
    out.parent.mkdir(parents=True, exist_ok=True)
    source_hash = hashlib.sha256(src.read_bytes()).hexdigest()
    previous = []
    manifest_path = out.with_suffix(".json")
    if out.is_file() and manifest_path.is_file():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if old.get("source_sha256") == source_hash and old.get("generation") == str(generation):
            previous = old.get("previous_injected_sha256", []) + [old["injected_sha256"]]
    fd, temporary = tempfile.mkstemp(suffix=".dll", dir=out.parent)
    os.close(fd)
    temporary = Path(temporary)
    try:
        run([DOTNET, INJECTOR, src, "AIBridge.dll", temporary])
        blob = temporary.read_bytes()
        manifest = {"format_version": 1, "generation": str(generation),
                    "target": "res://.mono/assemblies/Release/" + src.name,
                    "loader": "game-executable-directory", "source_sha256": source_hash,
                    "injected_sha256": hashlib.sha256(blob).hexdigest(),
                    "previous_injected_sha256": sorted(set(previous))}
        os.replace(temporary, out)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation", choices=("1", "2"), action="append",
                        help="仅构建指定代数；默认构建两代，可重复传入")
    parser.add_argument("--no-build", action="store_true", help="复用已构建的 Release 注入器")
    args = parser.parse_args()
    try:
        if not BRIDGE.is_file():
            raise ValueError("缺少桥接 DLL，请先运行 tools/build_bridge.py")
        jobs = []
        for gen in args.generation or ("1", "2"):
            name = "Minesweeper Variants%s.dll" % (" 2" if gen == "2" else "")
            src = ROOT / "game_data" / ("mv" + gen) / ".mono" / "assemblies" / "Release" / name
            if not src.is_file():
                raise ValueError("缺少 %s 代原版程序集: %s" % (gen, src))
            jobs.append((gen, src, WORK / ("injected_gen%s.dll" % gen)))
        build_injector(args.no_build)
        for gen, src, out in jobs:
            print("=== %s 代 ===" % gen)
            build_injected(src, out, gen)
            print("->", out)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, "构建失败: %s\n" % exc)


if __name__ == "__main__":
    main()
