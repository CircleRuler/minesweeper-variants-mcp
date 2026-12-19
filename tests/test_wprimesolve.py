from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import wprimesolve


class WPrimeTests(unittest.TestCase):
    def test_circular_longest_run(self):
        self.assertEqual(wprimesolve.longest([False] * 8), 0)
        self.assertEqual(wprimesolve.longest([True] * 8), 8)
        self.assertEqual(wprimesolve.longest([True, False, False, False, False, False, False, True]), 2)
        self.assertEqual(wprimesolve.longest([True, False, True, False, False, False, False, False]), 1)

    def test_all_256_ring_masks_agree_with_independent_definition(self):
        for mask in range(1 << 8):
            bits = [bool(mask & (1 << i)) for i in range(8)]
            expected = 0
            for start in range(8):
                if bits[start] and (all(bits) or not bits[(start - 1) % 8]):
                    length = 0
                    while length < 8 and bits[(start + length) % 8]:
                        length += 1
                    expected = max(expected, length)
            self.assertEqual(wprimesolve.longest(bits), expected, mask)

    def test_corner_respects_off_board_as_safe(self):
        # Three in-board ring cells, with two adjacent mines.
        grid = [["2", "Q"], ["#", "#"]]
        mines, safes = wprimesolve.solve(grid, 2, 2, 2)
        self.assertEqual(mines, {(0, 1), (1, 1)})
        self.assertEqual(safes, set())

    def test_global_total_and_zero_clue(self):
        grid = [["#"] * 3 for _ in range(3)]
        grid[1][1] = "0"
        mines, safes = wprimesolve.solve(grid, 3, 3, 0)
        self.assertFalse(mines)
        self.assertEqual(safes, {(x, y) for y in range(3) for x in range(3) if (x, y) != (1, 1)})

    def test_no_forced_and_timeout_are_safe(self):
        grid = [["#", "#"], ["#", "#"]]
        self.assertEqual(wprimesolve.solve_detailed(grid, 2, 2, 1)[0:2], (set(), set()))
        self.assertEqual(wprimesolve.solve_detailed(grid, 2, 2, 1, budget=0)[2], "timeout")


if __name__ == "__main__":
    unittest.main()
