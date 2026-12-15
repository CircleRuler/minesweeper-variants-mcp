#!/usr/bin/env python3
"""复制完整的 1/2 代游戏到独立目录并安装桥接，不修改源游戏。"""
import argparse
import os
from pathlib import Path
import shutil
import secrets

from patch_game import prepare_patch

ROOT = Path(__file__).resolve().parent.parent
GAME = Path(r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants")
OUT_DIR = ROOT / "game_data" / "deploy"
APP_IDS = {"1": "1865060", "2": "2631960"}


def install(game_dir=GAME, out_dir=OUT_DIR, pck_path=None):
    source, target = Path(game_dir).resolve(), Path(out_dir).resolve()
    if not source.is_dir() or not (source / "MineVar.exe").is_file():
        raise ValueError("缺少源游戏 MineVar.exe: " + str(source))
    if source == target or source in target.parents or target in source.parents:
        raise ValueError("独立副本目录不能与源游戏重叠")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError("目标目录非空；请选择新目录，或用 patch_game.py 更新现有副本: " + str(target))
    plan = prepare_patch(pck_path or source / "MineVar.pck")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Python 3.15 的 mkdtemp 在 Windows 用 owner-only DACL。此目录最后会
    # 原子重命名为游戏副本，所以用普通 mkdir 继承目标父目录的访问权限。
    for _ in range(10):
        staging = target.parent / (".aibridge-install-" + secrets.token_hex(16))
        try:
            staging.mkdir(mode=0o777)
            break
        except FileExistsError:
            continue
    else:
        raise FileExistsError("无法创建唯一安装暂存目录: " + str(target.parent))
    try:
        # 包括 Godot Mono 运行时目录与 licenses，保留全部额外依赖。
        shutil.copytree(source, staging, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("MineVar.pck", "AIBridge.dll"))
        (staging / "MineVar.pck").write_bytes(plan["patched"])
        (staging / "AIBridge.dll").write_bytes(plan["bridge"])
        (staging / "steam_appid.txt").write_text(APP_IDS[plan["generation"]], encoding="ascii")
        had_empty_target = target.exists()
        if had_empty_target:
            target.rmdir()  # 只允许已经预检为空的目录。
        try:
            os.replace(staging, target)
        except BaseException:
            if had_empty_target:
                target.mkdir(exist_ok=True)
            raise
    finally:
        # 暂存路径由固定前缀和随机十六进制名组成，且必须仍位于目标父目录。
        if staging.exists() and staging.resolve().parent == target.parent:
            shutil.rmtree(staging)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path, default=GAME)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--pck", type=Path, help="可选：用原版备份包替代源目录内的 PCK")
    args = parser.parse_args()
    try:
        out = install(args.game_dir, args.out_dir, args.pck)
    except (OSError, ValueError) as exc:
        parser.exit(1, "安装失败: %s\n" % exc)
    print("安装完成 ->", out)
    print('接着运行: python mcp/launcher.py "%s"' % out)


if __name__ == "__main__":
    main()
