#!/usr/bin/env python3
"""给 14种扫雷变体 1 代 / 2 代安装 AIBridge。

两代结构相同（同一个 Godot 3.4.5 Mono 引擎、同名类），差异只有：
  - 主程序集文件名：'Minesweeper Variants.dll' / 'Minesweeper Variants 2.dll'
  - pck 内路径

用法：
    python patch_game.py <游戏目录>
"""
import hashlib
import os
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

BRIDGE_DLL = os.path.join(ROOT, "work", "AIBridge.dll")
WORK = os.path.join(ROOT, "work")

# 已知的两代主程序集路径
ASSEMBLY_CANDIDATES = [
    "res://.mono/assemblies/Release/Minesweeper Variants 2.dll",
    "res://.mono/assemblies/Release/Minesweeper Variants.dll",
]


def read_pck(path):
    with open(path, "rb") as f:
        data = f.read()
    assert data[:4] == b"GDPC", "不是 Godot pck"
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


def detect(game_dir):
    """判断是 1 代还是 2 代，返回 (版本号, 主程序集路径)。"""
    pck = os.path.join(game_dir, "MineVar.pck")
    if not os.path.exists(pck):
        raise SystemExit("找不到 " + pck)
    _, ents = read_pck(pck)
    names = {e[0] for e in ents}
    for cand in ASSEMBLY_CANDIDATES:
        if cand in names:
            ver = "2" if " 2.dll" in cand else "1"
            return ver, cand
    raise SystemExit("无法识别版本（找不到主程序集）")


def inject(game_dir, ver, asm_path):
    """把注入过的程序集写回 pck，并放入桥接 DLL。"""
    injected = os.path.join(WORK, "injected_gen{}.dll".format(ver))
    if not os.path.exists(injected):
        raise SystemExit("缺少注入产物: {}（先运行 build_both.py）".format(injected))

    pck = os.path.join(game_dir, "MineVar.pck")
    data, ents = read_pck(pck)
    with open(injected, "rb") as f:
        blob = f.read()

    hit = 0
    for e in ents:
        if e[0] == asm_path:
            e[1] = blob
            e[2] = hashlib.md5(blob).digest()
            hit += 1
    if hit != 1:
        raise SystemExit("pck 里没找到 " + asm_path)

    with open(pck, "wb") as f:
        f.write(build_pck(data[:84], ents))

    shutil.copy2(BRIDGE_DLL, os.path.join(game_dir, "AIBridge.dll"))
    return True


def main():
    if len(sys.argv) < 2:
        raise SystemExit("用法: python patch_game.py <游戏目录>")
    game = sys.argv[1]

    ver, asm = detect(game)
    print("识别为 {} 代，主程序集: {}".format(ver, asm))

    # 先备份原 pck
    bak_dir = os.path.join(ROOT, "_backup", "steam_orig_{}".format(ver))
    os.makedirs(bak_dir, exist_ok=True)
    bak = os.path.join(bak_dir, "MineVar.pck")
    if not os.path.exists(bak):
        shutil.copy2(os.path.join(game, "MineVar.pck"), bak)
        print("已备份原始 pck ->", bak)

    inject(game, ver, asm)
    print("安装完成 ->", game)
    print("  替换:", asm.split("/")[-1])
    print("  新增: AIBridge.dll")


if __name__ == "__main__":
    main()
