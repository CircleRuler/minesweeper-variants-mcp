import hashlib
import json
import sys
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mcp"))
import install
import patch_game


def make_pck(generation, assembly, other=None):
    other = other or {}
    entries = [[assembly, b"original main assembly", hashlib.md5(b"original main assembly").digest()]]
    entries.extend([name, body, hashlib.md5(body).digest()] for name, body in other.items())
    return patch_game.build_pck(b"GDPC" + struct.pack("<I", 1) + b"\0" * 76, entries)


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.bridge_dir = self.root / "bridge"
        self.work_dir = self.root / "work"
        self.bridge_dir.mkdir()
        self.work_dir.mkdir()
        patch_game.BRIDGE_DLL = self.bridge_dir / "AIBridge.dll"
        patch_game.WORK = self.work_dir
        patch_game.BRIDGE_DLL.write_bytes(b"bridge payload")

    def tearDown(self):
        self.temp.cleanup()

    def build_artifact(self, generation="1"):
        assembly = "res://.mono/assemblies/Release/Minesweeper Variants%s.dll" % (
            " 2" if generation == "2" else "")
        original = b"original main assembly"
        injected = ("injected generation " + generation).encode()
        output = self.work_dir / ("injected_gen%s.dll" % generation)
        output.write_bytes(injected)
        manifest = {
            "format_version": 1,
            "generation": generation,
            "target": assembly,
            "loader": "game-executable-directory",
            "source_sha256": hashlib.sha256(original).hexdigest(),
            "injected_sha256": hashlib.sha256(injected).hexdigest(),
            "previous_injected_sha256": [],
        }
        output.with_suffix(".json").write_text(json.dumps(manifest), encoding="utf-8")
        return assembly, injected, original

    def test_gen2_uses_gen2_artifact_and_preserves_other_pck_contents(self):
        assembly, injected, _ = self.build_artifact("2")
        source = self.root / "MineVar.pck"
        original_pck = make_pck("2", assembly, {
            "res://project.binary": b"project config",
            "res://puzzle/test.txt": b"puzzle data",
        })
        source.write_bytes(original_pck)

        plan = patch_game.prepare_patch(source)
        self.assertEqual("2", plan["generation"])
        self.assertEqual(assembly, plan["target"])
        _, entries = patch_game.parse_pck(plan["patched"])
        content = {name: body for name, body, _ in entries}
        self.assertEqual(injected, content[assembly])
        self.assertEqual(b"project config", content["res://project.binary"])
        self.assertEqual(b"puzzle data", content["res://puzzle/test.txt"])
        for name, body, digest in entries:
            self.assertEqual(hashlib.md5(body).digest(), digest, name)

    def test_corrupt_pck_fails_before_modifying_any_game_file(self):
        self.build_artifact("1")
        game = self.root / "game"
        game.mkdir()
        pck = game / "MineVar.pck"
        pck.write_bytes(b"not a pck")
        bridge = game / "AIBridge.dll"
        bridge.write_bytes(b"previous bridge")
        before = (pck.read_bytes(), bridge.read_bytes())

        with self.assertRaises(ValueError):
            patch_game.inject(game, backup_dir=self.root / "backup")
        self.assertEqual(before, (pck.read_bytes(), bridge.read_bytes()))
        self.assertFalse((self.root / "backup").exists())

    def test_old_injected_pck_without_matching_original_backup_stays_untouched(self):
        assembly, _, _ = self.build_artifact("1")
        game = self.root / "game"
        game.mkdir()
        old_main = b"previous bytes AIBridgePump from older injection"
        original_pck = patch_game.build_pck(
            b"GDPC" + struct.pack("<I", 1) + b"\0" * 76,
            [[assembly, old_main, hashlib.md5(old_main).digest()],
             ["res://data.bin", b"data", hashlib.md5(b"data").digest()]])
        pck = game / "MineVar.pck"
        pck.write_bytes(original_pck)
        bridge = game / "AIBridge.dll"
        bridge.write_bytes(b"previous bridge")

        with self.assertRaisesRegex(ValueError, "当前构建匹配"):
            patch_game.inject(game, backup_dir=self.root / "backup")
        self.assertEqual(original_pck, pck.read_bytes())
        self.assertEqual(b"previous bridge", bridge.read_bytes())
        self.assertFalse((self.root / "backup").exists())

    def test_preserves_stale_backup_and_saves_verified_original_separately(self):
        assembly, injected, _ = self.build_artifact("1")
        game = self.root / "game"
        game.mkdir()
        pck = game / "MineVar.pck"
        original_pck = make_pck("1", assembly, {"res://data.bin": b"data"})
        pck.write_bytes(original_pck)
        backup_dir = self.root / "backup"
        backup_dir.mkdir()
        stale = backup_dir / "MineVar.pck"
        old_main = b"old AIBridgePump injected content"
        stale.write_bytes(patch_game.build_pck(
            b"GDPC" + struct.pack("<I", 1) + b"\0" * 76,
            [[assembly, old_main, hashlib.md5(old_main).digest()]]))
        stale_bytes = stale.read_bytes()

        plan = patch_game.prepare_patch(pck)
        patch_game.apply_patch(game, plan, backup_dir)
        self.assertEqual(stale_bytes, stale.read_bytes())
        saved = backup_dir / "MineVar.original.pck"
        self.assertEqual(original_pck, saved.read_bytes())
        _, patched = patch_game.read_pck(pck)
        self.assertEqual(injected, next(body for name, body, _ in patched if name == assembly))

    def make_source_game(self, generation="1"):
        assembly, injected, _ = self.build_artifact(generation)
        source = self.root / "source-game"
        source.mkdir()
        (source / "MineVar.exe").write_bytes(b"executable")
        (source / "MineVar.pck").write_bytes(make_pck(generation, assembly))
        return source

    def test_staging_uses_normal_mkdir_to_inherit_parent_permissions(self):
        source = self.make_source_game()
        target = self.root / "test_deploy" / "gen1"
        mkdir = Path.mkdir
        staging_modes = []

        def record_mkdir(path, mode=0o777, parents=False, exist_ok=False):
            if path.name.startswith(".aibridge-install-"):
                staging_modes.append(mode)
            return mkdir(path, mode=mode, parents=parents, exist_ok=exist_ok)

        with mock.patch("tempfile.mkdtemp", side_effect=AssertionError("mkdtemp must not set clone DACL")), \
                mock.patch.object(Path, "mkdir", record_mkdir):
            install.install(source, target)
        self.assertEqual([0o777], staging_modes)
        self.assertEqual([], list(target.parent.glob(".aibridge-install-*")))
        self.assertTrue((target / "MineVar.exe").is_file())

    def test_copy_failure_leaves_no_partial_target_and_cleans_staging(self):
        source = self.make_source_game()
        before = (source / "MineVar.pck").read_bytes()
        target = self.root / "test_deploy" / "gen1"
        with mock.patch.object(install.shutil, "copytree", side_effect=OSError("copy failed")):
            with self.assertRaisesRegex(OSError, "copy failed"):
                install.install(source, target)
        self.assertFalse(target.exists())
        self.assertEqual(before, (source / "MineVar.pck").read_bytes())
        self.assertEqual([], list(target.parent.glob(".aibridge-install-*")))

    def test_publish_failure_preserves_existing_empty_target(self):
        source = self.make_source_game()
        target = self.root / "test_deploy" / "gen1"
        target.mkdir(parents=True)
        before = (source / "MineVar.pck").read_bytes()
        with mock.patch.object(install.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                install.install(source, target)
        self.assertTrue(target.is_dir())
        self.assertEqual([], list(target.iterdir()))
        self.assertEqual(before, (source / "MineVar.pck").read_bytes())
        self.assertEqual([], list(target.parent.glob(".aibridge-install-*")))

    def test_standalone_install_copies_mono_runtime_and_patches_gen2(self):
        assembly, injected, _ = self.build_artifact("2")
        source = self.root / "source-game"
        source.mkdir()
        (source / "MineVar.exe").write_bytes(b"executable")
        (source / "csugar.dll").write_bytes(b"dependency")
        (source / "Mono" / "bin").mkdir(parents=True)
        (source / "Mono" / "bin" / "runtime.dll").write_bytes(b"runtime")
        (source / "MineVar.pck").write_bytes(make_pck("2", assembly, {
            "res://project.binary": b"original project",
        }))
        target = self.root / "test_deploy" / "gen2"

        result = install.install(source, target)
        self.assertEqual(target, result)
        self.assertTrue((target / "Mono" / "bin" / "runtime.dll").is_file())
        self.assertEqual(b"executable", (target / "MineVar.exe").read_bytes())
        self.assertEqual("2631960", (target / "steam_appid.txt").read_text(encoding="ascii"))
        _, entries = patch_game.read_pck(target / "MineVar.pck")
        content = {name: body for name, body, _ in entries}
        self.assertEqual(injected, content[assembly])
        self.assertEqual(b"original project", content["res://project.binary"])


if __name__ == "__main__":
    unittest.main()
