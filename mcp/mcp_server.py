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



_SETTLED_ROUND = None


def _clear_settlement():
    global _SETTLED_ROUND
    _SETTLED_ROUND = None


def _bridge_error(text):
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(("ERR", "EX ")):
            return line
    return None


def _complete_board(board):
    w, h = board.get("width", 0), board.get("height", 0)
    grid = board.get("grid") or []
    return ("error" not in board and bool(board.get("puzzle")) and w > 0 and h > 0
            and len(grid) == h and all(len(row) == w for row in grid))


def _cell_coordinates(args):
    x, y = args["x"], args["y"]
    if not all(isinstance(c, int) and not isinstance(c, bool) for c in (x, y)):
        raise ValueError("x 和 y 必须是整数")
    return x, y


# ---------------------------------------------------------------- bridge I/O

def bridge(cmd, timeout=20.0):
    """每连接一条换行结尾的请求；桥接关闭连接表示响应完整。"""
    if '\n' in cmd or '\r' in cmd:
        raise ValueError("桥接命令必须只有一行")
    deadline = time.monotonic() + timeout
    with socket.create_connection((HOST, PORT), timeout=timeout) as s:
        s.settimeout(max(0.001, deadline - time.monotonic()))
        s.sendall((cmd + "\n").encode("utf-8"))
        chunks = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("等待完整桥接响应超时")
            s.settimeout(remaining)
            buf = s.recv(65536)
            if not buf:
                break
            chunks.append(buf)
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
    """解析玩家视角、线索和本局标识；不把截断棋盘当作完成。"""
    result = {"puzzle": None, "width": 0, "height": 0, "grid": [], "raw": text}
    in_board = False
    for ln in text.splitlines():
        s = ln.rstrip()
        if s.startswith("id="):
            result["puzzle"] = s[3:].strip()
            result["grid"] = []
            in_board = False
        elif s.startswith("round_id="):
            result["round_id"] = s.split("=", 1)[1].strip()
        elif s.startswith("size="):
            try:
                w, h = s[5:].split("x")
                result["width"], result["height"] = int(w), int(h)
                result["grid"] = []
                in_board = True
            except ValueError:
                result["error"] = "无效棋盘尺寸: " + s
        elif s.startswith(("ERR", "EX ")):
            result["error"] = s
            in_board = False
        elif s.startswith("legend"):
            in_board = False
        elif s.startswith("clue "):
            try:
                xy, val = s[5:].split("=", 1)
                cx, cy = xy.split(",")
                result.setdefault("clues", {})[f"{int(cx)},{int(cy)}"] = val
            except ValueError:
                result["error"] = "无效线索: " + s
        elif in_board and result["width"] and len(s) == result["width"]:
            result["grid"].append(s)
    if "error" not in result and not _complete_board(result):
        result["error"] = "桥接未返回完整棋盘"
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
            "在格子上插旗（标记为雷）。游戏会校验该格能否插旗。\n"
            "返回的 result：ok 成功 / not_a_mine 一代拒绝在非雷格插旗 / invalid 游戏拒绝操作 / error 失败（含越界）。"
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
    """等待异步建立关卡集；连接或桥接错误不伪装成空列表。"""
    deadline = time.monotonic() + timeout
    last = "ERR timeout waiting for level sets"
    while time.monotonic() < deadline:
        try:
            last = bridge("sets", timeout=max(0.001, min(15, deadline - time.monotonic())))
            first = last.splitlines()[0] if last else ""
            if first.startswith("count=") and first != "count=0":
                return last
        except Exception as e:
            last = "ERR " + str(e)
        time.sleep(min(0.4, max(0, deadline - time.monotonic())))
    return last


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

    if _bridge_error(text):
        return {"error": _bridge_error(text)}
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
    if not isinstance(name, str) or not name.strip() or any(c in name for c in "\r\n"):
        return {"error": "level_set 必须是非空的单行关卡名"}
    name = name.strip()
    _clear_settlement()
    previous_round = None
    try:
        previous_round = parse_view(bridge("view", timeout=3)).get("round_id")
    except Exception:
        pass
    wait_level_sets()
    try:
        out = bridge("forceset " + name, timeout=30)
    except Exception as e:
        okc, why = ensure_game()
        if not okc:
            return {"error": f"{e}（自动重启也失败：{why}）"}
        try:
            wait_level_sets()
            out = bridge("forceset " + name, timeout=30)
        except Exception as e2:
            return {"error": f"{e2}（已尝试重启）"}
    if _bridge_error(out):
        try:
            out = bridge("play " + name, timeout=30)
        except Exception as e:
            return {"error": str(e)}
    if _bridge_error(out):
        return {"error": _bridge_error(out), "start_output": out.strip()}

    # ChangeScene 只请求切场景。等待新棋盘必须让出游戏帧循环，
    # 同一集合重开时也不能误读上一局的盘面，更不能顺手重置上一局。
    deadline = time.monotonic() + 20
    last = ""
    while time.monotonic() < deadline:
        try:
            last = bridge("view", timeout=max(0.001, min(10, deadline - time.monotonic())))
            board = parse_view(last)
            puzzle = board.get("puzzle") or ""
            matches = (puzzle == name or puzzle.startswith(name + "-")
                       or (name.endswith("]") and puzzle.startswith(name)))
            fresh = (not previous_round or not board.get("round_id")
                     or board["round_id"] != previous_round)
            if _complete_board(board) and matches and fresh:
                board["start_output"] = out.strip()
                board["finished"] = False
                return board
        except Exception as e:
            last = str(e)
        time.sleep(min(0.25, max(0, deadline - time.monotonic())))
    return {"error": "关卡已请求但没有出现对应的新棋盘", "start_output": out.strip(), "last_output": last.strip()}


