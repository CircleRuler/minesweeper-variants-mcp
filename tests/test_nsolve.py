"""Independent checks of the signed checkerboard [N] clue encoding."""
import itertools
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import nsolve
from sat import SAT


class NegativeClueTests(unittest.TestCase):
    def test_signed_absolute_encoding_matches_every_small_assignment(self):
        for signs in ((1,), (-1,), (1, -1), (-1, 1, -1), (1, 1, -1, -1)):
            for fixed_sum in (-2, -1, 0, 1, 2):
                for display in range(5):
                    sat = SAT()
                    literals = [sat.new_var() << 1 for _ in signs]
                    nsolve._signed_absolute(sat, literals, signs, fixed_sum, display)
                    for bits in range(1 << len(signs)):
                        assumptions = [lit if bits & (1 << i) else lit ^ 1
                                       for i, lit in enumerate(literals)]
                        actual = fixed_sum + sum(sign for i, sign in enumerate(signs)
                                                 if bits & (1 << i))
                        self.assertEqual(sat.solve(assumptions) is True,
                                         abs(actual) == display,
                                         (signs, fixed_sum, display, bits))

    def test_checkerboard_signs_match_xy_parity(self):
        self.assertEqual([[nsolve.mine_sign(x, y) for x in range(4)] for y in range(2)],
                         [[1, -1, 1, -1], [-1, 1, -1, 1]])

    def test_global_total_is_unweighted_and_flags_count_once(self):
        grid = [["1", "F"], ["#", "#"]]
        self.assertEqual(nsolve.solve(grid, 2, 2, 1), (set(), {(0, 1), (1, 1)}))
        self.assertEqual(nsolve.solve_detailed(grid, 2, 2, 2)[2], "inconsistent")

    def test_absolute_clue_allows_both_signed_directions(self):
        grid = [["1", "#"], ["#", "#"]]
        sat, variables, _unknown = nsolve._build_model(grid, 2, 2, 1)
        self.assertIs(sat.solve([variables[(1, 1)] << 1]), True)
        self.assertIs(sat.solve([(variables[(1, 0)] << 1) | 1]), True)
        # The flag contributes -1 and an unknown white-square mine contributes
        # +1, so their signed sum is zero.
        grid = [["0", "F"], ["Q", "#"]]
        self.assertIs(nsolve._build_model(grid, 2, 2, 2)[0].solve(), True)

    def test_partial_boards_match_independent_enumeration(self):
        w, h, total = 3, 2, 2
        cells = {(x, y) for y in range(h) for x in range(w)}
        truths = [set(t) for t in itertools.combinations(sorted(cells), total)]
        for truth in truths:
            for clue in sorted(cells - truth):
                actual = abs(sum(nsolve.mine_sign(nx, ny)
                                 for nx, ny in nsolve.neighbors8(*clue, w, h)
                                 if (nx, ny) in truth))
                grid = [["#"] * w for _ in range(h)]
                grid[clue[1]][clue[0]] = str(actual)
                candidates = [candidate for candidate in truths
                              if clue not in candidate and
                              abs(sum(nsolve.mine_sign(nx, ny)
                                      for nx, ny in nsolve.neighbors8(*clue, w, h)
                                      if (nx, ny) in candidate)) == actual]
                expected_mines = set.intersection(*candidates)
                unknown = cells - {clue}
                expected_safes = unknown - set.union(*candidates)
                mines, safes, status = nsolve.solve_detailed(grid, w, h, total, budget=2)
                self.assertEqual((mines, safes), (expected_mines, expected_safes),
                                 (grid, status, truth))

    def test_safe_placeholders_do_not_add_clues_or_mines(self):
        for value in ("Q", "N", "?", "_"):
            self.assertEqual(nsolve.solve([[value, "#"]], 2, 1, 1), ({(1, 0)}, set()))

    def test_inconsistent_inputs_and_timeouts_return_no_unsupported_actions(self):
        self.assertEqual(nsolve.solve_detailed([["0", "Q"]], 2, 1, 1)[2], "inconsistent")
        self.assertEqual(nsolve.solve_detailed([["#", "#"]], 2, 1, 1, budget=0),
                         (set(), set(), "timeout"))
        self.assertEqual(nsolve.solve_detailed([["#", "#"]], 2, 1, 1, assume_cap=1),
                         (set(), set(), "too-many-unknown"))

    def test_invalid_dimensions_are_rejected(self):
        with self.assertRaises(ValueError):
            nsolve.solve([], 0, 0, 0)
        with self.assertRaises(ValueError):
            nsolve.solve([["#"]], 2, 1, 0)


if __name__ == "__main__":
    unittest.main()
