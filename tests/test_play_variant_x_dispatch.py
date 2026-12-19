"""Standalone [X] and [X'] use their separate cross solvers."""
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class CrossDispatchTests(unittest.TestCase):
    def test_standalone_x_is_supported_but_x_prime_is_not(self):
        for puzzle_id in ("[X]5x5-10-10000", "[X]8x8-26-10001"):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertTrue(play_variant.is_cross_variant(puzzle_id))
                self.assertTrue(play_variant.supports_cross_solver(puzzle_id))
        for puzzle_id in ("[X']5x5-10-10000", "[X][@c]5x5-10-10000",
                          "[D][X]5x5-10-10000", "[X]5x5-10-10000[D]", None):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertFalse(play_variant.supports_cross_solver(puzzle_id))
        self.assertFalse(play_variant.is_cross_variant("[X']"))

    def run_with_mocks(self, puzzle_id, rules, board="##\n##"):
        view = f"id={puzzle_id}\nsize=2x2\n{board}\nlegend #=unknown\n"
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
            bridge_mock = stack.enter_context(mock.patch.object(play_variant, "bridge_cmd", side_effect=bridge))
            solvers = {
                "x": stack.enter_context(mock.patch.object(play_variant.xsolve, "solve", return_value=({(0, 1)}, {(1, 1)}))),
                "n": stack.enter_context(mock.patch.object(play_variant.nsolve, "solve", return_value=(set(), set()))),
                "l": stack.enter_context(mock.patch.object(play_variant.lsolve, "solve", return_value=(set(), set()))),
                "m": stack.enter_context(mock.patch.object(play_variant.msolve, "solve", return_value=(set(), set()))),
                "b": stack.enter_context(mock.patch.object(play_variant.bsolve, "solve", return_value=(set(), set()))),
                "d": stack.enter_context(mock.patch.object(play_variant.dsolve, "solve", return_value=(set(), set()))),
                "t": stack.enter_context(mock.patch.object(play_variant.tsolve, "solve", return_value=(set(), set()))),
                "xprime": stack.enter_context(mock.patch.object(play_variant.xprimesolve, "solve", return_value=(set(), set()))),
                "fallback": stack.enter_context(mock.patch.object(play_variant, "deduce", return_value=(set(), set()))),
            }
            play_variant.play("test")
        return solvers, bridge_mock

    def test_standalone_x_dispatches_only_to_x_solver(self):
        for rules in ("[X]", ""):
            with self.subTest(rules=rules):
                solvers, bridge = self.run_with_mocks("[X]2x2-2-10000", rules)
                solvers["x"].assert_called_once_with([["#", "#"], ["#", "#"]], 2, 2, 2)
                for name, solver in solvers.items():
                    if name != "x":
                        solver.assert_not_called()
                self.assertIn(mock.call("flag 0 1"), bridge.call_args_list)
                self.assertIn(mock.call("click 1 1"), bridge.call_args_list)

    def test_composite_x_stops_before_any_solver_or_action(self):
        for puzzle_id, rules in (("[D][X]2x2-2-10000", "[D] [X]"),
                                 ("[X][@c]2x2-2-10000", "[X]"),
                                 ("[X]2x2-2-10000[D]", "[D] [X]")):
            with self.subTest(puzzle_id=puzzle_id):
                solvers, bridge = self.run_with_mocks(puzzle_id, rules)
                for solver in solvers.values():
                    solver.assert_not_called()
                self.assertFalse(any(call.args[0].startswith(("flag ", "click "))
                                     for call in bridge.call_args_list))

    def test_x_prime_uses_ring_cross_solver(self):
        solvers, _bridge = self.run_with_mocks("[X']2x2-2-10000", "[X']")
        solvers["x"].assert_not_called()
        solvers["xprime"].assert_called_once_with([ ["#", "#"], ["#", "#"] ], 2, 2, 2)
        solvers["fallback"].assert_not_called()


if __name__ == "__main__":
    unittest.main()
