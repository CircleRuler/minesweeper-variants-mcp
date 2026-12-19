from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import rainbowsolve


class RainbowTests(unittest.TestCase):
    def test_rule_maps_match_game_tags(self):
        self.assertEqual(rainbowsolve.CLUE_TAGS["O"], "[V]")
        self.assertEqual(rainbowsolve.CLUE_TAGS_EXTRA["Y"], "[X']")
        self.assertEqual(rainbowsolve.CLUE_TAGS_EXTRA["R"], "[W']")

    def test_numeric_standard_and_mini_cross(self):
        grid = [["#", "#", "#"], ["#", "1", "#"], ["#", "#", "#"]]
        rules = {(1, 1): "[V]"}
        mines, safes = rainbowsolve.solve(grid, 3, 3, 1, rules)
        self.assertTrue(safes <= {(x, y) for y in range(3) for x in range(3) if grid[y][x] == "#"})
        grid[1][1] = "1"
        rules = {(1, 1): "[X']"}
        mines, safes = rainbowsolve.solve(grid, 3, 3, 1, rules)
        self.assertTrue(mines <= {(x, y) for y in range(3) for x in range(3) if grid[y][x] == "#"})

    def test_clue_values_can_be_supplied_separately(self):
        grid = [["#", "#"], ["#", "?"]]
        rules = {"1,1": "[W']"}
        with self.assertRaises(ValueError):
            rainbowsolve.solve(grid, 2, 2, 1, rules)
        mines, safes = rainbowsolve.solve(grid, 2, 2, 1, rules, {"1,1": 1})
        self.assertTrue(mines <= {(0, 0), (1, 0), (0, 1)})
        self.assertTrue(safes <= {(0, 0), (1, 0), (0, 1)})

    def test_timeout_is_safe(self):
        grid = [["#", "#"], ["#", "1"]]
        result = rainbowsolve.solve_detailed(grid, 2, 2, 1, {(1, 1): "[V]"}, budget=0)
        self.assertEqual(result[2], "timeout")


if __name__ == "__main__":
    unittest.main()
