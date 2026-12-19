"""The current domino solver accepts only the standalone [D] clue model."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import play_variant


class DominoDispatchTests(unittest.TestCase):
    def test_standalone_d_is_supported(self):
        self.assertTrue(play_variant.supports_domino_solver("[D]5x5-8-11431"))

    def test_composite_rule_sets_are_not_sent_to_plain_d_solver(self):
        for puzzle_id in (
            "[D][#][@c]7x7-14-10047",
            "[D][X]5x5-8-8387",
            "[C][D]5x5-8-10001",
        ):
            with self.subTest(puzzle_id=puzzle_id):
                self.assertFalse(play_variant.supports_domino_solver(puzzle_id))


if __name__ == "__main__":
    unittest.main()
