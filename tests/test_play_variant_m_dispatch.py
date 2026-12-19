"""Weighted clues require the standalone checkerboard [M][@c] model."""
import contextlib
import io
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class WeightedDispatchTests(unittest.TestCase):
    def test_standalone_checkerboard_m_is_supported(self):
        for puzzle_id in (
            "[M][@c]5x5-10-10000",
            "[M][@c]6x6-14-10000",
            "[M][@c]7x7-20-10014",
            "[M][@c]8x8-26-10000",
        ):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertTrue(play_variant.is_weighted_variant(puzzle_id))
                self.assertTrue(play_variant.supports_weighted_solver(puzzle_id))

    def test_bare_m_unknown_coloring_and_composites_are_not_supported(self):
        for puzzle_id in (
            "[M]5x5-10-10000",
            "[M][@s]5x5-10-10000",
            "[@c][M]5x5-10-10000",
            "[M][@c][X]5x5-10-10000",
            "[M][X][@c]5x5-10-10000",
            "[D][M][@c]5x5-10-10000",
            "[B][M][@c]5x5-10-10000",
            "[T][M][@c]5x5-10-10000",
            "[M][@c]5x5-10-10000[D]",
        ):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertTrue(play_variant.is_weighted_variant(puzzle_id))
                self.assertFalse(play_variant.supports_weighted_solver(puzzle_id))

    def test_m_prime_is_excluded(self):
        for puzzle_id in ("[M']5x5-10-10000", "[M'][@c]5x5-10-10000", None):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertFalse(play_variant.is_weighted_variant(puzzle_id or ""))
                self.assertFalse(play_variant.supports_weighted_solver(puzzle_id))

    def test_pure_m_parses_multidigit_clues_after_legend(self):
        text = "id=[M][@c]3x2-2-10000\nsize=3x2\n?M?\n#_M\nlegend\nclue 0,0=10\nclue 1,0=11\nclue 2,0=12\n"
        self.assertEqual(play_variant.parse_view(text), (
            "[M][@c]3x2-2-10000", 3, 2,
            [["10", "11", "12"], ["#", "_", "M"]],
        ))

    def test_details_do_not_reveal_hidden_cells_or_replace_flags(self):
        text = "id=[M][@c]3x1-2-10000\nsize=3x1\nF#?\nlegend\nclue 0,0=10\nclue 1,0=11\nclue 2,0=12\n"
        self.assertEqual(play_variant.parse_view(text)[3], [["F", "#", "12"]])

    def test_unreadable_m_clues_and_invalid_details_stay_safe_placeholders(self):
        text = ("id=[M][@c]2x1-1-10000\nsize=2x1\nM?\nlegend\n"
                "clue 0,0=10 11\nclue 0,0=-1\nclue 2,0=10\nclue 0,2=11\n"
                "clue 1,0=" + chr(0xFF11) + chr(0xFF10) + "\n")
        self.assertEqual(play_variant.parse_view(text)[3], [["M", "?"]])

    def test_other_variants_keep_the_original_legend_stop(self):
        for puzzle_id in ("[B]2x1-1-10000", "[M]2x1-1-10000", "[D][M][@c]2x1-1-10000"):
            with self.subTest(puzzle_id=puzzle_id):
                text = f"id={puzzle_id}\nsize=2x1\nM?\nlegend\nclue 0,0=10\nclue 1,0=11\n"
                self.assertEqual(play_variant.parse_view(text)[3], [["M", "?"]])

    def play_with_mocks(self, puzzle_id, rules, board="##\n##", details=""):
        view = f"id={puzzle_id}\nsize=2x2\n{board}\nlegend #=unknown\n{details}"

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
                "m": stack.enter_context(mock.patch.object(play_variant.msolve, "solve", return_value=({(0, 1)}, {(1, 1)}))),
                "b": stack.enter_context(mock.patch.object(play_variant.bsolve, "solve", return_value=(set(), set()))),
                "d": stack.enter_context(mock.patch.object(play_variant.dsolve, "solve", return_value=(set(), set()))),
                "t": stack.enter_context(mock.patch.object(play_variant.tsolve, "solve", return_value=(set(), set()))),
                "fallback": stack.enter_context(mock.patch.object(play_variant, "deduce", return_value=(set(), set()))),
            }
            play_variant.play("test")
        return solvers, bridge_mock

    def test_actual_pure_m_dispatch_uses_default_checkerboard(self):
        for rules in ("[M]", ""):
            with self.subTest(rules=rules):
                solvers, bridge = self.play_with_mocks("[M][@c]2x2-2-10000", rules)
                solvers["m"].assert_called_once_with([["#", "#"], ["#", "#"]], 2, 2, 2)
                for name in ("b", "d", "t", "fallback"):
                    solvers[name].assert_not_called()
                self.assertIn(mock.call("flag 0 1"), bridge.call_args_list)
                self.assertIn(mock.call("click 1 1"), bridge.call_args_list)

    def test_actual_m_dispatch_receives_expanded_multidigit_clue(self):
        solvers, _ = self.play_with_mocks(
            "[M][@c]2x2-2-10000", "[M]", "?M\n##", "clue 0,0=12\n",
        )
        solvers["m"].assert_called_once_with([["12", "M"], ["#", "#"]], 2, 2, 2)

    def test_actual_unsupported_m_guard_precedes_other_solvers(self):
        for puzzle_id, rules in (
            ("[M]2x2-2-10000", "[M]"),
            ("[M][@s]2x2-2-10000", "[M]"),
            ("[T][M][@c]2x2-2-10000", "[T] 无三连"),
            ("[D][M][@c]2x2-2-10000", "[D]"),
            ("[B][M][@c]2x2-2-10000", "[B]"),
            ("[Q][M][@c]2x2-2-10000", "[Q] 2x2"),
            ("[M][X][@c]2x2-2-10000", ""),
            ("[M][@c]2x2-2-10000[D]", "[D]"),
        ):
            with self.subTest(puzzle_id=puzzle_id):
                solvers, bridge = self.play_with_mocks(puzzle_id, rules)
                for solver in solvers.values():
                    solver.assert_not_called()
                self.assertFalse(any(call.args[0].startswith(("flag ", "click ")) for call in bridge.call_args_list))

    def test_existing_b_and_d_guards_still_precede_t(self):
        for tag in ("B", "D"):
            with self.subTest(tag=tag):
                solvers, _ = self.play_with_mocks(f"[{tag}][T]2x2-2-10000", f"[{tag}] [T] 无三连")
                for solver in solvers.values():
                    solver.assert_not_called()

    def test_actual_m_prime_does_not_reach_weighted_solver(self):
        solvers, _ = self.play_with_mocks("[M'][@c]2x2-2-10000", "[M']")
        solvers["m"].assert_not_called()
        solvers["fallback"].assert_called_once()


if __name__ == "__main__":
    unittest.main()
