"""Joint model vs. an independent, exhaustive assignment oracle on small boards."""
import itertools
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "solvers"))
import pairsolve


DX, QT, QX, TX = "[D][X]", "[Q][T]", "[Q][X]", "[T][X]"
solve = pairsolve.solve_detailed


def legal(mines, w, h, pair):
    if pair == DX:
        return all(sum(abs(x - a) + abs(y - b) == 1 for a, b in mines) == 1
                   for x, y in mines)
    if pair in (QT, QX):
        for x in range(w - 1):
            for y in range(h - 1):
                if not any(x <= a <= x + 1 and y <= b <= y + 1 for a, b in mines):
                    return False
    if pair == QX:
        return True
    # Three collinear, equally spaced mines, with neighbouring endpoints
    # two steps apart (horizontal, vertical, or either diagonal).
    for (x, y), (a, b) in itertools.combinations(mines, 2):
        if (max(abs(x - a), abs(y - b)) == 2 and (x + a) % 2 == (y + b) % 2 == 0
                and ((x + a) // 2, (y + b) // 2) in mines):
            return False
    return True


def clue(mines, x, y, pair):
    if pair in (DX, QX, TX):
        return sum((x == a or y == b) and abs(x - a) + abs(y - b) <= 2
                   for a, b in mines)
    return sum(max(abs(x - a), abs(y - b)) == 1 for a, b in mines)


def completions(grid, layouts, total, pair):
    def agrees(mines):
        for y, row in enumerate(grid):
            for x, value in enumerate(row):
                if value == "#":
                    continue
                if ((x, y) in mines) != (value == "F"):
                    return False
                if value.isdigit() and clue(mines, x, y, pair) != int(value):
                    return False
        return True
    return [m for m in layouts if len(m) == total and agrees(m)]


class SafetyTests(unittest.TestCase):
    def test_malformed_fails_closed(self):
        for grid, w, h, total, pair in [
                (["#!"], 2, 1, 1, QT), (["#"], 2, 1, 1, DX),
                (None, 1, 1, 1, DX), ("#", 1, 1, 1, QT),
                ([[1, "#"]], 2, 1, 1, QT), ([["①"]], 1, 1, 0, QT),
                (["#"], 1, 1, True, QT), (["#"], 1, 1, 0, "[T][Q]"),
                (["#"], 1, 1, 0, "[D]"), (["#"], True, 1, 0, QT)]:
            with self.subTest(grid=grid, pair=pair):
                self.assertEqual(solve(grid, w, h, total, pair), (set(), set(), "malformed"))

    def test_deadline_and_no_backend(self):
        with patch.object(pairsolve, "_load_z3", return_value=None):
            for pair in (DX, QT, QX, TX):
                self.assertEqual(solve(["##"], 2, 1, 2, pair), (set(), set(), "no-backend"))
                self.assertEqual(solve(["##"], 2, 1, 2, pair, 0), (set(), set(), "timeout"))


@unittest.skipUnless(pairsolve._load_z3() is not None, "optional Z3 not installed")
class JointModelTests(unittest.TestCase):
    def test_exhaustive_oracle(self):
        rng = random.Random(674239)
        for pair in (DX, QT, QX, TX):
            for w, h in ((1, 4), (3, 3), (4, 2), (2, 4)):
                cells = [(x, y) for y in range(h) for x in range(w)]
                layouts = [set(m) for k in range(len(cells) + 1)
                           for m in itertools.combinations(cells, k) if legal(set(m), w, h, pair)]
                for case in range(18):
                    truth = rng.choice(layouts)
                    grid = [["#"] * w for _ in range(h)]
                    for x, y in cells:
                        if (x, y) in truth:
                            if rng.random() < 0.25:
                                grid[y][x] = "F"
                        elif rng.random() < 0.55:
                            grid[y][x] = rng.choice(["_", "Q", str(clue(truth, x, y, pair))])
                    total = len(truth) if case % 4 else rng.randint(0, len(cells))
                    models = completions(grid, layouts, total, pair)
                    unknown = {p for p in cells if grid[p[1]][p[0]] == "#"}
                    m = unknown.intersection(*models) if models else set()
                    s = unknown.difference(*models) if models else set()
                    status = ("inconsistent" if not models else "no-unknown" if not unknown
                              else "complete" if m or s else "no-forced")
                    with self.subTest(pair=pair, case=case, grid=grid, total=total):
                        self.assertEqual(solve(grid, w, h, total, pair), (m, s, status))

    def test_cross_pair_requires_both_rules(self):
        # Synthetic cases with a backbone cell still ambiguous in *each*
        # alternative: placement alone, cross clues alone, or placement
        # with a conventional eight-neighbour reading of the same number.
        cells = list(itertools.product(range(3), repeat=2))
        for pair, total, index, value in (
                (QX, 2, 0, 1),
                (TX, 5, 0, 2)):
            with self.subTest(pair=pair):
                x, y = index % 3, index // 3
                grid = [["#"] * 3 for _ in range(3)]
                grid[y][x] = str(value)
                all_layouts = [set(m) for m in itertools.combinations(cells, total)]
                placed = [m for m in all_layouts if legal(m, 3, 3, pair)]
                joint = completions(grid, placed, total, pair)
                cross_only = completions(grid, all_layouts, total, pair)
                eight_neighbour = completions(grid, placed, total, QT)
                grid[y][x] = "_"
                placement_only = completions(grid, placed, total, pair)
                grid[y][x] = str(value)
                unknown = set(cells) - {(x, y)}
                self.assertTrue(joint)
                mines, safes = unknown.intersection(*joint), unknown.difference(*joint)
                distinguishing = mines | safes
                for alternative in (cross_only, placement_only, eight_neighbour):
                    self.assertTrue(alternative)
                    distinguishing &= set.union(*alternative) - set.intersection(*alternative)
                self.assertTrue(distinguishing)
                self.assertEqual(solve(grid, 3, 3, total, pair), (mines, safes, "complete"))

    def test_cross_pairs_do_not_inherit_each_others_placement(self):
        # Fully fixed synthetic layouts isolate placement from clue geometry.
        for rows, accepted, rejected in ((["F" * 3], QX, TX), (["__"] * 2, TX, QX)):
            args = rows, len(rows[0]), len(rows), sum(row.count("F") for row in rows)
            self.assertEqual(solve(*args, accepted), (set(), set(), "no-unknown"))
            self.assertEqual(solve(*args, rejected), (set(), set(), "inconsistent"))

    def test_joint_deductions(self):
        # With only the cross clue or only the domino rule, every unknown
        # can still be a mine. Together they rule out the far corner.
        self.assertEqual(solve(["1##", "###", "###"], 3, 3, 2, DX),
                         (set(), {(2, 2)}, "complete"))
        # Q coverage and T exclusion together force the last mine at (3,1).
        mines = {(0, 1), (1, 1), (3, 1)}
        unknown = set(itertools.product(range(4), range(3))) - {(0, 0), (1, 0)}
        self.assertEqual(solve(["2_##", "####", "####"], 4, 3, 3, QT),
                         (mines, unknown - mines, "complete"))

    def test_contradictions_never_explode_into_actions(self):
        for grid, w, h, total, pair in [
                (["FFF#"], 4, 1, 3, QT), (["F##", "#F#", "##F"], 3, 3, 3, QT),
                (["Q_#", "__#"], 3, 2, 2, QT), (["####"], 4, 1, 1, DX),
                (["F_#"], 3, 1, 2, DX), (["9#"], 2, 1, 0, DX)]:
            self.assertEqual(solve(grid, w, h, total, pair), (set(), set(), "inconsistent"))

    def test_base_model_is_not_a_proof(self):
        # Allow the initial SAT query but expire before asking whether any
        # candidate can flip. Not even a uniquely determined flag is returned.
        for pair in (DX, QT, QX, TX):
            with patch.object(pairsolve.time, "monotonic", side_effect=[0, 0, 2]):
                self.assertEqual(solve(["##"], 2, 1, 2, pair, 1), (set(), set(), "timeout"))


if __name__ == "__main__":
    unittest.main()
