"""Soundness regressions for the [D] domino solver."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import dsolve


def degree_rule_holds(mines, w, h):
    for x, y in mines:
        count = sum((x + dx, y + dy) in mines for dx, dy in
                    ((0, -1), (1, 0), (0, 1), (-1, 0)))
        if count != 1:
            return False
    return True


def assignment_assumptions(vars_by_cell, mines):
    return [
        (var << 1) if cell in mines else ((var << 1) | 1)
        for cell, var in vars_by_cell.items()
    ]


class DRuleEncodingTests(unittest.TestCase):
    def test_small_boards_match_independent_degree_rule_exhaustively(self):
        for w, h in ((1, 1), (1, 2), (2, 2), (2, 3), (3, 2)):
            cells = [(x, y) for y in range(h) for x in range(w)]
            blank = [["#"] * w for _ in range(h)]
            for total in range(len(cells) + 1):
                with self.subTest(width=w, height=h, total=total):
                    sat, variables, _ = dsolve._build_model(blank, w, h, total)
                    for bits in range(1 << len(cells)):
                        mines = {cell for i, cell in enumerate(cells)
                                 if bits & (1 << i)}
                        if len(mines) != total:
                            continue
                        actual = sat.solve(assignment_assumptions(variables, mines))
                        expected = degree_rule_holds(mines, w, h)
                        self.assertEqual(actual is True, expected,
                                         msg=f"{w}x{h} mines={sorted(mines)}")

    def test_diagonal_domino_contact_is_allowed(self):
        w = h = 3
        mines = {(0, 0), (1, 0), (2, 1), (2, 2)}
        self.assertTrue(degree_rule_holds(mines, w, h))
        sat, variables, _ = dsolve._build_model([["#"] * w for _ in range(h)],
                                                w, h, len(mines))
        self.assertIs(sat.solve(assignment_assumptions(variables, mines)), True)

    def test_edge_touching_dominoes_violate_the_rule(self):
        w = h = 2
        mines = {(0, 0), (1, 0), (0, 1), (1, 1)}
        self.assertFalse(degree_rule_holds(mines, w, h))
        sat, variables, _ = dsolve._build_model([["#"] * w for _ in range(h)],
                                                w, h, len(mines))
        self.assertIs(sat.solve(assignment_assumptions(variables, mines)), False)

    def test_center_is_forced_in_a_three_cell_line_with_two_mines(self):
        mines, safes = dsolve.solve([["#", "#", "#"]], 3, 1, 2, budget=2)
        self.assertEqual(mines, {(1, 0)})
        self.assertEqual(safes, set())

    def test_clues_count_eight_neighbors_and_flags_count_toward_total(self):
        grid = [["1", "F", "#"], ["_", "_", "_"]]
        mines, safes = dsolve.solve(grid, 3, 2, 2, budget=2)
        self.assertEqual(mines, {(2, 0)})
        self.assertEqual(safes, set())


    def test_question_mark_state_is_fixed_safe(self):
        sat, _, unknown = dsolve._build_model([["Q", "#"]], 2, 1, 2)
        self.assertEqual(unknown, [(1, 0)])
        self.assertIs(sat.solve(), False)

    def test_special_clue_cell_is_safe_and_its_value_is_conservatively_ignored(self):
        sat, _, unknown = dsolve._build_model([["?", "#", "#", "#"]], 4, 1, 2)
        self.assertEqual(unknown, [(1, 0), (2, 0), (3, 0)])
        self.assertIs(sat.solve(), True)

    def test_inconsistent_clue_is_rejected(self):
        sat, _, _ = dsolve._build_model([["1", "#"], ["#", "#"]], 2, 2, 2)
        self.assertIs(sat.solve(), False)
        sat, _, _ = dsolve._build_model([["2", "#"], ["#", "#"]], 2, 2, 2)
        self.assertIs(sat.solve(), True)


if __name__ == "__main__":
    unittest.main()
