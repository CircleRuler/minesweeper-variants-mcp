"""Small exact regressions for the standalone [D'], [E'] and [T'] models."""
import pathlib
import itertools
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
sys.path.insert(0, str(ROOT / "tests"))
import prime_solvers


def assumptions(variables, mines):
    return [
        (var << 1) if cell in mines else ((var << 1) | 1)
        for cell, var in variables.items()
    ]


class PrimeRuleEncodingTests(unittest.TestCase):
    @unittest.skipUnless(prime_solvers._z3 is not None, "optional Z3 backend")
    def test_cached_layouts_against_exhaustive_rectangular_boards(self):
        from run_prime_corpus import valid_dprime, valid_tprime, clue

        w, h = 4, 3
        cells = [(x, y) for y in range(h) for x in range(w)]
        for variant, total, valid in (("D'", 3, valid_dprime), ("E'", 2, lambda _: True),
                                      ("T'", 4, valid_tprime)):
            all_boards = [set(b) for b in itertools.combinations(cells, total) if valid(set(b))]
            # Use several independent reveals in the same process to detect
            # board-state leakage from geometry caching.
            for truth in all_boards[::max(1, len(all_boards)//5)]:
                flag = min(truth)
                shown = [c for c in cells if c not in truth][::3]
                numbers = {p: clue(variant, *p, truth, w, h) for p in shown}
                grid = [["#"]*w for _ in range(h)]
                grid[flag[1]][flag[0]] = "F"
                for (x, y), n in numbers.items():
                    grid[y][x] = str(n)
                unknown = set(cells) - {flag} - set(shown)
                models = [b for b in all_boards if flag in b and b.isdisjoint(shown) and
                          all(clue(variant, *p, b, w, h) == n for p, n in numbers.items())]
                expected = (unknown & set.intersection(*models), unknown - set.union(*models))
                with self.subTest(variant=variant, truth=truth):
                    self.assertEqual(prime_solvers.solve(grid, w, h, total, variant), expected)

    def assert_assignment(self, grid, w, h, total, variant, mines, expected):
        sat, variables, _ = prime_solvers._build_model(
            grid, w, h, total, variant
        )
        self.assertIs(sat.solve(assumptions(variables, mines)), expected)

    def test_dprime_straight_length_limit_and_no_bends(self):
        self.assert_assignment(
            [["#"] * 4], 4, 1, 4, "D'",
            {(0, 0), (1, 0), (2, 0), (3, 0)}, True,
        )
        self.assert_assignment(
            [["#"] * 5], 5, 1, 5, "D'",
            {(x, 0) for x in range(5)}, False,
        )
        self.assert_assignment(
            [["#", "#"], ["#", "#"]], 2, 2, 3, "D'",
            {(0, 0), (1, 0), (0, 1)}, False,
        )

    def test_tprime_requires_each_mine_to_have_a_three_line_witness(self):
        self.assert_assignment(
            [["#", "#", "#"]], 3, 1, 3, "T'",
            {(0, 0), (1, 0), (2, 0)}, True,
        )
        self.assert_assignment(
            [["#", "#"]], 2, 1, 1, "T'",
            {(0, 0)}, False,
        )

    def test_eprime_uses_signed_horizontal_minus_vertical_difference(self):
        # On a 1x3 board with the centre H clue, two visible safe cells are
        # vertical, hence the source rule reports 0 - 2 = -2.
        grid = [["#"], ["-2"], ["#"]]
        self.assert_assignment(grid, 1, 3, 0, "E'", set(), True)
        grid[1][0] = "2"
        self.assert_assignment(grid, 1, 3, 0, "E'", set(), False)

    def test_negative_model_deduction_does_not_treat_sat_minus_one_as_true(self):
        mines, safes = prime_solvers.solve(
            [["#"], ["-2"], ["#"]], 1, 3, 0, "E'", budget=2
        )
        self.assertEqual(mines, set())
        self.assertEqual(safes, {(0, 0), (0, 2)})


if __name__ == "__main__":
    unittest.main()
