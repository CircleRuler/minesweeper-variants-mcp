"""Run real-game regressions against workspace copies with isolated save profiles."""
import os
from pathlib import Path
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("gen1", "examples/regress.py"),
    ("gen2", "examples/regress_gen2.py"),
]


def require_file(path):
    # Path.is_file() can turn an access-denied error into False. stat keeps the
    # actual reason so a permission failure is never reported as a missing game.
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise OSError("路径不是普通文件: " + str(path))


failures = []
for generation, script in CASES:
    game = ROOT / "game_data" / "test_deploy" / generation
    appdata = ROOT / "game_data" / "test_profile" / generation
    try:
        for filename in ("MineVar.exe", "MineVar.pck", "AIBridge.dll"):
            require_file(game / filename)
        appdata.mkdir(parents=True, exist_ok=True)
    except FileNotFoundError as exc:
        print(f"{generation}: 缺少隔离游戏文件，请先构建副本: {exc.filename}", file=sys.stderr, flush=True)
        failures.append((generation, "missing-file"))
        continue
    except PermissionError as exc:
        print(f"{generation}: 无权读取游戏副本或创建隔离存档: {exc}", file=sys.stderr, flush=True)
        failures.append((generation, "permission-denied"))
        continue
    except OSError as exc:
        print(f"{generation}: 无法准备隔离回归环境: {exc}", file=sys.stderr, flush=True)
        failures.append((generation, "setup-error"))
        continue

    env = os.environ.copy()
    env["APPDATA"] = str(appdata)
    env["AIBRIDGE_PORT"] = "18765"
    env["AIBRIDGE_GAME_DIR"] = str(game)
    env["AIBRIDGE_GAME_DIR2"] = str(game)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    print("\n" + "=" * 72, flush=True)
    print("运行 " + generation + " 隔离游戏回归；存档目录: " + str(appdata), flush=True)
    try:
        result = subprocess.run([sys.executable, "-B", str(ROOT / script)], cwd=ROOT, env=env,
                                encoding="utf-8", errors="replace", check=False)
    except PermissionError as exc:
        print(f"{generation}: 回归子进程启动被权限策略拒绝: {exc}", file=sys.stderr, flush=True)
        failures.append((generation, "launch-permission-denied"))
        continue
    except FileNotFoundError as exc:
        print(f"{generation}: 缺少回归脚本或解释器: {exc.filename}", file=sys.stderr, flush=True)
        failures.append((generation, "missing-runner"))
        continue
    if result.returncode:
        failures.append((generation, result.returncode))

if failures:
    raise SystemExit("隔离游戏回归失败: " + repr(failures))
print("\n两代隔离游戏回归通过。", flush=True)
