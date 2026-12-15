"""Offline contract tests for the Python side of the game bridge."""
from __future__ import annotations

import importlib.util
import json
import pathlib
import socket
import sys
import threading
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MCP_PATH = ROOT / "mcp" / "mcp_server.py"
sys.path.insert(0, str(MCP_PATH.parent))
spec = importlib.util.spec_from_file_location("mcp_server", MCP_PATH)
mcp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mcp)


def view(round_id="r1", grid=("#1", "##"), puzzle="[V]5x5-test"):
    width = len(grid[0])
    height = len(grid)
    return (f"id={puzzle}\nround_id={round_id}\nsize={width}x{height}\n"
            + "\n".join(grid) + "\nlegend: board\n")


class FakeBridgeServer:
    """Tiny loopback bridge that deliberately fragments its response."""
    def __init__(self, response, pieces=(2, 5, 3)):
        self.response = response.encode("utf-8")
        self.pieces = pieces
        self.request = None
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        with self.listener:
            conn, _ = self.listener.accept()
            with conn:
                data = bytearray()
                while b"\n" not in data:
                    part = conn.recv(1024)
                    if not part:
                        break
                    data.extend(part)
                self.request = bytes(data)
                offset = 0
                for size in self.pieces:
                    if offset >= len(self.response):
                        break
                    conn.sendall(self.response[offset:offset + size])
                    offset += size
                if offset < len(self.response):
                    conn.sendall(self.response[offset:])

    def close(self):
        self.thread.join(timeout=2)
        self.listener.close()


class BridgeIoTests(unittest.TestCase):
    def test_reads_all_tcp_fragments_until_eof_and_sends_newline(self):
        response = "id=题目\nsize=3x2\nabc\ndef\nlegend: end\n"
        server = FakeBridgeServer(response)
        try:
            with mock.patch.object(mcp, "PORT", server.port):
                actual = mcp.bridge("view", timeout=2)
            self.assertEqual(actual, response)
            self.assertEqual(server.request, b"view\n")
        finally:
            server.close()

    def test_incomplete_tcp_response_times_out_instead_of_returning_truncated_data(self):
        left, right = socket.socketpair()
        try:
            def held_connection(address, timeout=None):
                left.settimeout(timeout)
                return left
            thread = threading.Thread(target=lambda: right.sendall(b"partial"), daemon=True)
            thread.start()
            with mock.patch.object(mcp.socket, "create_connection", side_effect=held_connection):
                with self.assertRaises(TimeoutError):
                    mcp.bridge("view", timeout=0.03)
            right.close()
            thread.join(timeout=1)
        finally:
            left.close()
            right.close()


class LauncherTransportTests(unittest.TestCase):
    def test_launcher_bridge_cmd_reads_fragmented_response_to_eof(self):
        launcher_path = ROOT / "mcp" / "launcher.py"
        launcher_spec = importlib.util.spec_from_file_location("mcp_launcher", launcher_path)
        launcher = importlib.util.module_from_spec(launcher_spec)
        launcher_spec.loader.exec_module(launcher)
        response = "scene=Menu\n" + ("x" * 70000)
        server = FakeBridgeServer(response, pieces=(17, 65536, 29))
        try:
            with mock.patch.object(launcher, "PORT", server.port):
                actual = launcher.bridge_cmd("scene", timeout=2)
            self.assertEqual(actual, response)
            self.assertEqual(server.request, b"scene\n")
        finally:
            server.close()


