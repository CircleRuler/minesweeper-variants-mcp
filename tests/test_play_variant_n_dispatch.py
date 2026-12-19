"""Only standalone checkerboard [N][@c] puzzles use the signed solver."""
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class NegativeDispatchTests(unittest.TestCase):
    def test_only_standalone_checkerboard_n_is_supported(self):
        self.assertTrue(play_variant.is_negative_variant("[N][@c]5x5-10-10000"))
        for puzzle_id in ("[N][@c]5x5-10-10000", "[N][@c]8x8-26-12500"):
            self.assertTrue(play_variant.supports_negative_solver(puzzle_id))
        self.assertFalse(play_variant.is_negative_variant("[N']5x5-10-10000"))
        for puzzle_id in ("[N]5x5-10-10000", "[N][X][@c]5x5-10-10000",
                          "[N][@s]5x5-10-10000", "[N][@c]5x5-10-10000[D]", None):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertFalse(play_variant.supports_negative_solver(puzzle_id))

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
                "n": stack.enter_context(mock.patch.object(play_variant.nsolve, "solve", return_value=({(0, 1)}, {(1, 1)}))),
                "l": stack.enter_context(mock.patch.object(play_variant.lsolve, "solve", return_value=(set(), set()))),
                "m": stack.enter_context(mock.patch.object(play_variant.msolve, "solve", return_value=(set(), set()))),
                "b": stack.enter_context(mock.patch.object(play_variant.bsolve, "solve", return_value=(set(), set()))),
                "d": stack.enter_context(mock.patch.object(play_variant.dsolve, "solve", return_value=(set(), set()))),
                "t": stack.enter_context(mock.patch.object(play_variant.tsolve, "solve", return_value=(set(), set()))),
                "fallback": stack.enter_context(mock.patch.object(play_variant, "deduce", return_value=(set(), set()))),
            }
            play_variant.play("test")
        return solvers, bridge_mock

    def test_supported_n_uses_only_signed_solver(self):
        solvers, bridge = self.run_with_mocks("[N][@c]2x2-2-10000", "[N]")
        solvers["n"].assert_called_once_with([["#", "#"], ["#", "#"]], 2, 2, 2)
        for name in ("l", "m", "b", "d", "t", "fallback"):
            solvers[name].assert_not_called()
        self.assertIn(mock.call("flag 0 1"), bridge.call_args_list)
        self.assertIn(mock.call("click 1 1"), bridge.call_args_list)

    def test_unsupported_n_composites_stop_before_every_solver(self):
        for puzzle_id, rules in (("[N][X][@c]2x2-2-10000", "[N] [X]"),
                                 ("[N]2x2-2-10000", "[N]"),
                                 ("[N][@c]2x2-2-10000[D]", "[N] [D]")):
            with self.subTest(puzzle_id=puzzle_id):
                solvers, bridge = self.run_with_mocks(puzzle_id, rules)
                for solver in solvers.values():
                    solver.assert_not_called()
                self.assertFalse(any(call.args[0].startswith(("flag ", "click "))
                                     for call in bridge.call_args_list))


if __name__ == "__main__":
    unittest.main()
