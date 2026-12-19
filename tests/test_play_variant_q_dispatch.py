"""Dispatch checks for standalone [Q] versus composite Q rules."""
import contextlib
import io
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class SquareDispatchTests(unittest.TestCase):
    def test_standalone_q_is_supported(self):
        for puzzle_id in (
            "[Q]5x5-10-10000",
            "[Q]6x6-14-10000",
            "[Q]7x7-20-10000",
            "[Q]8x8-26-10000",
        ):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertTrue(play_variant.supports_square_solver(puzzle_id))

    def test_composite_q_is_not_supported(self):
        for puzzle_id in (
            "[Q][P]7x7-20-10000",
            "[B][Q]5x5-10-10000",
            "[Q][M][@c]5x5-10-10000",
            "[Q]5x5-10-10000[D]",
        ):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertFalse(play_variant.supports_square_solver(puzzle_id))

    def _run_with_mocks(self, puzzle_id, rules):
        view = f"id={puzzle_id}\nsize=2x2\n##\n##\nlegend #=unknown\n"

        def bridge(command):
            if command == "sets":
                return "count=1"
            if command == "rules":
                return rules
            if command == "view":
                return view
            return "ok"

        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(mock.patch.object(play_variant, "launch", return_value=(object(), None, True)))
            stack.enter_context(mock.patch.object(play_variant.time, "sleep"))
            bridge = stack.enter_context(mock.patch.object(play_variant, "bridge_cmd", side_effect=bridge))
            q = stack.enter_context(mock.patch.object(play_variant.qsolve, "solve", return_value=({(0, 0)}, {(1, 0)})))
            fallback = stack.enter_context(mock.patch.object(play_variant, "deduce", return_value=(set(), set())))
            play_variant.play("test")
        return q, fallback, bridge

    def test_standalone_q_dispatches_to_qsolve(self):
        q, fallback, bridge = self._run_with_mocks("[Q]2x2-2-10000", "[Q] 无方")
        q.assert_called_once_with([["#", "#"], ["#", "#"]], 2, 2, 2, True)
        fallback.assert_not_called()
        self.assertIn(mock.call("flag 0 0"), bridge.call_args_list)
        self.assertIn(mock.call("click 1 0"), bridge.call_args_list)

    def test_composite_q_does_not_dispatch_to_qsolve(self):
        q, fallback, bridge = self._run_with_mocks("[Q][P]2x2-2-10000", "[Q] [P]")
        q.assert_not_called()
        fallback.assert_not_called()
        self.assertFalse(any(call.args[0].startswith(("flag ", "click "))
                            for call in bridge.call_args_list))


if __name__ == "__main__":
    unittest.main()