def get_view_ready(timeout=10.0):
    """在 MCP 侧等完整棋盘，让游戏主线程继续初始化 Solver。"""
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            last = bridge("view", timeout=max(0.001, min(10, deadline - time.monotonic())))
            if _complete_board(parse_view(last)):
                return last
        except Exception as e:
            last = str(e)
        time.sleep(min(0.2, max(0, deadline - time.monotonic())))
    return "ERR timeout waiting for board: " + last.strip()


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
    return _complete_board(board) and "#" not in "".join(board["grid"])


def tool_get_board(_args):
    """读取盘面；同一本局只成功结算一次，失败时允许重试。"""
    try:
        return _finish_if_won(parse_view(get_view_ready()))
    except Exception as e:
        return {"error": str(e)}


def _finish_if_won(board):
    global _SETTLED_ROUND
    board["finished"] = _won(board)
    if not board["finished"]:
        if board.get("round_id") == _SETTLED_ROUND:
            _clear_settlement()
        return board
    round_id = board.get("round_id")
    if round_id and round_id == _SETTLED_ROUND:
        board["settle"] = "already-settled"
        return board
    try:
        raw = bridge("finish", timeout=20)
        board["settle"] = raw.strip()
        err = _bridge_error(raw)
        if err:
            board["error"] = "结算失败: " + err
        elif "IsFinished=False" in raw:
            board["finished"] = False
        elif "IsFinished=True" not in raw:
            board["error"] = "结算未被桥接确认: " + raw.strip()
        elif round_id:
            _SETTLED_ROUND = round_id
    except Exception as e:
        board["error"] = "结算失败: " + str(e)
        board["settle"] = "ERR " + str(e)
    return board


def tool_reset_level(_args):
    try:
        out = bridge("reset", timeout=15)
        if _bridge_error(out):
            return {"error": _bridge_error(out), "result": "error", "raw": out.strip()}
        _clear_settlement()
        board = parse_view(out)
        if not _complete_board(board):
            board = parse_view(get_view_ready())
        board["result"] = "error" if "error" in board else "ok"
        board["finished"] = False
        return board
    except Exception as e:
        return {"error": str(e), "result": "error"}


