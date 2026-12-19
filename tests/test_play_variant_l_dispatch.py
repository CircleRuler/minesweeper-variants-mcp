"""Only standalone [L] may use the ordinary eight-neighbor liar solver."""
import contextlib
import io
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class LiarDispatchTests(unittest.TestCase):
    def test_standalone_l_is_supported(self):
        for puzzle_id in (
            "[L]5x5-10-10000",
            "[L]6x6-14-10000",
            "[L]7x7-20-10008",
            "[L]8x8-26-10000",
        ):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertTrue(play_variant.is_liar_variant(puzzle_id))
                self.assertTrue(play_variant.supports_liar_solver(puzzle_id))

    def test_composite_l_and_suffixes_are_not_supported(self):
        for puzzle_id in (
            "[L][M][@c]5x5-10-10000",
            "[L][@c]5x5-10-10000",
            "[D][L]5x5-10-10000",
            "[B][L]5x5-10-10000",
            "[T][L]5x5-10-10000",
            "[L][X]5x5-10-10000",
            "[L]5x5-10-10000[D]",
        ):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertTrue(play_variant.is_liar_variant(puzzle_id))
                self.assertFalse(play_variant.supports_liar_solver(puzzle_id))

    def test_l_prime_and_missing_ids_are_excluded(self):
        for puzzle_id in ("[L']5x5-10-10000", "[L'][T]5x5-10-10000", None, ""):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertFalse(play_variant.is_liar_variant(puzzle_id or ""))
                self.assertFalse(play_variant.supports_liar_solver(puzzle_id))

    def test_incomplete_or_non_ascii_ids_are_not_supported(self):
        for puzzle_id in ("[L]5x5-", "[L]5x5-10", "[L]5x5-10-10000tail", "[L]５x5-10-10000"):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertFalse(play_variant.supports_liar_solver(puzzle_id))

    def test_l_single_digit_clues_keep_original_view_format(self):
        text = "id=[L]3x2-2-10000\nsize=3x2\n019\n#Q_\nlegend\nclue 0,0=10\n"
        self.assertEqual(play_variant.parse_view(text), (
            "[L]3x2-2-10000", 3, 2,
            [["0", "1", "9"], ["#", "Q", "_"]],
        ))

    def play_with_mocks(self, puzzle_id, rules, board="##\n##"):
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
                "l": stack.enter_context(mock.patch.object(play_variant.lsolve, "solve", return_value=({(0, 1)}, {(1, 1)}))),
                "m": stack.enter_context(mock.patch.object(play_variant.msolve, "solve", return_value=(set(), set()))),
                "b": stack.enter_context(mock.patch.object(play_variant.bsolve, "solve", return_value=(set(), set()))),
                "d": stack.enter_context(mock.patch.object(play_variant.dsolve, "solve", return_value=(set(), set()))),
                "t": stack.enter_context(mock.patch.object(play_variant.tsolve, "solve", return_value=(set(), set()))),
                "fallback": stack.enter_context(mock.patch.object(play_variant, "deduce", return_value=(set(), set()))),
            }
            play_variant.play("test")
        return solvers, bridge_mock

    def test_actual_pure_l_dispatch(self):
        for rules in ("[L]", ""):
            with self.subTest(rules=rules):
                solvers, bridge = self.play_with_mocks("[L]2x2-2-10000", rules)
                solvers["l"].assert_called_once_with([["#", "#"], ["#", "#"]], 2, 2, 2)
                for name in ("m", "b", "d", "t", "fallback"):
                    solvers[name].assert_not_called()
                self.assertIn(mock.call("flag 0 1"), bridge.call_args_list)
                self.assertIn(mock.call("click 1 1"), bridge.call_args_list)

    def test_actual_l_dispatch_preserves_visible_zero_and_nine(self):
        solvers, _ = self.play_with_mocks("[L]2x2-2-10000", "[L]", "09\n##")
        solvers["l"].assert_called_once_with([["0", "9"], ["#", "#"]], 2, 2, 2)

    def test_actual_unsupported_l_guard_precedes_every_solver(self):
        for puzzle_id, rules in (
            ("[T][L]2x2-2-10000", "[T] 无三连"),
            ("[D][L]2x2-2-10000", "[D]"),
            ("[B][L]2x2-2-10000", "[B]"),
            ("[L][M][@c]2x2-2-10000", "[M]"),
            ("[Q][L]2x2-2-10000", "[Q] 2x2"),
            ("[L][X]2x2-2-10000", ""),
            ("[L]2x2-2-10000[D]", "[D]"),
            ("[L][@c]2x2-2-10000", "[L]"),
        ):
            with self.subTest(puzzle_id=puzzle_id):
                solvers, bridge = self.play_with_mocks(puzzle_id, rules)
                for solver in solvers.values():
                    solver.assert_not_called()
                self.assertFalse(any(call.args[0].startswith(("flag ", "click ")) for call in bridge.call_args_list))

    def test_existing_m_b_d_guards_still_precede_t(self):
        for puzzle_id, rules in (
            ("[B][T]2x2-2-10000", "[B] [T] 无三连"),
            ("[D][T]2x2-2-10000", "[D] [T] 无三连"),
            ("[T][M][@c]2x2-2-10000", "[M] [T] 无三连"),
        ):
            with self.subTest(puzzle_id=puzzle_id):
                solvers, _ = self.play_with_mocks(puzzle_id, rules)
                for solver in solvers.values():
                    solver.assert_not_called()

    def test_actual_l_prime_does_not_reach_liar_solver(self):
        solvers, _ = self.play_with_mocks("[L']2x2-2-10000", "[L']")
        solvers["l"].assert_not_called()
        solvers["fallback"].assert_called_once()


if __name__ == "__main__":
    unittest.main()
