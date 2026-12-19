"""Dispatch checks for standalone [S] snake puzzles."""
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class SnakeDispatchTests(unittest.TestCase):
    def test_standalone_s_matches_snake_solver_only(self):
        puzzle_id = "[S]7x7-20-10011"
        self.assertTrue(play_variant.supports_snake_solver(puzzle_id))
        self.assertFalse(play_variant.supports_ring_solver(puzzle_id))
        self.assertFalse(play_variant.supports_snake_solver("[D][S]7x7-20-10011"))

    def test_standalone_s_dispatches_to_ssolve(self):
        view = "id=[S]2x2-2-10000\nsize=2x2\n##\n##\nlegend #=unknown\n"

        def bridge(command):
            if command == "sets":
                return "count=1"
            if command == "rules":
                return "[S] Snake"
            if command == "view":
                return view
            return "ok"

        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(mock.patch.object(
                play_variant, "launch", return_value=(object(), None, True)))
            stack.enter_context(mock.patch.object(play_variant.time, "sleep"))
            bridge_mock = stack.enter_context(mock.patch.object(
                play_variant, "bridge_cmd", side_effect=bridge))
            snake = stack.enter_context(mock.patch.object(
                play_variant.ssolve, "solve",
                return_value=({(0, 0)}, {(1, 0)})))
            ring = stack.enter_context(mock.patch.object(
                play_variant.wsolve, "solve", return_value=(set(), set())))
            fallback = stack.enter_context(mock.patch.object(
                play_variant, "deduce", return_value=(set(), set())))
            play_variant.play("test")

        snake.assert_called_once_with([["#", "#"], ["#", "#"]], 2, 2, 2)
        ring.assert_not_called()
        fallback.assert_not_called()
        self.assertIn(mock.call("flag 0 0"), bridge_mock.call_args_list)
        self.assertIn(mock.call("click 1 0"), bridge_mock.call_args_list)


if __name__ == "__main__":
    unittest.main()
