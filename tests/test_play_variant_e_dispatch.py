"""Only standalone [E] puzzles use the cave-ray solver."""
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class EDispatchTests(unittest.TestCase):
    def test_only_exact_standalone_e_is_supported(self):
        for puzzle_id in ("[E]5x5-10-10000", "[E]8x8-26-10001"):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertTrue(play_variant.is_cave_variant(puzzle_id))
                self.assertTrue(play_variant.supports_cave_solver(puzzle_id))
        for text in ("[D][E]5x5-10-10000", "[E][@c]5x5-10-10000",
                     "[E]5x5-10-10000[D]", "[E']5x5-10-10000"):
            with self.subTest(text=text):
                self.assertFalse(play_variant.supports_cave_solver(text))
        self.assertFalse(play_variant.is_cave_variant("[E']"))
        self.assertTrue(play_variant.is_cave2_variant("[E']"))

    def test_parse_view_restores_multidigit_e_clues(self):
        text = ("id=[E]8x8-20-10000\nsize=2x2\n??\n##\n"
                "legend: # unknown | ? see clues\nclue 1,0=12\n")
        pid, width, height, grid = play_variant.parse_view(text)
        self.assertEqual((pid, width, height), ("[E]8x8-20-10000", 2, 2))
        self.assertEqual(grid, [["?", "12"], ["#", "#"]])

    def run_with_mocks(self, puzzle_id, rules):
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
            stack.enter_context(mock.patch.object(
                play_variant, "launch", return_value=(object(), None, True)))
            stack.enter_context(mock.patch.object(play_variant.time, "sleep"))
            bridge_mock = stack.enter_context(mock.patch.object(
                play_variant, "bridge_cmd", side_effect=bridge))
            solvers = {
                "e": stack.enter_context(mock.patch.object(
                    play_variant.esolve, "solve", return_value=({(0, 1)}, {(1, 1)}))),
                "p": stack.enter_context(mock.patch.object(
                    play_variant.psolve, "solve", return_value=(set(), set()))),
                "x": stack.enter_context(mock.patch.object(
                    play_variant.xsolve, "solve", return_value=(set(), set()))),
                "n": stack.enter_context(mock.patch.object(
                    play_variant.nsolve, "solve", return_value=(set(), set()))),
                "l": stack.enter_context(mock.patch.object(
                    play_variant.lsolve, "solve", return_value=(set(), set()))),
                "m": stack.enter_context(mock.patch.object(
                    play_variant.msolve, "solve", return_value=(set(), set()))),
                "b": stack.enter_context(mock.patch.object(
                    play_variant.bsolve, "solve", return_value=(set(), set()))),
                "d": stack.enter_context(mock.patch.object(
                    play_variant.dsolve, "solve", return_value=(set(), set()))),
                "t": stack.enter_context(mock.patch.object(
                    play_variant.tsolve, "solve", return_value=(set(), set()))),
                "fallback": stack.enter_context(mock.patch.object(
                    play_variant, "deduce", return_value=(set(), set()))),
            }
            play_variant.play("test")
        return solvers, bridge_mock

    def test_standalone_e_dispatches_only_to_e_solver(self):
        for rules in ("[E]", ""):
            with self.subTest(rules=rules):
                solvers, bridge = self.run_with_mocks("[E]2x2-2-10000", rules)
                solvers["e"].assert_called_once_with(
                    [["#", "#"], ["#", "#"]], 2, 2, 2)
                for name, solver in solvers.items():
                    if name != "e":
                        solver.assert_not_called()
                self.assertIn(mock.call("flag 0 1"), bridge.call_args_list)
                self.assertIn(mock.call("click 1 1"), bridge.call_args_list)

    def test_e_composites_and_e_prime_stop_without_solver_actions(self):
        for puzzle_id, rules in (("[D][E]2x2-2-10000", "[D] [E]"),
                                 ("[E][@c]2x2-2-10000", "[E]"),
                                 ("[E]2x2-2-10000[D]", "[D] [E]"),
                                 ("[E']2x2-2-10000", "[E']")):
            with self.subTest(puzzle_id=puzzle_id):
                solvers, bridge = self.run_with_mocks(puzzle_id, rules)
                for solver in solvers.values():
                    solver.assert_not_called()
                self.assertFalse(any(call.args[0].startswith(("flag ", "click "))
                                     for call in bridge.call_args_list))


if __name__ == "__main__":
    unittest.main()
