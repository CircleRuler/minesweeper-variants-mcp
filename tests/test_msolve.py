"""Independent exhaustive checks for weighted checkerboard M clues."""
import itertools
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'solvers'))
import msolve


def adjacent(x, y, w, h):
    return {(a, b) for b in range(max(0, y - 1), min(h, y + 2))
            for a in range(max(0, x - 1), min(w, x + 2)) if (a, b) != (x, y)}


def clue_at(mines, x, y, w, h):
    # Independent arithmetic, without the encoder's repeated literal trick.
    nearby = adjacent(x, y, w, h) & mines
    return len(nearby) + sum((a + b) % 2 for a, b in nearby)


class MRuleTests(unittest.TestCase):
    def test_weight_belongs_to_the_mine_and_global_count_is_unweighted(self):
        mines, safes = msolve.solve([['1', '#'], ['#', '#']], 2, 2, 1)
        self.assertEqual(mines, {(1, 1)})
        self.assertEqual(safes, {(1, 0), (0, 1)})
        self.assertEqual(msolve.solve([['2', '#'], ['#', '#']], 2, 2, 1),
                         (set(), {(1, 1)}))

    def test_all_small_assignments_match_weighted_clues_exhaustively(self):
        for w, h in ((2, 2), (3, 2)):
            cells = [(x, y) for y in range(h) for x in range(w)]
            for clue in cells:
                cx, cy = clue
                rest = [c for c in cells if c != clue]
                maximum = sum(1 + (x + y) % 2 for x, y in adjacent(cx, cy, w, h))
                for target in range(maximum + 2):
                    for total in range(len(rest) + 1):
                        grid = [['#'] * w for _ in range(h)]
                        grid[cy][cx] = str(target)
                        sat, variables, _ = msolve._build_model(grid, w, h, total)
                        for subset in itertools.combinations(rest, total):
                            mines = set(subset)
                            assumptions = [(var << 1) if cell in mines else ((var << 1) | 1)
                                           for cell, var in variables.items()]
                            self.assertEqual(sat.solve(assumptions) is True,
                                             clue_at(mines, cx, cy, w, h) == target,
                                             (w, h, clue, target, mines))

    def test_partial_boards_and_flags_match_independent_enumeration(self):
        w, h = 3, 2
        cells = {(x, y) for y in range(h) for x in range(w)}
        all_truths = [set(s) for s in itertools.combinations(sorted(cells), 2)]
        for truth in all_truths:
            safe = sorted(cells - truth)
            for mask in range(1 << len(safe)):
                visible = {cell for i, cell in enumerate(safe) if mask & (1 << i)}
                for flagged in (set(), {min(truth)}):
                    grid = [['#'] * w for _ in range(h)]
                    for x, y in visible:
                        grid[y][x] = str(clue_at(truth, x, y, w, h))
                    for x, y in flagged:
                        grid[y][x] = 'F'
                    candidates = [s for s in all_truths if not s & visible and flagged <= s and
                                  all(clue_at(s, x, y, w, h) == int(grid[y][x]) for x, y in visible)]
                    expected = (set.intersection(*candidates) - visible - flagged,
                                cells - set.union(*candidates) - visible)
                    mines, safes, status = msolve.solve_detailed(grid, w, h, 2, budget=2)
                    self.assertEqual((mines, safes), expected, (grid, status))

    def test_multidigit_clues_ten_and_twelve_are_constraints(self):
        for target, total in (('10', 6), ('12', 8)):
            grid = [['#'] * 3 for _ in range(3)]
            grid[1][1] = target
            mines, safes = msolve.solve(grid, 3, 3, total)
            heavy = {(1, 0), (0, 1), (2, 1), (1, 2)}
            if target == '10':
                self.assertEqual((mines, safes), (heavy, set()))
            else:
                self.assertEqual((mines, safes), ({(x, y) for y in range(3) for x in range(3)} - {(1, 1)}, set()))

    def test_flags_reduce_the_weighted_clue_by_their_own_weights(self):
        self.assertEqual(msolve.solve([['3', 'F'], ['#', '#']], 2, 2, 2),
                         ({(1, 1)}, {(0, 1)}))

    def test_q_and_unreadable_clues_are_safe_without_numeric_constraints(self):
        for value in ('Q', '?', 'M', '_'):
            self.assertEqual(msolve.solve([[value, '#']], 2, 1, 1), ({(1, 0)}, set()))

    def test_impossible_clues_and_totals_produce_no_actions(self):
        for grid, total in (([['3', '#']], 1), ([['0', 'F']], 1),
                            ([['#', '#']], -1), ([['#', '#']], 3)):
            self.assertEqual(msolve.solve_detailed(grid, 2, 1, total), (set(), set(), 'inconsistent'))

    def test_timeouts_never_become_proofs(self):
        grid = [['#', '#']]
        self.assertEqual(msolve.solve_detailed(grid, 2, 1, 1, budget=0), (set(), set(), 'timeout'))
        sat, variables, unknown = msolve._build_model(grid, 2, 1, 1)
        self.assertIs(sat.solve(), True)
        with mock.patch.object(msolve, '_build_model', return_value=(sat, variables, unknown)):
            with mock.patch.object(sat, 'solve', side_effect=[True, None]):
                self.assertEqual(msolve.solve_detailed(grid, 2, 1, 1), (set(), set(), 'timeout'))

    def test_invalid_dimensions_and_unknown_limit(self):
        with self.assertRaises(ValueError):
            msolve.solve([['#']], 2, 1, 0)
        self.assertEqual(msolve.solve_detailed([['#', '#']], 2, 1, 1, assume_cap=1),
                         (set(), set(), 'too-many-unknown'))


    def test_weighted_cnf_matches_all_weight_one_or_two_assignments(self):
        class ClauseCollector:
            def __init__(self):
                self.clauses = []

            def add_clause(self, literals):
                self.clauses.append(tuple(literals))

        checked = 0
        for n in range(9):
            literals = [(i + 1) << 1 for i in range(n)]
            full = (1 << n) - 1
            for weights in itertools.product((1, 2), repeat=n):
                values = [sum(weights[i] for i in range(n) if bits & (1 << i))
                          for bits in range(1 << n)]
                for target in range(-1, sum(weights) + 2):
                    collector = ClauseCollector()
                    msolve._weighted_exactly(collector, literals, weights, target)
                    # Interpret the actual generated clauses independently
                    # using bit masks, without invoking either SAT encoder.
                    clauses = []
                    for clause in collector.clauses:
                        positive = sum(1 << ((lit >> 1) - 1) for lit in clause if not lit & 1)
                        negative = sum(1 << ((lit >> 1) - 1) for lit in clause if lit & 1)
                        clauses.append((positive, negative))
                    for bits, weight_sum in enumerate(values):
                        accepted = all((bits & pos) or ((full ^ bits) & neg)
                                       for pos, neg in clauses)
                        self.assertEqual(accepted, weight_sum == target,
                                         (weights, target, bits))
                        checked += 1
        self.assertEqual(checked, 1267029)
        self.assertLessEqual(msolve._minimal_overweight_masks.cache_info().currsize, 1024)

    def test_totalizer_matches_all_assignments_up_to_eight_inputs(self):
        checked = 0
        for n in range(9):
            for target in range(-1, n + 2):
                sat = msolve.SAT()
                literals = [sat.new_var() << 1 for _ in range(n)]
                msolve._totalizer_exactly(sat, literals, target)
                for bits in range(1 << n):
                    assumptions = [lit if bits & (1 << i) else lit ^ 1
                                   for i, lit in enumerate(literals)]
                    self.assertIs(sat.solve(assumptions), bits.bit_count() == target,
                                  (n, target, bits))
                    checked += 1
        self.assertEqual(checked, 5119)


if __name__ == '__main__':
    unittest.main()
