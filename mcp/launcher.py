#!/usr/bin/env python3
"""启动 14mv 并自动关掉它启动时可能弹出的原生告警框。

背景：游戏启动时会写存档。若那一步失败，Godot 会弹一个 Windows 原生对话框
（窗口类 #32770，标题 "Alert!"），而 modal 对话框会阻塞 Godot 主循环
（renderedFrames 停在 0），游戏永远卡在 Startup 画面。

本模块轮询寻找该对话框并点掉“确定”。可用作库或直接运行。
"""

import ctypes
import ctypes.wintypes as wt
import os
import socket
import subprocess
import sys
import time

HOST, PORT = "127.0.0.1", 18765
u32 = ctypes.windll.user32
EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
BM_CLICK = 0x00F5


def _windows_of_pid(pid):
    out = []

    def cb(hwnd, _):
        p = wt.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid:
            out.append(hwnd)
        return True

    u32.EnumWindows(EnumWindowsProc(cb), 0)
    return out


def _class_of(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _children(hwnd):
    out = []

    def cb(h, _):
        out.append(h)
        return True

    u32.EnumChildWindows(hwnd, EnumWindowsProc(cb), 0)
    return out


def dismiss_alerts(pid):
    """点掉该进程所有 #32770 对话框里的第一个 Button。返回点掉的数量。"""
    n = 0
    for hwnd in _windows_of_pid(pid):
        if _class_of(hwnd) != "#32770":
            continue
        for child in _children(hwnd):
            if _class_of(child) == "Button":
                u32.PostMessageW(child, BM_CLICK, 0, 0)
                n += 1
                break
    return n


def bridge_ready(timeout=1.0):
    try:
        with socket.create_connection((HOST, PORT), timeout=timeout):
            return True
    except Exception:
        return False


def bridge_cmd(cmd, timeout=20.0):
    with socket.create_connection((HOST, PORT), timeout=timeout) as s:
        s.settimeout(timeout)
        s.sendall((cmd + "\n").encode("utf-8"))
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
            if len(chunk) < 65536:
                break
    return data.decode("utf-8", "replace")


def _default_game_dir():
    """优先用环境变量，其次同目录下 deploy/，再次上一层 deploy/。"""
    env = os.environ.get("AIBRIDGE_GAME_DIR")
    if env:
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "deploy"), os.path.join(os.path.dirname(here), "deploy")):
        if os.path.exists(os.path.join(cand, "MineVar.exe")):
            return cand
    return os.path.join(here, "deploy")


def launch(game_dir=None, max_wait=60, verbose=False):
    game_dir = game_dir or _default_game_dir()
    exe = os.path.join(game_dir, "MineVar.exe")
    if not os.path.exists(exe):
        raise SystemExit("找不到游戏可执行文件: " + exe)

    proc = subprocess.Popen([exe], cwd=game_dir,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    deadline = time.time() + max_wait
    dismissed = 0
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SystemExit("游戏进程已退出 (code=%s)" % proc.returncode)
        dismissed += dismiss_alerts(proc.pid)
        try:
            if bridge_ready():
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.3)

    # 桥接已就绪，再等场景切到 Menu
    if ready:
        for _ in range(40):
            try:
                scene = bridge_cmd("scene", timeout=5)
                if "currentScene=Menu" in scene:
                    break
                # 可能还有后出现的告警框
                dismissed += dismiss_alerts(proc.pid)
            except Exception:
                pass
            time.sleep(0.4)

    if verbose:
        print("pid=%s dismissed=%s bridge_ready=%s" % (proc.pid, dismissed, ready))
    return proc, dismissed, ready


if __name__ == "__main__":
    gd = sys.argv[1] if len(sys.argv) > 1 else None
    p, n, ok = launch(gd, verbose=True)
    print("bridge_ready =", ok)
    if ok:
        print(bridge_cmd("scene"))
    input("按回车结束游戏…")
    p.kill()
