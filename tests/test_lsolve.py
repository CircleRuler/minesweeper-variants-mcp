"""Independent exhaustive checks for the visible L off-by-one clue rule."""
import itertools
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'solvers'))
import lsolve
from sat import SAT


def nearby(x, y, w, h):
    return {(a, b) for b in range(max(0, y - 1), min(h, y + 2))
            for a in range(max(0, x - 1), min(w, x + 2)) if (a, b) != (x, y)}


class LRuleTests(unittest.TestCase):
    def test_local_encoding_matches_every_count_and_assignment(self):
        for n in range(9):
            for display in range(10):
                for flags in range(9 - n):
                    sat = SAT()
                    literals = [sat.new_var() << 1 for _ in range(n)]
                    lsolve._count_in(sat, literals, (display - flags - 1, display - flags + 1))
                    for bits in range(1 << n):
                        assumptions = [lit if bits & (1 << i) else lit ^ 1 for i, lit in enumerate(literals)]
                        self.assertEqual(sat.solve(assumptions) is True,
                                         abs(bits.bit_count() + flags - display) == 1,
                                         (n, display, flags, bits))

    def test_global_totalizer_matches_all_small_assignments(self):
        for n in range(9):
            for target in range(-1, n + 2):
                sat = SAT()
                literals = [sat.new_var() << 1 for _ in range(n)]
                lsolve._totalizer_exactly(sat, literals, target)
                for bits in range(1 << n):
                    assumptions = [lit if bits & (1 << i) else lit ^ 1 for i, lit in enumerate(literals)]
                    self.assertEqual(sat.solve(assumptions) is True, bits.bit_count() == target)

    def test_zero_clue_requires_one_mine(self):
        self.assertEqual(lsolve.solve([['0', '#']], 2, 1, 1), ({(1, 0)}, set()))
        self.assertEqual(lsolve.solve_detailed([['0', '#']], 2, 1, 0), (set(), set(), 'inconsistent'))

    def test_one_clue_accepts_zero_or_two_mines(self):
        for total in (0, 2):
            sat, variables, _ = lsolve._build_model([['1', '#', 'Q'], ['#', 'Q', 'Q']], 3, 2, total)
            self.assertIs(sat.solve(), True)
        self.assertEqual(lsolve.solve_detailed([['1', '#', 'Q'], ['#', 'Q', 'Q']], 3, 2, 1)[2], 'inconsistent')

    def test_hidden_direction_is_not_inferred_from_a_displayed_one(self):
        grid = [['1', '#', '#'], ['#', '#', '#']]
        # The single total mine can lie outside this clue's neighbourhood.
        self.assertEqual(lsolve.solve(grid, 3, 2, 1), (set(), {(1, 0), (0, 1), (1, 1)}))

    def test_clues_count_diagonal_mines_and_flags_count_exactly(self):
        self.assertEqual(lsolve.solve([['0', 'Q'], ['Q', '#']], 2, 2, 1), ({(1, 1)}, set()))
        self.assertEqual(lsolve.solve([['0', 'F'], ['#', '#']], 2, 2, 1), (set(), {(0, 1), (1, 1)}))

    def test_partial_boards_match_independent_enumeration(self):
        w, h = 3, 2
        cells = {(x, y) for y in range(h) for x in range(w)}
        truths = [set(t) for t in itertools.combinations(sorted(cells), 2)]
        for truth in truths:
            safe = sorted(cells - truth)
            for mask in range(1 << len(safe)):
                visible = {cell for i, cell in enumerate(safe) if mask & (1 << i)}
                for direction in (-1, 1):
                    for flags in (set(), {min(truth)}):
                        grid = [['#'] * w for _ in range(h)]
                        for x, y in visible:
                            actual = len(nearby(x, y, w, h) & truth)
                            # Exercise both raw L and G rendering directions.
                            grid[y][x] = str(abs(actual - 1) if direction == -1 else actual + 1)
                        for x, y in flags:
                            grid[y][x] = 'F'
                        candidates = [t for t in truths if not t & visible and flags <= t and
                                      all(abs(len(nearby(x, y, w, h) & t) - int(grid[y][x])) == 1 for x, y in visible)]
                        expected = (set.intersection(*candidates) - visible - flags,
                                    cells - set.union(*candidates) - visible)
                        mines, safes, status = lsolve.solve_detailed(grid, w, h, 2, budget=2)
                        self.assertEqual((mines, safes), expected, (grid, status))

    def test_q_and_unreadable_clue_placeholders_are_safe(self):
        for value in ('Q', '?', 'L', 'G', '_'):
            self.assertEqual(lsolve.solve([[value, '#']], 2, 1, 1), ({(1, 0)}, set()))

    def test_impossible_clues_flags_and_totals_return_no_actions(self):
        for grid, total in (([['9', '#']], 1), ([['0', 'Q']], 0),
                            ([['#', '#']], -1), ([['#', '#']], 3), ([['F', 'F']], 1)):
            self.assertEqual(lsolve.solve_detailed(grid, 2, 1, total), (set(), set(), 'inconsistent'))

    def test_timeout_and_unknown_limit_are_inconclusive(self):
        grid = [['#', '#']]
        self.assertEqual(lsolve.solve_detailed(grid, 2, 1, 1, budget=0), (set(), set(), 'timeout'))
        self.assertEqual(lsolve.solve_detailed(grid, 2, 1, 1, assume_cap=1), (set(), set(), 'too-many-unknown'))
        sat, variables, unknown = lsolve._build_model(grid, 2, 1, 1)
        self.assertIs(sat.solve(), True)
        with mock.patch.object(lsolve, '_build_model', return_value=(sat, variables, unknown)):
            with mock.patch.object(sat, 'solve', side_effect=[True, None]):
                self.assertEqual(lsolve.solve_detailed(grid, 2, 1, 1), (set(), set(), 'timeout'))

    def test_invalid_dimensions_are_rejected(self):
        for grid, w, h in (([], 0, 0), ([['#']], 2, 1)):
            with self.assertRaises(ValueError):
                lsolve.solve(grid, w, h, 0)


if __name__ == '__main__':
    unittest.main()
