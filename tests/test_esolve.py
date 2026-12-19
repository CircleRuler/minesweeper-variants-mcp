"""Independent checks of the four-ray [E] cave clue encoding."""
import itertools
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import esolve


def reference_cave_number(x, y, mines, w, h):
    """Count the clue cell and safe cells along each ray until a mine/edge."""
    count = 1
    for dx, dy in ((-1, 0), (0, -1), (1, 0), (0, 1)):
        nx, ny = x, y
        while True:
            nx += dx
            ny += dy
            if not (0 <= nx < w and 0 <= ny < h) or (nx, ny) in mines:
                break
            count += 1
    return count


class CaveClueTests(unittest.TestCase):
    def test_sat_encoding_matches_independent_four_direction_reference(self):
        # Fix every non-clue cell in turn. This checks all four rays, including
        # their edge truncation, for every mine pattern with up to four mines.
        w = h = 3
        clue = (1, 1)
        other_cells = [(x, y) for y in range(h) for x in range(w)
                       if (x, y) != clue]
        for total in range(5):
            for display in range(1, 6):
                grid = [["#"] * w for _ in range(h)]
                grid[clue[1]][clue[0]] = str(display)
                sat, variables, _unknown = esolve._build_model(grid, w, h, total)
                for mine_cells in itertools.combinations(other_cells, total):
                    mines = set(mine_cells)
                    assumptions = [
                        ((variables[cell] << 1) if cell in mines else
                         ((variables[cell] << 1) | 1))
                        for cell in other_cells
                    ]
                    expected = reference_cave_number(*clue, mines, w, h) == display
                    self.assertIs(sat.solve(assumptions), expected,
                                  (total, display, mines))

    def test_corner_clue_stops_at_board_edges(self):
        # At the corner, only the right and down rays exist. A 3 means both
        # adjacent cells are safe; the total leaves the diagonal as the mine.
        grid = [["3", "#"], ["#", "#"]]
        mines, safes, status = esolve.solve_detailed(grid, 2, 2, 1, budget=2)
        self.assertEqual(mines, {(1, 1)})
        self.assertEqual(safes, {(1, 0), (0, 1)})
        self.assertEqual(status, "complete")

    def test_mine_interrupts_a_ray_and_cells_beyond_it_are_not_counted(self):
        # The clue sees x=1, then the mine at x=2 stops the ray; x=3 is safe.
        grid = [["2", "#", "#", "#"]]
        mines, safes = esolve.solve(grid, 4, 1, 1)
        self.assertEqual(mines, {(2, 0)})
        self.assertEqual(safes, {(1, 0), (3, 0)})

    def test_multidigit_clue_counts_all_safe_ray_cells(self):
        grid = [["#"] * 5 + ["12"] + ["#"] * 6]
        mines, safes, status = esolve.solve_detailed(grid, 12, 1, 0, budget=2)
        self.assertEqual(mines, set())
        self.assertEqual(safes, {(x, 0) for x in range(12) if x != 5})
        self.assertEqual(status, "complete")

    def test_flags_cut_the_ray_and_are_included_in_global_mine_total(self):
        grid = [["2", "#", "F", "#"]]
        mines, safes = esolve.solve(grid, 4, 1, 1)
        self.assertEqual(mines, set())
        self.assertEqual(safes, {(1, 0), (3, 0)})

    def test_empty_board_has_no_forced_cells_and_zero_clue_is_impossible(self):
        self.assertEqual(esolve.solve_detailed([["#", "#"], ["#", "#"]],
                                               2, 2, 1)[2], "no-forced")
        self.assertEqual(esolve.solve_detailed([["0", "#"]], 2, 1, 0),
                         (set(), set(), "inconsistent"))

    def test_timeout_returns_no_unsupported_actions(self):
        self.assertEqual(esolve.solve_detailed([["#", "#"]], 2, 1, 1, budget=0),
                         (set(), set(), "timeout"))


if __name__ == "__main__":
    unittest.main()
