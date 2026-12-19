"""Model checks for the standalone [S] snake path constraints."""
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import ssolve


class SnakeModelTests(unittest.TestCase):
    def _fixed_grid(self, w, h, mines):
        return [["F" if (x, y) in mines else "_" for x in range(w)]
                for y in range(h)]

    def _is_sat(self, grid, w, h, total):
        sat, _variables, _unknown = ssolve._build_model(grid, w, h, total)
        return sat.solve(deadline=time.time() + 2.0)

    def test_accepts_a_single_four_connected_path(self):
        mines = {(0, 0), (1, 0), (2, 0), (3, 0)}
        self.assertIs(self._is_sat(self._fixed_grid(4, 1, mines), 4, 1, 4), True)

    def test_rejects_disconnected_cycle_and_path(self):
        # A four-cell cycle plus a separate two-cell path has exactly two
        # degree-one cells, so the connectivity constraint must reject it.
        mines = {(0, 0), (1, 0), (0, 1), (1, 1), (3, 2), (3, 3)}
        grid = self._fixed_grid(4, 4, mines)
        self.assertIs(self._is_sat(grid, 4, 4, len(mines)), False)

    def test_rejects_branching_mine_shape(self):
        mines = {(1, 0), (0, 1), (1, 1), (2, 1)}
        grid = self._fixed_grid(3, 2, mines)
        self.assertIs(self._is_sat(grid, 3, 2, len(mines)), False)


    @unittest.skipUnless(ssolve._load_z3(), "optional Z3 backend")
    def test_batched_backbone_matches_independent_path_enumerator(self):
        from itertools import combinations
        from collections import Counter
        w, h = 3, 3
        cells = {(x,y) for y in range(h) for x in range(w)}
        for total in (2, 3, 4, 5):
            layouts = []
            for seq in combinations(cells, total):
                layout = set(seq)
                degree = Counter(sum(abs(x-a)+abs(y-b) == 1 for a,b in layout) for x,y in layout)
                # At <=5 cells a separate cycle plus path cannot fit.
                if degree == Counter({1:2, 2:total-2}):
                    layouts.append(layout)
            for clue in (0, 1, 2, 3):
                grid = [["#"]*w for _ in range(h)]
                grid[0][0] = str(clue)
                models = [m for m in layouts if (0,0) not in m and
                          len(m & {(0,1),(1,0),(1,1)}) == clue]
                with self.subTest(total=total, clue=clue):
                    mines, safes, status = ssolve.solve_detailed(grid,w,h,total)
                    if not models:
                        self.assertEqual(status, "inconsistent")
                    else:
                        self.assertEqual(mines, set.intersection(*models))
                        self.assertEqual(safes, cells - {(0,0)} - set.union(*models))

    @unittest.skipUnless(ssolve._load_z3(), "optional Z3 backend")
    def test_lazy_cut_rejects_long_cycle_plus_separate_pair(self):
        cycle = {(x,y) for x in range(3) for y in range(3)} - {(1,1)}
        mines = cycle | {(4,0), (4,1)}
        grid = self._fixed_grid(5,3,mines)
        grid[1][1] = "#"
        self.assertEqual(ssolve.solve_detailed(grid,5,3,len(mines))[2], "inconsistent")

if __name__ == "__main__":
    unittest.main()
