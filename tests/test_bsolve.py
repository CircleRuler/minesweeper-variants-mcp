"""Independent soundness checks for the balanced-row/column [B] solver."""
import itertools
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import bsolve


def balanced(mines, w, h, total):
    return (len(mines) == total and
            all(sum((x, y) in mines for x in range(w)) * h == total for y in range(h)) and
            all(sum((x, y) in mines for y in range(h)) * w == total for x in range(w)))


def nearby(x, y, w, h):
    return {(a, b) for a in range(max(0, x - 1), min(w, x + 2))
            for b in range(max(0, y - 1), min(h, y + 2)) if (a, b) != (x, y)}


class BRuleTests(unittest.TestCase):
    def test_model_matches_independent_rule_for_every_small_assignment(self):
        for w, h in ((1, 1), (2, 2), (4, 2), (3, 3)):
            cells = [(x, y) for y in range(h) for x in range(w)]
            for total in range(w * h + 1):
                sat, variables, _ = bsolve._build_model([["#"] * w for _ in range(h)], w, h, total)
                for subset in itertools.combinations(cells, total):
                    mines = set(subset)
                    assumptions = [(v << 1) if cell in mines else ((v << 1) | 1)
                                   for cell, v in variables.items()]
                    self.assertEqual(sat.solve(assumptions) is True,
                                     balanced(mines, w, h, total),
                                     (w, h, total, mines))

    def test_rows_and_columns_each_force_deductions(self):
        grid = [["F", "#", "#"], ["#", "#", "#"], ["#", "#", "#"]]
        mines, safes = bsolve.solve(grid, 3, 3, 3)
        self.assertEqual(mines, set())
        self.assertEqual(safes, {(1, 0), (2, 0), (0, 1), (0, 2)})

    def test_rectangular_board_uses_correct_row_and_column_quotas(self):
        grid = [["F", "F", "#", "#"], ["#", "#", "#", "#"]]
        mines, safes = bsolve.solve(grid, 4, 2, 4)
        self.assertEqual(mines, {(2, 1), (3, 1)})
        self.assertEqual(safes, {(2, 0), (3, 0), (0, 1), (1, 1)})

    def test_all_three_by_three_clue_subsets_match_brute_force(self):
        cells = {(x, y) for y in range(3) for x in range(3)}
        solutions = [{(x, y) for y, x in enumerate(p)} for p in itertools.permutations(range(3))]
        for truth in solutions:
            safe = sorted(cells - truth)
            for mask in range(1 << len(safe)):
                visible = {cell for i, cell in enumerate(safe) if mask & (1 << i)}
                grid = [["#"] * 3 for _ in range(3)]
                for x, y in visible:
                    grid[y][x] = str(len(nearby(x, y, 3, 3) & truth))
                for flagged in (set(), {min(truth)}):
                    for x, y in flagged:
                        grid[y][x] = "F"
                    candidates = [s for s in solutions if not s & visible and flagged <= s and
                                  all(len(nearby(x, y, 3, 3) & s) == int(grid[y][x]) for x, y in visible)]
                    expected_mines = set.intersection(*candidates) - visible - flagged
                    expected_safes = cells - set.union(*candidates) - visible
                    mines, safes, status = bsolve.solve_detailed(grid, 3, 3, 3, budget=2)
                    self.assertEqual((mines, safes), (expected_mines, expected_safes), (grid, status))

    def test_question_mark_is_safe_without_a_numeric_constraint(self):
        self.assertEqual(bsolve.solve([["Q", "#"], ["#", "#"]], 2, 2, 2),
                         ({(1, 0), (0, 1)}, {(1, 1)}))

    def test_impossible_totals_and_conflicting_flags_are_inconsistent(self):
        for grid, w, h, total in (([["#"] * 3 for _ in range(2)], 3, 2, 2),
                                   ([["#", "#"], ["#", "#"]], 2, 2, -2),
                                   ([["F", "F"], ["#", "#"]], 2, 2, 2),
                                   ([["3", "#"], ["#", "#"]], 2, 2, 2),
                                   ([["F", "F"], ["F", "Q"]], 2, 2, 4)):
            self.assertEqual(bsolve.solve_detailed(grid, w, h, total)[2], "inconsistent")

    def test_time_and_size_limits_make_no_claims(self):
        grid = [["#", "#"], ["#", "#"]]
        self.assertEqual(bsolve.solve_detailed(grid, 2, 2, 2, budget=0),
                         (set(), set(), "timeout"))
        self.assertEqual(bsolve.solve_detailed(grid, 2, 2, 2, assume_cap=3),
                         (set(), set(), "too-many-unknown"))

    def test_invalid_dimensions_are_rejected(self):
        for grid, w, h in (([], 0, 0), ([["#"]], 2, 1)):
            with self.assertRaises(ValueError):
                bsolve.solve(grid, w, h, 0)


if __name__ == "__main__":
    unittest.main()
