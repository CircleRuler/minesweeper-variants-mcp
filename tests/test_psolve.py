"""Checks for exact [P] circular mine-group constraints."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import psolve


def reference_group_count(bits):
    if all(bits):
        return 1
    return sum(bits[i] and not bits[(i - 1) % 8] for i in range(8))


class PsolverTests(unittest.TestCase):
    def test_group_count_handles_empty_wraparound_and_full_ring(self):
        self.assertEqual(psolve.group_count([False] * 8), 0)
        self.assertEqual(psolve.group_count([True] * 8), 1)
        self.assertEqual(psolve.group_count([True, False, False, False, False, False, False, True]), 1)
        self.assertEqual(psolve.group_count([True, False, True, False, False, False, False, False]), 2)

    def test_group_count_matches_all_256_circular_masks(self):
        for mask in range(1 << 8):
            bits = [bool(mask & (1 << i)) for i in range(8)]
            with self.subTest(mask=mask):
                self.assertEqual(psolve.group_count(bits), reference_group_count(bits))

    def test_sat_accepts_and_rejects_every_fixed_ring_pattern(self):
        for mask in range(1 << 8):
            bits = [bool(mask & (1 << i)) for i in range(8)]
            display = psolve.group_count(bits)
            total = mask.bit_count()
            assumptions = []
            for bit, (dx, dy) in enumerate(psolve.RING):
                var = (1 + dx, 1 + dy)
                assumptions.append((var, bits[bit]))
            for clue, expected in ((display, True), ((display + 1) % 5, False)):
                grid = [["#"] * 3 for _ in range(3)]
                grid[1][1] = str(clue)
                sat, variables, _unknown = psolve._build_model(grid, 3, 3, total)
                fixed = [((variables[cell] << 1) if is_mine else
                          ((variables[cell] << 1) | 1)) for cell, is_mine in assumptions]
                self.assertIs(sat.solve(fixed), expected, f"mask={mask} clue={clue}")

    def test_corner_missing_cells_break_ring_groups_and_flags_count_globally(self):
        # At the top-left, only ring positions 3, 4 and 5 exist. Two separated
        # mines there form two groups because off-board positions are safe.
        grid = [["2", "#"], ["#", "#"]]
        mines, safes = psolve.solve(grid, 2, 2, 2)
        self.assertEqual(mines, {(1, 0), (0, 1)})
        self.assertEqual(safes, {(1, 1)})

        # A known flag is included in the board total and clue groups.
        grid = [["1", "F"], ["#", "#"]]
        mines, safes = psolve.solve(grid, 2, 2, 1)
        self.assertEqual(mines, set())
        self.assertEqual(safes, {(1, 1), (0, 1)})

    def test_zero_clue_forces_ring_safe_and_global_total_can_force_mines(self):
        grid = [["#"] * 3 for _ in range(3)]
        grid[1][1] = "0"
        mines, safes = psolve.solve(grid, 3, 3, 0)
        self.assertEqual(mines, set())
        self.assertEqual(safes, {(x, y) for y in range(3) for x in range(3)
                                 if (x, y) != (1, 1)})

        grid[1][1] = "1"
        mines, safes = psolve.solve(grid, 3, 3, 8)
        self.assertEqual(mines, {(x, y) for y in range(3) for x in range(3)
                                 if (x, y) != (1, 1)})
        self.assertEqual(safes, set())

    def test_no_forced_and_timeout_statuses_are_safe(self):
        grid = [["#", "#"], ["#", "#"]]
        self.assertEqual(psolve.solve_detailed(grid, 2, 2, 1)[:2], (set(), set()))
        self.assertEqual(psolve.solve_detailed(grid, 2, 2, 1)[2], "no-forced")
        self.assertEqual(psolve.solve_detailed(grid, 2, 2, 1, budget=0)[2], "timeout")


if __name__ == "__main__":
    unittest.main()
