"""Soundness regressions for the [D] domino solver."""
import os
import pathlib
import sys
import unittest
from unittest import mock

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


class DBackendTests(unittest.TestCase):
    @staticmethod
    def truth_boards(cells, w, h):
        for bits in range(1 << len(cells)):
            mines = {cell for i, cell in enumerate(cells) if bits & (1 << i)}
            if degree_rule_holds(mines, w, h):
                yield mines

    @staticmethod
    def clue(cell, mines):
        x, y = cell
        return sum(max(abs(x - mx), abs(y - my)) <= 1 for mx, my in mines)

    def test_all_reveal_masks_match_independent_backbone_and_legacy(self):
        z3 = dsolve._load_z3()
        if z3 is None:
            self.skipTest("optional Z3 not available")
        w, h = 3, 2
        cells = [(x, y) for y in range(h) for x in range(w)]
        truths = list(self.truth_boards(cells, w, h))
        for truth in truths:
            for mask in range(1 << len(cells)):
                known = {p for i, p in enumerate(cells) if mask & (1 << i)}
                unknown = set(cells) - known
                grid = [["#"] * w for _ in range(h)]
                for x, y in known:
                    grid[y][x] = "F" if (x, y) in truth else str(self.clue((x, y), truth))
                models = [m for m in truths if len(m) == len(truth)
                          and m & known == truth & known
                          and all(self.clue(p, m) == self.clue(p, truth) for p in known - truth)]
                mines = unknown & set.intersection(*models)
                safes = unknown - set.union(*models)
                status = ("no-unknown" if not unknown else
                          "complete" if mines or safes else "no-forced")
                with self.subTest(grid=grid, total=len(truth)):
                    expected = mines, safes, status
                    self.assertEqual(dsolve._solve_z3(z3, grid, w, h, len(truth)), expected)
                    self.assertEqual(dsolve._solve_legacy(grid, w, h, len(truth)), expected)

    def test_inconsistent_inputs_and_ignored_special_clues(self):
        cases = [(["###"], 1, (set(), set(), "inconsistent")),
                 (["##"], 4, (set(), set(), "inconsistent")),
                 (["2#", "Q?"], 2, (set(), set(), "inconsistent")),
                 (["F#F"], 2, (set(), set(), "inconsistent")),
                 (["Q##?"], 2, ({(1, 0), (2, 0)}, set(), "complete"))]
        for grid, total, expected in cases:
            args = grid, len(grid[0]), len(grid), total
            with self.subTest(grid=grid, total=total):
                self.assertEqual(dsolve.solve_detailed(*args), expected)
                self.assertEqual(dsolve._solve_legacy(*args), expected)

    def test_unavailable_and_disabled_z3_fall_back(self):
        args = (["###"], 3, 1, 2)
        with mock.patch.object(dsolve, "_solve_legacy", wraps=dsolve._solve_legacy) as legacy:
            for ctx in (mock.patch.object(dsolve, "_load_z3", return_value=None),
                        mock.patch.dict(os.environ, {"MV1_DISABLE_Z3": "1"})):
                with ctx:
                    self.assertEqual(dsolve.solve_detailed(*args), ({(1, 0)}, set(), "complete"))
            self.assertEqual(legacy.call_count, 2)

    def test_unproved_base_values_never_returned_on_timeout(self):
        z3 = dsolve._load_z3()
        if z3 is None:
            self.skipTest("optional Z3 not available")
        args = (["###"], 3, 1, 2)
        # Time is available for the first model but not its disjunctive flip.
        with mock.patch.object(dsolve.time, "monotonic", side_effect=[0, 0, 2]):
            self.assertEqual(dsolve._solve_z3(z3, *args, budget=1), (set(), set(), "timeout"))
        self.assertEqual(dsolve._solve_z3(z3, *args, budget=0), (set(), set(), "timeout"))
        self.assertEqual(dsolve._solve_z3(z3, *args, assume_cap=2),
                         (set(), set(), "too-many-unknown"))


if __name__ == "__main__":
    unittest.main()