def tool_reveal_cell(args):
    x, y = _cell_coordinates(args)
    try:
        cur = parse_view(get_view_ready())
    except Exception as e:
        return {"error": str(e)}
    if "error" in cur:
        return cur
    bad = _check_coords(cur, x, y)
    if bad:
        return bad
    try:
        out = bridge(f"click {x} {y}", timeout=20)
    except Exception as e:
        return {"error": str(e)}
    board = parse_view(out) if "id=" in out else cur.copy()
    low = out.lower()
    err = _bridge_error(out)
    if "imperfect=true" in low:
        board["imperfect"] = True
        board["imperfect_note"] = "本局已记为非完美通关（拿不到完美星）"
    if err and ("bomb" in err.lower() or "died" in err.lower()):
        board["result"] = "boom"
        board["message"] = "踩到雷了，本关失败。可用 reset_level 重来。"
    elif err and "cannot click here" in err.lower():
        board["result"] = "invalid"
        board["message"] = "游戏拒绝了这次翻格。"
    elif err:
        board["result"] = "error"
        board["error"] = err
    elif not _complete_board(board):
        board["result"] = "error"
        board.setdefault("error", "翻格后没有收到完整棋盘")
    elif cur["grid"][y][x] == board["grid"][y][x]:
        board["result"] = "invalid"
        board["message"] = "这个格子当前不能翻（可能已翻开或已被标记）。"
    else:
        board["result"] = "ok"
        board = _finish_if_won(board)
    return board


def tool_flag_cell(args):
    x, y = _cell_coordinates(args)
    try:
        cur = parse_view(get_view_ready())
    except Exception as e:
        return {"error": str(e)}
    if "error" in cur:
        return cur
    bad = _check_coords(cur, x, y)
    if bad:
        return bad
    try:
        out = bridge(f"flag {x} {y}", timeout=20)
    except Exception as e:
        return {"error": str(e)}
    board = parse_view(out) if "id=" in out else cur.copy()
    err = _bridge_error(out)
    if "imperfect=true" in out.lower():
        board["imperfect"] = True
    if err and "non-bomb" in err.lower():
        board["result"] = "not_a_mine"
        board["imperfect"] = True
        board["message"] = "插旗失败：这格不是雷。旗子没插上，但本局已被记为非完美通关。"
    elif err and "cannot click here" in err.lower():
        # 二代使用通用拒绝消息，不能由它推断该格是否为雷。
        board["result"] = "invalid"
        board["message"] = "游戏拒绝了这次插旗；该消息不能判定格子是否为雷。"
    elif err:
        board["result"] = "error"
        board["error"] = err
    elif not _complete_board(board):
        board["result"] = "error"
        board.setdefault("error", "插旗后没有收到完整棋盘")
    elif cur["grid"][y][x] == board["grid"][y][x]:
        board["result"] = "invalid"
        board["message"] = "插旗没有改变该格状态。"
    else:
        board["result"] = "ok"
        board = _finish_if_won(board)
    return board


def tool_get_hint(_args):
    try:
        raw = bridge("hint", timeout=30)
        out = {"hint": raw}
        if _bridge_error(raw):
            out["error"] = _bridge_error(raw)
        return out
    except Exception as e:
        return {"error": str(e)}


def tool_get_hint1(_args):
    """只暴露一个动作，兼容旧桥接同时返回 safe/mines 的响应。"""
    try:
        raw = bridge("hint1", timeout=30)
    except Exception as e:
        return {"error": str(e)}
    out = {"raw": raw.strip()}
    err = _bridge_error(raw)
    if err:
        out["error"] = err
        return out
    safe, mines = [], []
    for ln in raw.splitlines():
        ln = ln.strip()
        if ln.startswith("safe=") and ln[5:].strip():
            safe.append(ln[5:].strip())
        elif ln.startswith("mines=") and ln[6:].strip():
            mines.append(ln[6:].strip())
    if safe:
        out["safe"] = [safe[0].split()[0]]
    elif mines:
        out["mines"] = [mines[0].split()[0]]
    else:
        out["message"] = ("当前没有可推出的下一步（可能需要猜测）"
                          if "no-step" in raw.splitlines() else "解析不到可执行步骤")
    return out