class BoardAndSettlementTests(unittest.TestCase):
    def setUp(self):
        mcp._clear_settlement()

    def test_parser_requires_complete_rectangular_board_and_reads_round_id(self):
        board = mcp.parse_view(view())
        self.assertEqual(board["round_id"], "r1")
        self.assertEqual(board["grid"], ["#1", "##"])
        incomplete = mcp.parse_view("id=p\nround_id=r\nsize=2x2\n##\nlegend: x\n")
        self.assertIn("error", incomplete)

    def test_repeated_board_reads_settle_once_per_round(self):
        raw = view(grid=("11", "11"))
        with mock.patch.object(mcp, "get_view_ready", return_value=raw), \
             mock.patch.object(mcp, "bridge", return_value="IsFinished=True\nWin() invoked\n") as bridge:
            first = mcp.tool_get_board({})
            second = mcp.tool_get_board({})
        self.assertTrue(first["finished"])
        self.assertEqual(first["settle"], "IsFinished=True\nWin() invoked")
        self.assertEqual(second["settle"], "already-settled")
        bridge.assert_called_once_with("finish", timeout=20)

    def test_new_round_and_reset_reopen_settlement(self):
        completed = view(round_id="r1", grid=("11", "11"))
        with mock.patch.object(mcp, "bridge", return_value="IsFinished=True\nWin() invoked\n") as bridge:
            mcp._finish_if_won(mcp.parse_view(completed))
            self.assertEqual(mcp._finish_if_won(mcp.parse_view(completed))["settle"], "already-settled")
            newer = mcp.parse_view(view(round_id="r2", grid=("11", "11")))
            mcp._finish_if_won(newer)
            self.assertEqual(bridge.call_count, 2)
            mcp._SETTLED_ROUND = "r2"
            with mock.patch.object(mcp, "get_view_ready", return_value=view(round_id="r3")):
                reset = mcp.tool_reset_level({})
            self.assertEqual(reset["round_id"], "r3")
            self.assertIsNone(mcp._SETTLED_ROUND)

    def test_finish_error_is_not_reported_as_success(self):
        board = mcp.parse_view(view(grid=("11", "11")))
        with mock.patch.object(mcp, "bridge", return_value="ERR main thread timeout\n"):
            result = mcp._finish_if_won(board)
        self.assertTrue(result["finished"])
        self.assertIn("error", result)

    def test_reset_error_is_reported_to_caller(self):
        with mock.patch.object(mcp, "bridge", return_value="ERR reset failed\n"):
            result = mcp.tool_reset_level({})
        self.assertEqual(result["result"], "error")
        self.assertIn("reset failed", result["error"])


class ToolContractTests(unittest.TestCase):
    def setUp(self):
        mcp._clear_settlement()

    def test_get_hint1_exposes_at_most_one_action(self):
        with mock.patch.object(mcp, "bridge", return_value="safe=1,2 3,4\nmines=5,6 7,8\n"):
            result = mcp.tool_get_hint1({})
        self.assertEqual(result["safe"], ["1,2"])
        self.assertNotIn("mines", result)

    def test_wrong_flag_feedback_does_not_claim_second_generation_cell_is_safe(self):
        before = mcp.parse_view(view(grid=("##", "##")))
        after = mcp.parse_view(view(grid=("##", "##")))
        with mock.patch.object(mcp, "get_view_ready", return_value=view(grid=("##", "##"))), \
             mock.patch.object(mcp, "bridge", return_value="EX InvalidOperationException: You cannot click here\n"):
            result = mcp.tool_flag_cell({"x": 0, "y": 0})
        self.assertEqual(result["result"], "invalid")
        self.assertNotIn("not_a_mine", result["message"])

    def test_bridge_errors_are_propagated_as_mcp_tool_errors(self):
        with mock.patch.dict(mcp.HANDLERS, {"list_rules": lambda _: {"rules": "", "error": "ERR unavailable"}}):
            response = mcp.handle({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                                    "params": {"name": "list_rules", "arguments": {}}})
        self.assertTrue(response["result"]["isError"])
        payload = json.loads(response["result"]["content"][0]["text"])
        self.assertEqual(payload["error"], "ERR unavailable")

    def test_invalid_json_rpc_params_are_rejected(self):
        response = mcp.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": []})
        self.assertEqual(response["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()
