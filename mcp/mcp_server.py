#!/usr/bin/env python3
"""14种扫雷变体 MCP 服务器

让 AI 通过结构化工具直接玩《14种扫雷变体》，完全不需要截图识别或模拟鼠标点击。

架构：
    MCP client (AI)
        └─ stdio ─→ 本服务器
                      └─ TCP 127.0.0.1:18765 ─→ 注入游戏进程内的 AIBridge

游戏中必须安装 AIBridge（见 README），它会：
  - 在游戏启动时监听本地端口
  - 接收 JSON 指令并操作真实的游戏对象

用法：
    python mcp_server.py
"""

import json
import socket
import sys
import os
import time

HOST = "127.0.0.1"
PORT = int(os.environ.get("AIBRIDGE_PORT", "18765"))
PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "minesweeper-variants", "version": "2.0.0"}

# ---------------------------------------------------------------- bridge I/O

def bridge(cmd, timeout=20.0):
    """向游戏内桥接发送一条指令，返回原始文本。"""
    with socket.create_connection((HOST, PORT), timeout=timeout) as s:
        s.settimeout(timeout)
        s.sendall((cmd + "\n").encode("utf-8"))
        chunks = []
        while True:
            try:
                buf = s.recv(65536)
            except socket.timeout:
                break
            if not buf:
                break
            chunks.append(buf)
            if len(buf) < 65536:
                break
    return b"".join(chunks).decode("utf-8", "replace")


def bridge_json(payload, timeout=25.0):
    """发送 JSON 指令（桥接侧以 json 前缀识别）。"""
    return bridge("json " + json.dumps(payload, ensure_ascii=False), timeout=timeout)


# 游戏目录：从环境变量读，供崩溃后自动重启使用
_GAME_DIR = os.environ.get("AIBRIDGE_GAME_DIR")
_GAME_PROC = None


def set_game_dir(path):
    """记录游戏目录，供崩溃后自动重启使用。"""
    global _GAME_DIR
    _GAME_DIR = path


def bridge_alive(timeout=2.0):
    """桥接是否还活着。"""
    try:
        with socket.create_connection((HOST, PORT), timeout=timeout):
            return True
    except Exception:
        return False


def ensure_game(timeout=90):
    """确保游戏在运行。崩了就重启。

    长跑多局时游戏偶尔会崩（Godot 场景反复重建导致信号重复连接）。
    这里做一次自愈，避免整个批次作废。
    """
    global _GAME_PROC
    if bridge_alive():
        return True, "already running"
    if not _GAME_DIR:
        return False, "未记录游戏目录，无法自动重启"

    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from launcher import launch
    except Exception as e:
        return False, "无法导入 launcher: " + str(e)

    try:
        proc, dismissed, ready = launch(_GAME_DIR, max_wait=timeout)
    except SystemExit as e:
        return False, "重启失败: " + str(e)
    except Exception as e:
        return False, "重启异常: " + str(e)
    _GAME_PROC = proc
    return ready, "restarted" if ready else "重启了但桥接未就绪"


# ---------------------------------------------------------------- game model

def parse_view(text):
    """解析 view 输出。

    两代格式一致：
        id=...
        size=WxH
        每行 W 个字符
        legend: ...
    可能带有 "reset" / "clicked (x,y)" 之类的前缀行，需要跳过。
    """
    result = {"puzzle": None, "width": 0, "height": 0, "grid": [], "raw": text}
    rows = []
    in_board = False
    for ln in text.splitlines():
        s = ln.rstrip()
        if s.startswith("id="):
            result["puzzle"] = s[3:].strip()
            in_board = False
            continue
        if s.startswith("size="):
            try:
                w, h = s[5:].split("x")
                result["width"], result["height"] = int(w), int(h)
                in_board = True
            except Exception:
                pass
            continue
        if s.startswith("legend") or s.startswith("ERR"):
            if s.startswith("ERR"):
                result["error"] = s
            in_board = False
            continue
        if s.startswith("clue "):
            # clue x,y=内容
            #   2 代：带规则前缀的线索，如 "V2"、"2X13"
            #   1 代数墙类（[W]/[S]/[R]）：一段或多段连续雷的长度，如 "1 2"、"1 1|2"
            #       其中 | 表示游戏里换行显示（一格塞不下时拆两行）
            try:
                body = s[5:]
                xy, val = body.split("=", 1)
                cx, cy = xy.split(",")
                result.setdefault("clues", {})[f"{int(cx)},{int(cy)}"] = val
            except Exception:
                pass
            continue
        if in_board and result["width"] and len(s) == result["width"]:
            rows.append(s)
    result["grid"] = rows
    return result


