#!/usr/bin/env python3
"""一键安装 AIBridge 到游戏目录。

它会：
  1. 复制一份游戏到目标目录（默认 ./deploy），不动 Steam 原文件
  2. 打包带有注入钩子的游戏程序集
  3. 放入 AIBridge.dll

依赖：已构建好的 work/injected2.dll 与 work/AIBridge.dll
"""

import os
import shutil
import struct
import sys
import hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

GAME = os.environ.get("AIBRIDGE_GAME_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\14 Minesweeper Variants")
VANILLA_PCK = os.path.join(ROOT, "work", "vanilla.pck")
INJECTED_DLL = os.path.join(ROOT, "work", "injected2.dll")
BRIDGE_DLL = os.path.join(ROOT, "work", "AIBridge.dll")
OUT_DIR = os.path.join(ROOT, "deploy")

TARGET = "res://.mono/assemblies/Release/Minesweeper Variants.dll"


def read_pck(path):
    with open(path, "rb") as f:
        data = f.read()
    assert data[:4] == b"GDPC", data[:4]
    cnt = struct.unpack_from("<I", data, 84)[0]
    off = 88
    ents = []
    for _ in range(cnt):
        plen = struct.unpack_from("<I", data, off)[0]; off += 4
        p = data[off:off + plen].decode("utf-8").rstrip("\x00"); off += plen
        o, s = struct.unpack_from("<QQ", data, off); off += 16
        md5 = data[off:off + 16]; off += 16
        ents.append([p, data[o:o + s], md5])
    return data, ents


def build_pck(header, ents, align=16):
    def pathblob(p):
        pb = p.encode("utf-8")
        pad = (-len(pb)) % 4
        return struct.pack("<I", len(pb) + pad) + pb + b"\x00" * pad

    dirlen = sum(len(pathblob(p)) + 32 for p, b, m in ents)
    cur = 88 + dirlen
    offs = []
    for p, b, m in ents:
        cur += (-cur) % align
        offs.append(cur)
        cur += len(b)

    out = bytearray(header)
    out += struct.pack("<I", len(ents))
    for (p, b, m), o in zip(ents, offs):
        out += pathblob(p)
        out += struct.pack("<Q", o) + struct.pack("<Q", len(b)) + m
    for (p, b, m), o in zip(ents, offs):
        out += b"\x00" * (o - len(out))
        out += b
    return bytes(out)


def main():
    for f in (VANILLA_PCK, INJECTED_DLL, BRIDGE_DLL):
        if not os.path.exists(f):
            raise SystemExit("缺少文件: " + f)

    os.makedirs(OUT_DIR, exist_ok=True)

    # 1) 复制游戏可执行文件与依赖
    for name in ("MineVar.exe", "csugar.dll", "steam_api64.dll"):
        shutil.copy2(os.path.join(GAME, name), os.path.join(OUT_DIR, name))
    with open(os.path.join(OUT_DIR, "steam_appid.txt"), "w") as f:
        f.write("1865060")

    # 2) 替换 pck 里的游戏程序集
    data, ents = read_pck(VANILLA_PCK)
    with open(INJECTED_DLL, "rb") as f:
        injected = f.read()
    hit = 0
    for e in ents:
        if e[0] == TARGET:
            e[1] = injected
            e[2] = hashlib.md5(injected).digest()
            hit += 1
    if hit != 1:
        raise SystemExit("没有在 pck 里找到目标程序集")
    with open(os.path.join(OUT_DIR, "MineVar.pck"), "wb") as f:
        f.write(build_pck(data[:84], ents))

    # 3) 放入桥接 DLL（由注入的钩子用 Assembly.LoadFrom 加载）
    shutil.copy2(BRIDGE_DLL, os.path.join(OUT_DIR, "AIBridge.dll"))

    print("安装完成 ->", OUT_DIR)
    print("接着运行: python launcher.py")


if __name__ == "__main__":
    main()
