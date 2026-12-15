#!/usr/bin/env python3
"""安装 1/2 代桥接。预检全部产物，保留原包，再以同目录临时文件替换。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile

ROOT = Path(__file__).resolve().parent.parent
BRIDGE_DLL = ROOT / "game_data" / "_bridge" / "AIBridge.dll"
WORK = ROOT / "game_data" / "work"
ASSEMBLY_CANDIDATES = [
    "res://.mono/assemblies/Release/Minesweeper Variants 2.dll",
    "res://.mono/assemblies/Release/Minesweeper Variants.dll",
]


def sha256(blob):
    return hashlib.sha256(blob).hexdigest()


def parse_pck(data):
    """读取 Godot 3 format-1 PCK，拒绝截断、重复目录或校验损坏的包。"""
    if len(data) < 88 or data[:4] != b"GDPC":
        raise ValueError("不是完整的 Godot PCK")
    if struct.unpack_from("<I", data, 4)[0] != 1:
        raise ValueError("仅支持 Godot 3 format-1 PCK")
    count = struct.unpack_from("<I", data, 84)[0]
    if count > (len(data) - 88) // 36:
        raise ValueError("PCK 文件目录截断")
    offset, entries, names, ranges = 88, [], set(), []
    for _ in range(count):
        if offset + 4 > len(data):
            raise ValueError("PCK 路径长度截断")
        length = struct.unpack_from("<I", data, offset)[0]
        offset += 4
        if not length or offset + length + 32 > len(data):
            raise ValueError("PCK 文件目录截断")
        name = data[offset:offset + length].decode("utf-8").rstrip("\0")
        offset += length
        start, size = struct.unpack_from("<QQ", data, offset)
        md5 = data[offset + 16:offset + 32]
        offset += 32
        if name in names or not name.startswith("res://") or "\0" in name:
            raise ValueError("PCK 路径重复或无效: " + name)
        if start > len(data) or size > len(data) - start:
            raise ValueError("PCK 数据截断: " + name)
        body = data[start:start + size]
        if hashlib.md5(body).digest() != md5:
            raise ValueError("PCK MD5 不匹配: " + name)
        names.add(name)
        entries.append([name, body, md5])
        ranges.append((start, size))
    if any(start < offset for start, size in ranges):
        raise ValueError("PCK 数据与文件目录重叠")
    return data, entries


def read_pck(path):
    return parse_pck(Path(path).read_bytes())


def build_pck(header, entries, align=16):
    """保留原有文件顺序和内容；仅重算目录偏移。"""
    if len(header) != 84 or header[:4] != b"GDPC" or align <= 0:
        raise ValueError("无效的 PCK 头或对齐")
    paths = []
    for name, body, md5 in entries:
        encoded = name.encode("utf-8")
        padded = encoded + b"\0" * (-len(encoded) % 4)
        paths.append(struct.pack("<I", len(padded)) + padded)
    cursor = 88 + sum(len(path) + 32 for path in paths)
    offsets = []
    for _, body, _ in entries:
        cursor += -cursor % align
        offsets.append(cursor)
        cursor += len(body)
    out = bytearray(header + struct.pack("<I", len(entries)))
    for path, (_, body, md5), start in zip(paths, entries, offsets):
        out += path + struct.pack("<QQ", start, len(body)) + md5
    for (_, body, _), start in zip(entries, offsets):
        out += b"\0" * (start - len(out)) + body
    return bytes(out)


def detect_entries(entries):
    found = [name for name in ASSEMBLY_CANDIDATES if any(e[0] == name for e in entries)]
    if len(found) != 1:
        raise ValueError("无法唯一识别游戏代数（主程序集必须恰好一个）")
    name = found[0]
    return ("2" if " 2.dll" in name else "1"), name


def detect(game_dir):
    return detect_entries(read_pck(Path(game_dir) / "MineVar.pck")[1])


def prepare_patch(pck_path, ver=None, asm_path=None):
    """全部只读预检；返回原包、新包和桥接字节。"""
    original, entries = read_pck(pck_path)
    detected_ver, detected_asm = detect_entries(entries)
    if ver is not None and str(ver) != detected_ver:
        raise ValueError("指定代数与 PCK 不一致")
    if asm_path is not None and asm_path != detected_asm:
        raise ValueError("指定主程序集与 PCK 不一致")
    injected_path = Path(WORK) / ("injected_gen%s.dll" % detected_ver)
    manifest_path = injected_path.with_suffix(".json")
    for path in (injected_path, manifest_path, Path(BRIDGE_DLL)):
        if not path.is_file():
            raise ValueError("缺少产物: %s；先运行 tools/build_bridge.py 和 mcp/build_both.py" % path)
    injected, bridge = injected_path.read_bytes(), Path(BRIDGE_DLL).read_bytes()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not injected or not bridge:
        raise ValueError("桥接或注入产物为空")
    if (manifest.get("format_version") != 1 or manifest.get("generation") != detected_ver
            or manifest.get("target") != detected_asm
            or manifest.get("loader") != "game-executable-directory"
            or manifest.get("injected_sha256") != sha256(injected)):
        raise ValueError("注入产物清单不匹配，请重新运行 mcp/build_both.py")
    current = next(e[1] for e in entries if e[0] == detected_asm)
    current_hash = sha256(current)
    source_hash = manifest.get("source_sha256")
    compatible = {source_hash, manifest["injected_sha256"]}
    compatible.update(manifest.get("previous_injected_sha256", []))
    # 旧式注入包没有此清单，但 Cecil 注入器会写入这个字段名。
    # 允许对它做升级；绝不把它当作原版备份。
    already_injected = b"AIBridgePump" in current
    if current_hash not in compatible and not already_injected:
        raise ValueError("游戏程序集与构建输入不一致；请使用原版 PCK，或先确认这是本项目以前生成的注入包")
    for entry in entries:
        if entry[0] == detected_asm:
            entry[1], entry[2] = injected, hashlib.md5(injected).digest()
    patched = build_pck(original[:84], entries)
    # 在触碰目标目录之前，完整复读校验新包。
    rebuilt = parse_pck(patched)[1]
    if rebuilt != entries:
        raise ValueError("PCK 重打包校验失败")
    return {"generation": detected_ver, "target": detected_asm, "original": original,
            "patched": patched, "bridge": bridge, "source_sha256": source_hash,
            "is_original": current_hash == source_hash}


def stage_file(directory, content):
    """在目标所在文件系统内写临时文件，成功后由调用方 replace。"""
    fd, name = tempfile.mkstemp(prefix=".aibridge-", suffix=".tmp", dir=directory)
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def apply_patch(game_dir, plan, backup_dir=None):
    game_dir = Path(game_dir)
    pck, bridge = game_dir / "MineVar.pck", game_dir / "AIBridge.dll"
    if pck.read_bytes() != plan["original"]:
        raise ValueError("预检后游戏包已变化，取消安装")
    staged = []
    try:
        new_pck = stage_file(game_dir, plan["patched"])
        staged.append(new_pck)
        new_bridge = stage_file(game_dir, plan["bridge"])
        staged.append(new_bridge)
        old_bridge = stage_file(game_dir, bridge.read_bytes()) if bridge.exists() else None
        if old_bridge is not None:
            staged.append(old_bridge)
        if backup_dir is not None:
            backup_dir = Path(backup_dir)
            names = ("MineVar.pck", "MineVar.original.pck", "MineVar.original-2.pck")
            backup_paths = [backup_dir / name for name in names]
            valid_backup = False
            for existing in backup_paths:
                if not existing.is_file():
                    continue
                try:
                    _, old_entries = read_pck(existing)
                    old_ver, old_asm = detect_entries(old_entries)
                    old_blob = next(e[1] for e in old_entries if e[0] == old_asm)
                    if old_ver == plan["generation"] and old_asm == plan["target"] and sha256(old_blob) == plan["source_sha256"]:
                        valid_backup = True
                        break
                except (OSError, ValueError, StopIteration):
                    pass
            if not valid_backup:
                if not plan["is_original"]:
                    raise ValueError("未找到与当前构建匹配的原版 PCK 备份；取消安装")
                backup_dir.mkdir(parents=True, exist_ok=True)
                backup = next((path for path in backup_paths if not path.exists()), None)
                if backup is None:
                    raise ValueError("备份目录已有多个文件且没有可用位置；取消安装")
                backup_stage = stage_file(backup_dir, plan["original"])
                staged.append(backup_stage)
                # os.replace 只在此前确认不存在的路径上创建，保留旧备份。
                os.replace(backup_stage, backup)
        os.replace(new_bridge, bridge)
        try:
            os.replace(new_pck, pck)
        except BaseException:
            if old_bridge is None:
                bridge.unlink(missing_ok=True)
            else:
                os.replace(old_bridge, bridge)
            raise
    finally:
        for path in staged:
            path.unlink(missing_ok=True)


def inject(game_dir, ver=None, asm_path=None, backup_dir=None):
    plan = prepare_patch(Path(game_dir) / "MineVar.pck", ver, asm_path)
    apply_patch(game_dir, plan, backup_dir)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game_dir", type=Path)
    args = parser.parse_args()
    try:
        plan = prepare_patch(args.game_dir / "MineVar.pck")
        backup = ROOT / "game_data" / "_backup" / ("steam_orig_" + plan["generation"])
        apply_patch(args.game_dir, plan, backup)
    except (OSError, ValueError) as exc:
        parser.exit(1, "安装失败: %s\n" % exc)
    print("安装完成 ->", args.game_dir)
    print("代数:", plan["generation"], "  替换:", plan["target"])
    print("原版备份目录（已有备份已校验并保留）:", backup)


if __name__ == "__main__":
    main()