def parse_board(text):
    """解析 state 输出（原始状态，线索格不含数字）。保留用于兼容。"""
    lines = [ln for ln in text.strip().splitlines()]
    result = {"puzzle": None, "width": 0, "height": 0, "grid": [], "raw": text}
    rows = []
    for ln in lines:
        if ln.startswith("id="):
            result["puzzle"] = ln[3:].strip()
        elif ln.startswith("size="):
            w, h = ln[5:].split("x")
            result["width"], result["height"] = int(w), int(h)
        elif ln.startswith("ERR"):
            result["error"] = ln
        elif ln and not ln.startswith(("clicked", "dispatched", "reset", "selectedCell", "EX ", "no ")):
            if set(ln) <= set("OQFE#?*oqf@"):
                rows.append(ln)
    result["grid"] = rows
    return result


CELL_MEANING = {
    "O": "revealed-clear",
    "o": "revealed-clear-colored",
    "F": "flagged",
    "f": "revealed-blank",   # 线索格（内部小写）
    "Q": "question",
    "q": "revealed-clue",
    "#": "unrevealed",
    "?": "unknown",
}


# ---------------------------------------------------------------- MCP tools

TOOLS = [
    {
        "name": "game_status",
        "description": "检查游戏是否在运行、桥接是否就绪，返回当前场景（menu / level）。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_level_sets",
        "description": "列出可玩的关卡集（如 [V]5x5、[C][T]7x7）。可传 filter 按关键字过滤。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filter": {"type": "string", "description": "可选，按关卡集名过滤，例如 'V' 或 '5x5'"}
            },
        },
    },
    {
        "name": "start_level",
        "description": "开始一个关卡。传关卡集名（如 '[V]5x5'）会自动选择该集中未玩过的关卡；也可传完整关卡 ID。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "level_set": {"type": "string", "description": "关卡集名，例如 '[V]5x5'"}
            },
            "required": ["level_set"],
        },
    },
    {
        "name": "get_board",
        "description": (
            "读取当前棋盘：关卡 ID、尺寸、以及每个格子的状态矩阵。"
            "这是 AI 决策的主要信息来源，内容与玩家在屏幕上看到的一致。\n"
            "字符含义：# 未翻开 / _ 已翻开无线索 / F 已插旗 / Q 问号 / 数字为线索 / ? 见 clues 段。\n"
            "数墙类变体（[W]/[S]/[R]）的线索格在网格里显示为 T/S/R，"
            "真实线索（一格可能多个数字，如 \"1 2\"、\"1 1|2\"）在 clues 段，键是 \"x,y\"。\n"
            "返回的 finished 表示本关是否已全部翻开（即已通关）；为 true 时会自动补一次结算。"
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "reset_level",
        "description": "把当前关卡重置回初始状态（等于游戏里的“重来”），用于踩雷或试验后重新开始。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "reveal_cell",
        "description": (
            "翻开一个格子。坐标从 0 开始，(0,0) 是左上角。若该格是雷，游戏会判定失败。\n"
            "返回的 result：ok 成功 / boom 踩雷 / invalid 该格不能翻（已翻开或已标记）/ error 其他失败。\n"
            "越界坐标会直接报错，不会被误报成成功。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "列，从 0 开始"},
                "y": {"type": "integer", "description": "行，从 0 开始"},
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "flag_cell",
        "description": (
            "在格子上插旗（标记为雷）。再次调用会切换标记状态。\n"
            "返回的 result：ok 成功 / error 失败（含越界）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "integer", "description": "列，从 0 开始"},
                "y": {"type": "integer", "description": "行，从 0 开始"},
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "get_hint",
        "description": (
            "⚠️ 提示功能（作弊辅助）— 正常游玩请勿使用。\n"
            "调用游戏自带的 CSP 求解器，一次性列出当前所有可逻辑推出的格子"
            "（safe=必定安全，mines=必定是雷）。\n"
            "游戏内的提示按钮一次只给一步且有冷却，本工具一次给全部，因此会显著降低难度。\n"
            "正常游玩应当只使用 get_board 自己推理；仅在卡关求助时才使用本工具。\n"
            "想要「按一次提示按钮」的效果，请用 get_hint1。"
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_hint1",
        "description": (
            "⚠️ 提示功能（单步）— 相当于在游戏里按一次提示按钮。\n"
            "只返回一步可推结论：一个必定安全的格子，或一个必定是雷的格子。\n"
            "比 get_hint 温和得多，但仍然是提示辅助；正常游玩请只用 get_board 自己推理。"
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "autofinish",
        "description": (
            "自动翻开剩余所有格子（游戏内建功能，等同于按空格键，不是作弊）。\n"
            "触发条件由游戏判定：已插旗数 == 总雷数，或「剩余雷数 == 未翻开格数」。\n"
            "条件满足时游戏会把剩下的格子直接全部翻开并结算通关。\n"
            "建议在推完所有能推的格子后再用。"
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "imperfect_status",
        "description": (
            "查询完美通关状态。\n"
            "imperfect：本局是否已失误（踩雷/插错旗）—— 置位后即使打完也拿不到完美星。\n"
            "perfect_in_save：存档里这一关是否已记为完美通关。\n"
            "raw_bits：存档原始值。注意它【不是时间】，是位掩码：\n"
            "  bit0 完美通关 / bit2 通关过 / bits3-5 重玩次数 / bit6 极限完美。\n"
            "  所以 '12033:29' 里的 29 = 0b00011101 表示「完美 + 已通关 + 重玩 3 次」。\n"
            "可传 puzzle 查任意关卡（如 '[W]7x7-20-12033'），不传则查当前关卡。\n"
            "注意：正常游玩时游戏会弹窗让你「撤销」；本工具不弹窗，直接如实标记。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "puzzle": {
                    "type": "string",
                    "description": "可选，查指定关卡的完美记录，如 '[W]7x7-20-12033'；不传则查当前关卡",
                }
            },
        },
    },
    {
        "name": "list_rules",
        "description": "查看当前关卡的规则说明（数字线索含义、额外约束等）。",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def wait_level_sets(timeout=12.0):
    """等游戏的 LevelSets 建好（刚启动时是空的，约需 2-4 秒）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            s = bridge("sets", timeout=15)
            first = s.splitlines()[0] if s else ""
            if first.startswith("count=") and first != "count=0":
                return s
        except Exception:
            pass
        time.sleep(0.4)
    try:
        return bridge("sets", timeout=15)
    except Exception:
        return ""


def tool_game_status(_args):
    try:
        pong = bridge("ping", timeout=5).strip()
        scene = bridge("scene", timeout=8)
        info = {"bridge": "ok" if pong == "pong" else "unexpected: " + pong,
                "scene": [ln for ln in scene.splitlines()
                          if ln.startswith(("currentScene", "paused"))]}
        # 判代数：问游戏自己（依据 State 数组元素类型）
        try:
            v = bridge("version", timeout=10)
            for ln in v.splitlines():
                if ln.startswith("generation="):
                    info["generation"] = ln.split("=", 1)[1].strip()
            if "generation" not in info:
                info["generation"] = "unknown"
        except Exception:
            info["generation"] = "unknown"
        return info
    except Exception as e:
        return {
            "bridge": "unavailable",
            "error": str(e),
            "hint": "请先按 README 安装 AIBridge 并启动游戏。",
        }


def tool_list_level_sets(args):
    """列出游戏里真正可玩的关卡集（来自 LevelManager.LevelSets）。

    注意 1 代键名是 "[V]"，2 代是 "[V]5x5"。
    """
    flt = args.get("filter", "")
    try:
        text = wait_level_sets()
    except Exception as e:
        return {"error": str(e)}

    sets = []
    for ln in text.strip().splitlines():
        if ln.startswith("count=") or ln.startswith("ERR"):
            continue
        name = ln.split("  puzzles=")[0].split(" (SetName=")[0].strip()
        if not name.startswith("["):
            continue
        if flt and flt.lower() not in name.lower():
            continue
        cnt = None
        if "puzzles=" in ln:
            try:
                seg = ln.split("puzzles=")[1]
                cnt = int(seg.split()[0])
            except Exception:
                pass
        sets.append({"name": name, "puzzles": cnt})
    return {"level_sets": sets, "count": len(sets)}


def tool_start_level(args):
    name = args["level_set"]
    # 关卡集是游戏启动后异步建的，刚进菜单时 LevelSets 还是空的，
    # 直接 forceset 会得到 "ERR set not found"。所以先等它建好。
    try:
        wait_level_sets()
    except Exception:
        pass

    # 1 代集合键是 "[V]"，2 代是 "[V]5x5"。
    # 先试 forceset（两代通用、能进未解锁集合），失败再退回 play。
    out = ""
    try:
        out = bridge("forceset " + name, timeout=30)
    except Exception as e:
        # 连接失败 => 游戏可能崩了，尝试自愈后重试一次
        okc, why = ensure_game()
        if not okc:
            return {"error": f"{e}（自动重启也失败：{why}）"}
        try:
            wait_level_sets()
            out = bridge("forceset " + name, timeout=30)
        except Exception as e2:
            return {"error": f"{e2}（已尝试重启）"}
    if out.strip().startswith("ERR"):
        try:
            out = bridge("play " + name, timeout=30)
        except Exception as e:
            return {"error": str(e)}

    # 场景切换 + Solver 初始化需要若干帧。
    # 二代比一代慢，冷启动时偶发超时，所以给足时间并做一次补发。
    def wait_board(timeout=15.0):
        deadline = time.time() + timeout
        last = ""
        while time.time() < deadline:
            try:
                raw = bridge("view", timeout=10)
            except Exception as e:
                last = str(e)
                time.sleep(0.25)
                continue
            if "id=" in raw and "ERR" not in raw:
                b = parse_view(raw)
                if b.get("grid"):
                    return b
            last = raw.strip()
            time.sleep(0.25)
        return None

    board = wait_board(15.0)
    if board is None:
        # 可能这次 forceset 没生效，补发一次再等
        try:
            bridge("forceset " + name, timeout=30)
        except Exception:
            pass
        board = wait_board(15.0)

    if board is None:
        return {"error": "关卡已请求但没有出现棋盘", "start_output": out.strip()}

    # 重置到全新状态，并等棋盘稳定（行数与 size 一致）
    try:
        bridge("reset", timeout=15)
        for _ in range(40):
            time.sleep(0.2)
            b2 = parse_view(bridge("view", timeout=10))
            if b2.get("grid") and len(b2["grid"]) == b2.get("height"):
                board = b2
                break
    except Exception:
        pass

    board["start_output"] = out.strip()
    board["finished"] = False
    return board


def get_view_ready(timeout=10.0):
    """轮询直到棋盘可读（2 代切场景后 Solver 要过几帧才就绪）。

    注意：不能指望桥接内部等待 —— 它跑在游戏主线程上，
    Sleep 会阻塞 Godot 帧循环，反而让 Solver 永远初始化不完。
    """
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            v = bridge("view", timeout=10)
        except Exception as e:
            last = str(e)
            time.sleep(0.2)
            continue
        if "id=" in v and "ERR" not in v:
            return v
        last = v.strip()
        time.sleep(0.25)
    return last or "ERR timeout"


def _board_size(board):
    """从盘面推出 (w, h)。"""
    grid = board.get("grid") or []
    h = len(grid)
    w = len(grid[0]) if h else 0
    return w, h


def _check_coords(board, x, y):
    """坐标越界时返回错误字典，否则 None。

    桥接内部会把越界点击交给游戏，游戏抛 IndexOutOfRangeException，
    桥接只回一行 "EX ..."。若不在这里拦，会被误判成翻格成功。
    """
    w, h = _board_size(board)
    if w and h and not (0 <= x < w and 0 <= y < h):
        return {
            "error": f"坐标越界: ({x},{y})，棋盘是 {w}x{h}（x 取 0..{w-1}，y 取 0..{h-1}）",
            "result": "invalid",
        }
    return None


def _won(board):
    grid = board.get("grid") or []
    return bool(grid) and "#" not in "".join(grid)


def tool_get_board(_args):
    """返回玩家视角的棋盘：已翻开格显示其线索数字/符号。"""
    try:
        board = parse_view(get_view_ready())
        # 让调用方一眼看出这局是否已经打完（否则 AI 会一直翻格）
        if _won(board):
            board["finished"] = True
            board["settle"] = bridge("finish", timeout=20).strip()
        else:
            board["finished"] = False
        return board
    except Exception as e:
        return {"error": str(e)}


def _finish_if_won(board):
    """棋盘已全部翻开时，补一次游戏结算（否则通关不写存档）。"""
    if _won(board):
        try:
            board["settle"] = bridge("finish", timeout=20).strip()
        except Exception as e:
            board["settle"] = "ERR " + str(e)
        board["finished"] = True
    else:
        board["finished"] = False
    return board


def tool_reset_level(_args):
    try:
        bridge("reset", timeout=15)
        board = parse_view(get_view_ready())
        board["result"] = "ok"
        board["finished"] = False
        return board
    except Exception as e:
        return {"error": str(e)}


def tool_reveal_cell(args):
    x, y = int(args["x"]), int(args["y"])
    # 先读盘面：既用于越界检查，也用于判断这格是否还能翻
    try:
        cur = parse_view(get_view_ready())
    except Exception as e:
        return {"error": str(e)}
    bad = _check_coords(cur, x, y)
    if bad:
        return bad

    try:
        out = bridge(f"click {x} {y}", timeout=20)
    except Exception as e:
        return {"error": str(e)}

    board = parse_view(out) if "id=" in out else cur
    if not board.get("grid"):
        board = cur

    # 桥接把游戏抛的异常原样以 "EX ..." 返回，必须显式识别，
    # 否则任何失败都会被当成翻格成功。
    # 注意：桥接可能同时输出 "EX ..." 和 "imperfect=true"，
    # 所以这里必须扫完所有行，不能找到 EX 就 break。
    ex = ""
    for ln in out.splitlines():
        if ln.startswith("EX ") and not ex:
            ex = ln[3:].strip()

    low = out.lower()
    if "imperfect=true" in low:
        board["imperfect"] = True
        board["imperfect_note"] = "本局已记为非完美通关（拿不到完美星）"
    if "bomb" in low or "died" in low:
        board["result"] = "boom"
        board["message"] = "踩到雷了，本关失败。可用 reset_level 重来。"
    elif "cannot click here" in low:
        board["result"] = "invalid"
        board["message"] = "这个格子当前不能翻（已翻开或已被标记）。"
    elif ex:
        board["result"] = "error"
        board["message"] = "翻格失败: " + ex
    else:
        # 复核：坐标合法但格子没变化，说明这次点击没生效
        before = (cur.get("grid") or [])
        after = (board.get("grid") or [])
        if before and after and before[y][x] == after[y][x]:
            board["result"] = "invalid"
            board["message"] = "这个格子当前不能翻（可能已翻开或已被标记）。"
        else:
            board["result"] = "ok"
            board = _finish_if_won(board)
    return board


def tool_flag_cell(args):
    x, y = int(args["x"]), int(args["y"])
    try:
        cur = parse_view(get_view_ready())
    except Exception as e:
        return {"error": str(e)}
    bad = _check_coords(cur, x, y)
    if bad:
        return bad

    try:
        out = bridge(f"flag {x} {y}", timeout=20)
    except Exception as e:
        return {"error": str(e)}

    board = parse_view(out) if "id=" in out else cur
    if not board.get("grid"):
        board = cur

    ex = ""
    for ln in out.splitlines():
        if ln.startswith("EX ") and not ex:
            ex = ln[3:].strip()
    if ex:
        low = ex.lower()
        if "non-bomb" in low:
            # 游戏会拒绝在非雷格上插旗（异常在写入前抛出，旗子不会插上），
            # 同时把这局记为「非完美通关」（SetImperfect(true)）。
            # 这等于直接告诉玩家「这格不是雷」——是游戏自身的提示，
            # 但对 AI 来说就是白拿的信息，所以必须如实报告，不能吞掉。
            board["result"] = "not_a_mine"
            board["imperfect"] = True
            board["message"] = (
                "插旗失败：这格不是雷。旗子没插上，但本局已被记为非完美通关。"
                "（这是游戏自带的防误插校验）"
            )
        elif "cannot" in low:
            board["result"] = "invalid"
            board["message"] = "这个格子当前不能插旗。"
        else:
            board["result"] = "error"
            board["message"] = "插旗失败: " + ex
    else:
        board["result"] = "ok"
    return board


def tool_get_hint(_args):
    try:
        return {"hint": bridge("hint", timeout=30)}
    except Exception as e:
        return {"error": str(e)}


def tool_get_hint1(_args):
    """单步提示：只返回一步。"""
    try:
        raw = bridge("hint1", timeout=30)
    except Exception as e:
        return {"error": str(e)}

    out = {"raw": raw.strip()}
    safe, mines = [], []
    for ln in raw.splitlines():
        ln = ln.strip()
        if ln.startswith("safe="):
            v = ln[5:].strip()
            if v:
                safe.append(v)
        elif ln.startswith("mines="):
            v = ln[6:].strip()
            if v:
                mines.append(v)
        elif ln.startswith("EX ") or ln.startswith("ERR"):
            out["error"] = ln
        elif ln == "no-step":
            out["message"] = "当前没有可推出的下一步（可能需要猜测）"
    if safe:
        out["safe"] = safe
    if mines:
        out["mines"] = mines
    if "error" not in out and not safe and not mines and "message" not in out:
        out["message"] = "解析不到可执行步骤"
    return out


def tool_autofinish(_args):
    try:
        out = bridge("autofinish", timeout=25)
    except Exception as e:
        return {"error": str(e)}

    res = {"raw": out.strip()}
    for ln in out.splitlines():
        if ln.startswith("CanAutoFinish="):
            res["can_autofinish"] = (ln.split("=", 1)[1].strip() == "True")
        elif ln.startswith("TryAutoFinish invoked"):
            res["done"] = True
        elif ln.startswith("EX ") or ln.startswith("ERR"):
            res["error"] = ln
    if not res.get("can_autofinish") and "error" not in res:
        res["message"] = (
            "游戏认为还不能自动完成：需要「已插旗数 == 总雷数」"
            "或「剩余雷数 == 未翻开格数」。先继续推理。"
        )
    # 补上当前盘面，方便调用方确认结果
    try:
        board = parse_view(get_view_ready())
        if _won(board):
            board["finished"] = True
            board["settle"] = bridge("finish", timeout=20).strip()
        else:
            board["finished"] = False
        res["board"] = board
    except Exception:
        pass
    return res


def tool_imperfect_status(args):
    """查本局/指定关卡的完美通关状态。

    两个来源：
      imperfect  —— 当前这局有没有失误（SaveState.Data.Board.Imperfect）
      perfect    —— 存档里这一关是否已记为完美通关（LevelManager.IsLevelPerfect）
    """
    try:
        out = bridge("imperfect", timeout=15)
    except Exception as e:
        return {"error": str(e)}

    res = {"raw": out.strip()}
    puzzle = None
    for ln in out.splitlines():
        if ln.startswith("Imperfect="):
            res["imperfect"] = (ln.split("=", 1)[1].strip() == "True")
        elif ln.startswith("puzzle="):
            puzzle = ln.split("=", 1)[1].strip()
            res["puzzle"] = puzzle
        elif ln.startswith("EX ") or ln.startswith("ERR"):
            res["error"] = ln

    # 查存档里的完美记录（可指定别的关卡）
    # 优先用调用方指定的关卡；否则用当前关卡。
    # 注意：通关后 Win() 写存档是即时的，但 SaveData 里的字典可能要到
    # 下一次读档才刷新，所以这里直接读内存中的 Puzzles 字典（桥接已实现）。
    target = args.get("puzzle") or puzzle
    if target:
        try:
            pout = bridge("perfect " + target, timeout=15)
            bits = None
            for ln in pout.splitlines():
                t = ln.strip()
                if t.startswith("IsLevelPerfect="):
                    res["perfect_in_save"] = (t.split("=", 1)[1].strip() == "True")
                elif t.startswith("IsLevelUltimatePerfect="):
                    res["ultimate_perfect"] = (t.split("=", 1)[1].strip() == "True")
                elif t.startswith("rawBits="):
                    v = t.split("=", 1)[1].strip()
                    bits = int(v.split()[0]) if v.split()[0].isdigit() else 0
                elif t.startswith("replayCount(bits3-5)="):
                    res["replay_count"] = int(t.split("=", 1)[1].strip())
            if bits is not None:
                res["raw_bits"] = bits
                res["raw_bits_binary"] = format(bits, "08b")
                # 存档里的值不是时间，是位掩码：
                #   bit0 完美 / bit2 通关过 / bits3-5 重玩次数 / bit6 极限完美
                res["_decode"] = {
                    "bit0_perfect": bool(bits & 1),
                    "bit2_finished": bool(bits & 4),
                    "bits3_5_replay_count": (bits >> 3) & 7,
                    "bit6_ultimate": bool(bits & 0x40),
                }
                if bits == 0:
                    res["message"] = "这关在存档里没有记录（未通关过）"
            # 通关瞬间存档可能还没落盘，重试一次
            if "perfect_in_save" not in res:
                time.sleep(0.3)
                pout2 = bridge("perfect " + target, timeout=15)
                for ln in pout2.splitlines():
                    t = ln.strip()
                    if t.startswith("IsLevelPerfect="):
                        res["perfect_in_save"] = (t.split("=", 1)[1].strip() == "True")
                    elif t.startswith("rawBits="):
                        v = t.split("=", 1)[1].strip()
                        if v.split()[0].isdigit():
                            bits = int(v.split()[0])
                            res["raw_bits"] = bits
                            res["raw_bits_binary"] = format(bits, "08b")
                            res["_decode"] = {
                                "bit0_perfect": bool(bits & 1),
                                "bit2_finished": bool(bits & 4),
                                "bits3_5_replay_count": (bits >> 3) & 7,
                                "bit6_ultimate": bool(bits & 0x40),
                            }
        except Exception:
            pass

    if res.get("imperfect"):
        res["message"] = "本局已被记为非完美通关（踩雷或插错旗），拿不到完美星。"
    return res


def tool_list_rules(_args):
    try:
        return {"rules": bridge("rules", timeout=15)}
    except Exception as e:
        return {"error": str(e)}


HANDLERS = {
    "game_status": tool_game_status,
    "list_level_sets": tool_list_level_sets,
    "start_level": tool_start_level,
    "get_board": tool_get_board,
    "reset_level": tool_reset_level,
    "reveal_cell": tool_reveal_cell,
    "flag_cell": tool_flag_cell,
    "get_hint": tool_get_hint,
    "get_hint1": tool_get_hint1,
    "autofinish": tool_autofinish,
    "imperfect_status": tool_imperfect_status,
    "list_rules": tool_list_rules,
}


# ---------------------------------------------------------------- JSON-RPC

def respond(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def error(msg_id, code, message):
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle(msg):
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        return respond(msg_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })

    if method in ("notifications/initialized", "initialized"):
        return None

    if method == "tools/list":
        return respond(msg_id, {"tools": TOOLS})

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = HANDLERS.get(name)
        if fn is None:
            return error(msg_id, -32602, f"unknown tool: {name}")
        try:
            result = fn(args)
        except KeyError as e:
            return respond(msg_id, {
                "content": [{"type": "text", "text": f"缺少参数: {e}"}],
                "isError": True,
            })
        except Exception as e:
            result = {"error": f"{type(e).__name__}: {e}"}
        return respond(msg_id, {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
            "isError": "error" in result,
        })

    if method == "ping":
        return respond(msg_id, {})

    if msg_id is not None:
        return error(msg_id, -32601, f"method not found: {method}")
    return None


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        out = handle(msg)
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
