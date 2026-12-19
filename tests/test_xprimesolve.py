from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import xprimesolve


class XPrimeTests(unittest.TestCase):
    def test_cross_cells_are_center_and_four_cardinal_neighbors(self):
        self.assertEqual(set(xprimesolve.cross_cells(1, 1, 3, 3)),
                         {(1, 1), (0, 1), (2, 1), (1, 0), (1, 2)})
        self.assertEqual(set(xprimesolve.cross_cells(0, 0, 2, 2)),
                         {(0, 0), (1, 0), (0, 1)})

    def test_corner_uses_only_in_board_cross_cells(self):
        grid = [["1", "F"], ["#", "#"]]
        mines, safes = xprimesolve.solve(grid, 2, 2, 1)
        self.assertEqual(mines, set())
        self.assertEqual(safes, {(0, 1), (1, 1)})

    def test_center_and_global_total_constraints(self):
        grid = [["#"] * 3 for _ in range(3)]
        grid[1][1] = "0"
        mines, safes = xprimesolve.solve(grid, 3, 3, 0)
        self.assertFalse(mines)
        self.assertEqual(safes, {(x, y) for y in range(3) for x in range(3) if (x, y) != (1, 1)})

    def test_mixed_clue_constraints_do_not_flag_known_safe_cells(self):
        grid = [["0", "#", "#"], ["#", "F", "#"], ["#", "#", "#"]]
        mines, safes = xprimesolve.solve(grid, 3, 3, 1)
        self.assertFalse(mines)
        self.assertTrue(safes <= {(x, y) for y in range(3) for x in range(3) if grid[y][x] == "#"})

    def test_no_forced_and_timeout_are_safe(self):
        grid = [["#", "#"], ["#", "#"]]
        self.assertEqual(xprimesolve.solve_detailed(grid, 2, 2, 1)[0:2], (set(), set()))
        self.assertEqual(xprimesolve.solve_detailed(grid, 2, 2, 1, budget=0)[2], "timeout")


if __name__ == "__main__":
    unittest.main()