def tool_autofinish(_args):
    try:
        out = bridge("autofinish", timeout=25)
    except Exception as e:
        return {"error": str(e)}
    res = {"raw": out.strip()}
    if _bridge_error(out):
        res["error"] = _bridge_error(out)
        return res
    for ln in out.splitlines():
        if ln.startswith("CanAutoFinish="):
            res["can_autofinish"] = (ln.split("=", 1)[1].strip() == "True")
        elif ln.startswith("TryAutoFinish invoked"):
            res["done"] = True
    if not res.get("can_autofinish"):
        res["message"] = "游戏认为还不能自动完成，请继续推理。"
    try:
        board = _finish_if_won(parse_view(get_view_ready()))
        res["board"] = board
        if "error" in board:
            res["error"] = board["error"]
    except Exception as e:
        res["error"] = str(e)
    return res


def tool_imperfect_status(args):
    """区分当前局状态和指定关卡的存档记录，不吞掉查询失败。"""
    requested = args.get("puzzle")
    if requested is not None and (not isinstance(requested, str) or not requested.strip()
                                  or any(c in requested for c in "\r\n")):
        return {"error": "puzzle 必须是非空的单行关卡 ID"}
    try:
        raw = bridge("imperfect", timeout=15)
    except Exception as e:
        raw = "ERR " + str(e)
    res = {"raw": raw.strip()}
    current = None
    for ln in raw.splitlines():
        if ln.startswith("Imperfect="):
            res["imperfect"] = ln.split("=", 1)[1].strip() == "True"
        elif ln.startswith("puzzle="):
            current = ln.split("=", 1)[1].strip()
    if _bridge_error(raw):
        if not requested:
            res["error"] = _bridge_error(raw)
            return res
        res["current_status_error"] = _bridge_error(raw)
    target = requested or current
    if not target:
        res["error"] = "桥接没有返回当前关卡 ID"
        return res
    res["puzzle"] = target
    if current and current != target:
        res["current_puzzle"] = current
    try:
        perfect = bridge("perfect " + target, timeout=15)
        if _bridge_error(perfect):
            res["error"] = _bridge_error(perfect)
            return res
        bits = None
        for ln in perfect.splitlines():
            t = ln.strip()
            if t.startswith("IsLevelPerfect="):
                res["perfect_in_save"] = t.split("=", 1)[1].strip() == "True"
            elif t.startswith("IsLevelUltimatePerfect="):
                res["ultimate_perfect"] = t.split("=", 1)[1].strip() == "True"
            elif t.startswith("rawBits="):
                v = t.split("=", 1)[1].strip()
                bits = int(v.split()[0])
            elif t.startswith("replayCount(bits3-5)="):
                res["replay_count"] = int(t.split("=", 1)[1].strip())
        if bits is not None:
            res["raw_bits"] = bits
            res["raw_bits_binary"] = format(bits, "08b")
            res["_decode"] = {"bit0_perfect": bool(bits & 1), "bit2_finished": bool(bits & 4),
                              "bits3_5_replay_count": (bits >> 3) & 7,
                              "bit6_ultimate": bool(bits & 0x40)}
            res.setdefault("perfect_in_save", bool(bits & 1))
            res.setdefault("ultimate_perfect", bool(bits & 0x40))
            res.setdefault("replay_count", (bits >> 3) & 7)
            if bits == 0:
                res["message"] = "这关在存档里没有记录（未通关过）"
        if "perfect_in_save" not in res:
            res["error"] = "桥接没有返回完美通关记录"
    except Exception as e:
        res["error"] = "查询完美记录失败: " + str(e)
    if res.get("imperfect"):
        res["message"] = "当前局已被记为非完美通关（踩雷或插错旗）。"
    return res


def tool_list_rules(_args):
    try:
        raw = bridge("rules", timeout=15)
        out = {"rules": raw}
        if _bridge_error(raw):
            out["error"] = _bridge_error(raw)
        return out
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
    if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
        return error(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid request")
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}
    if not isinstance(params, dict):
        return error(msg_id, -32602, "params must be an object")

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
        if not isinstance(name, str) or not isinstance(args, dict):
            return error(msg_id, -32602, "tool name and arguments must be a string and an object")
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
            sys.stdout.write(json.dumps(error(None, -32700, "parse error")) + "\n")
            sys.stdout.flush()
            continue
        out = handle(msg)
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
