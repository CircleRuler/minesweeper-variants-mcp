"""Only standalone [B] may reach the balanced rows and columns solver."""
import contextlib
import io
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class BalancedDispatchTests(unittest.TestCase):
    def test_standalone_b_is_supported(self):
        for puzzle_id in (
            "[B]5x5-10-10000",
            "[B]6x6-12-10000",
            "[B]7x7-21-10000",
            "[B]8x8-24-10000",
        ):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertTrue(play_variant.supports_balanced_solver(puzzle_id))
                self.assertTrue(play_variant.is_balanced_variant(puzzle_id))

    def test_composite_b_is_not_supported(self):
        for puzzle_id in (
            "[B][N][@c]6x6-12-10042",
            "[B][P]5x5-10-10000",
            "[T][B]5x5-10-10000",
            "[D][B]5x5-10-10000",
            "[B][D]5x5-10-10000",
        ):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertTrue(play_variant.is_balanced_variant(puzzle_id))
                self.assertFalse(play_variant.supports_balanced_solver(puzzle_id))

    def test_b_prime_is_excluded(self):
        for puzzle_id in ("[B']5x5-10-10000", "[B'][T]5x5-10-10000", None):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertFalse(play_variant.is_balanced_variant(puzzle_id or ""))
                self.assertFalse(play_variant.supports_balanced_solver(puzzle_id))

    def play_with_mocks(self, puzzle_id, rules):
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
            bridge_mock = stack.enter_context(mock.patch.object(play_variant, "bridge_cmd", side_effect=bridge))
            solvers = {
                "b": stack.enter_context(mock.patch.object(play_variant.bsolve, "solve", return_value=({(0, 0)}, {(1, 0)}))),
                "d": stack.enter_context(mock.patch.object(play_variant.dsolve, "solve", return_value=(set(), set()))),
                "t": stack.enter_context(mock.patch.object(play_variant.tsolve, "solve", return_value=(set(), set()))),
                "fallback": stack.enter_context(mock.patch.object(play_variant, "deduce", return_value=(set(), set()))),
            }
            play_variant.play("test")
        return solvers, bridge_mock

    def test_actual_standalone_b_dispatch(self):
        solvers, bridge = self.play_with_mocks("[B]2x2-2-10000", "[B] 行列均衡")
        solvers["b"].assert_called_once_with([["#", "#"], ["#", "#"]], 2, 2, 2)
        for name in ("d", "t", "fallback"):
            solvers[name].assert_not_called()
        self.assertIn(mock.call("flag 0 0"), bridge.call_args_list)
        self.assertIn(mock.call("click 1 0"), bridge.call_args_list)

    def test_actual_composite_b_guard_precedes_every_solver(self):
        for puzzle_id, rules in (
            ("[B][T]2x2-2-10000", "[B] [T] 无三连"),
            ("[B][D]2x2-2-10000", "[B] [D]"),
            ("[B][Q]2x2-2-10000", "[B] [Q] 2x2"),
            ("[B][X]2x2-2-10000", ""),
        ):
            with self.subTest(puzzle_id=puzzle_id):
                solvers, bridge = self.play_with_mocks(puzzle_id, rules)
                for solver in solvers.values():
                    solver.assert_not_called()
                self.assertFalse(any(call.args[0].startswith(("flag ", "click ")) for call in bridge.call_args_list))

    def test_actual_b_prime_does_not_reach_balanced_solver(self):
        solvers, _ = self.play_with_mocks("[B']2x2-2-10000", "[B']")
        solvers["b"].assert_not_called()
        solvers["fallback"].assert_called_once()

    def test_existing_composite_d_guard_still_precedes_t(self):
        solvers, _ = self.play_with_mocks("[D][T]2x2-2-10000", "[D] [T] 无三连")
        for solver in solvers.values():
            solver.assert_not_called()


if __name__ == "__main__":
    unittest.main()
