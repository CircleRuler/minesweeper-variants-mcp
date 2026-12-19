"""Independent checks of the [X] cross-radius-two clue encoding."""
import itertools
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import xsolve
from sat import SAT


class CrossClueTests(unittest.TestCase):
    def test_balanced_global_totalizer_matches_all_small_assignments(self):
        for count in range(1, 7):
            for target in range(count + 1):
                sat = SAT()
                variables = [sat.new_var() for _ in range(count)]
                xsolve._totalizer_exactly(sat, [var << 1 for var in variables], target)
                for bits in range(1 << count):
                    assumptions = [((var << 1) if bits & (1 << index) else ((var << 1) | 1))
                                   for index, var in enumerate(variables)]
                    self.assertEqual(sat.solve(assumptions) is True,
                                     bits.bit_count() == target,
                                     (count, target, bits))

    def test_cross_region_is_center_and_orthogonal_rays_through_distance_two(self):
        self.assertEqual(set(xsolve.cross_cells(2, 2, 5, 5)), {
            (2, 2), (1, 2), (3, 2), (0, 2), (4, 2),
            (2, 1), (2, 3), (2, 0), (2, 4),
        })
        self.assertEqual(set(xsolve.cross_cells(0, 0, 2, 3)), {
            (0, 0), (1, 0), (0, 1), (0, 2),
        })

    def test_diagonal_cells_are_not_counted(self):
        grid = [["#", "#", "#"], ["#", "0", "#"], ["#", "#", "#"]]
        sat, variables, _unknown = xsolve._build_model(grid, 3, 3, 1)
        # A diagonal mine is consistent with the zero cross clue.
        self.assertIs(sat.solve([variables[(0, 0)] << 1]), True)
        # An orthogonal mine violates it.
        self.assertIs(sat.solve([variables[(1, 0)] << 1]), False)

    def test_exact_clue_and_global_total_force_cross_mines(self):
        grid = [["#", "#", "#", "4", "#", "#", "#"]]
        mines, safes, status = xsolve.solve_detailed(grid, 7, 1, 4, budget=2)
        self.assertEqual(mines, {(1, 0), (2, 0), (4, 0), (5, 0)})
        self.assertEqual(safes, {(0, 0), (6, 0)})
        self.assertEqual(status, "complete")

    def test_flags_reduce_cross_clue_and_global_total(self):
        grid = [["2", "F", "#", "#", "#"]]
        mines, safes = xsolve.solve(grid, 5, 1, 2)
        self.assertEqual(mines, {(2, 0)})
        self.assertEqual(safes, {(3, 0), (4, 0)})

    def test_cross_encoding_matches_all_four_mine_assignments(self):
        w = h = 3
        center = (1, 1)
        other_cells = [(x, y) for y in range(h) for x in range(w) if (x, y) != center]
        region = set(xsolve.cross_cells(*center, w, h))
        for display in range(5):
            grid = [["#"] * w for _ in range(h)]
            grid[1][1] = str(display)
            sat, variables, _unknown = xsolve._build_model(grid, w, h, 4)
            for mines in itertools.combinations(other_cells, 4):
                mine_set = set(mines)
                assumptions = [((var << 1) if cell in mine_set else ((var << 1) | 1))
                               for cell, var in variables.items() if cell != center]
                expected = len(region & mine_set) == display
                self.assertEqual(sat.solve(assumptions) is True, expected,
                                 (display, mine_set))

    def test_placeholders_are_known_safe_and_do_not_create_clues(self):
        for value in ("Q", "O", "Z", "?", "_"):
            self.assertEqual(xsolve.solve([[value, "#"]], 2, 1, 1),
                             ({(1, 0)}, set()))

    def test_inconsistent_clues_and_totals_return_no_actions(self):
        for grid, total in (([["3", "#"]], 1), ([ ["0", "F"] ], 1),
                            ([["#", "#"]], -1), ([["#", "#"]], 3),
                            ([["F", "F"]], 1)):
            with self.subTest(grid=grid, total=total):
                self.assertEqual(xsolve.solve_detailed(grid, len(grid[0]), len(grid), total),
                                 (set(), set(), "inconsistent"))

    def test_timeouts_and_unknown_limit_never_become_proofs(self):
        grid = [["#", "#"]]
        self.assertEqual(xsolve.solve_detailed(grid, 2, 1, 1, budget=0),
                         (set(), set(), "timeout"))
        self.assertEqual(xsolve.solve_detailed(grid, 2, 1, 1, assume_cap=1),
                         (set(), set(), "too-many-unknown"))
        sat, variables, unknown = xsolve._build_model(grid, 2, 1, 1)
        self.assertIs(sat.solve(), True)
        with mock.patch.object(xsolve, "_build_model", return_value=(sat, variables, unknown)):
            with mock.patch.object(sat, "solve", side_effect=[True, None]):
                self.assertEqual(xsolve.solve_detailed(grid, 2, 1, 1),
                                 (set(), set(), "timeout"))

    def test_invalid_dimensions_are_rejected(self):
        with self.assertRaises(ValueError):
            xsolve.solve([], 0, 0, 0)
        with self.assertRaises(ValueError):
            xsolve.solve([["#"]], 2, 1, 0)


if __name__ == "__main__":
    unittest.main()
