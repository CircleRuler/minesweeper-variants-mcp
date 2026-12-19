"""Dispatch checks for standalone [O] puzzles."""
import contextlib
import io
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class ODispatchTests(unittest.TestCase):
    def test_only_standalone_o_ids_are_supported(self):
        self.assertTrue(play_variant.supports_o_solver("[O]7x7-20-10008"))
        for puzzle_id in ("[O][M][@c]7x7-20-10008",
                          "[M][O]7x7-20-10008",
                          "[O]7x7-20-10008[D]",
                          "[O']7x7-20-10008"):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertFalse(play_variant.supports_o_solver(puzzle_id))

    def test_standalone_o_dispatches_to_osolve(self):
        view = "id=[O]2x2-2-10000\nsize=2x2\n##\n##\nlegend #=unknown\n"

        def bridge(command):
            if command == "sets":
                return "count=1"
            if command == "rules":
                return "[O]"
            if command == "view":
                return view
            return "ok"

        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(mock.patch.object(
                play_variant, "launch", return_value=(object(), None, True)))
            stack.enter_context(mock.patch.object(play_variant.time, "sleep"))
            bridge = stack.enter_context(mock.patch.object(
                play_variant, "bridge_cmd", side_effect=bridge))
            solver = stack.enter_context(mock.patch.object(
                play_variant.osolve, "solve",
                return_value=({(0, 0)}, {(1, 0)})))
            fallback = stack.enter_context(mock.patch.object(
                play_variant, "deduce", return_value=(set(), set())))
            play_variant.play("test")

        solver.assert_called_once_with([ ["#", "#"], ["#", "#"] ], 2, 2, 2)
        fallback.assert_not_called()
        self.assertIn(mock.call("flag 0 0"), bridge.call_args_list)
        self.assertIn(mock.call("click 1 0"), bridge.call_args_list)


if __name__ == "__main__":
    unittest.main()
