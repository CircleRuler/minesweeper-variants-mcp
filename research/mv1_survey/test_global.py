"""Offline synthetic-board checks (no corpus fixtures or game dependencies)."""
from itertools import combinations
import unittest

import z3

if __package__:
    from . import layout_global as layout
else:
    import layout_global as layout


class GlobalLayoutTests(unittest.TestCase):
    def compare(self, tag, w, h, mines, expected):
        total = len(mines)
        self.assertEqual(layout.valid(tag, mines, w, h, total), expected)
        solver = z3.Solver()
        v = {(x, y): z3.FreshBool() for x in range(w) for y in range(h)}
        layout.add(tag, solver, z3, v, w, h, total)
        result = solver.check(*[v[p] if p in mines else z3.Not(v[p]) for p in v])
        self.assertEqual(result, z3.sat if expected else z3.unsat)

    def test_discriminating_cases(self):
        self.compare("C", 3, 3, {(0, 0), (1, 1), (2, 2)}, True)
        self.compare("C", 3, 3, {(0, 0), (2, 2)}, False)
        self.compare("S", 3, 3, {(0, 0), (1, 1)}, False)
        self.compare("S", 3, 3, {(2, 2), (2, 1), (1, 1)}, True)
        self.compare("S", 3, 3, {(0, 1), (1, 1), (1, 0), (2, 1)}, False)
        # A separate cycle has no endpoints; checking only degrees misses it.
        self.compare("S", 4, 2, {(0, 0), (0, 1), (2, 0), (2, 1), (3, 0), (3, 1)}, False)
        # Edge-connected mine components need not connect inside the board.
        self.compare("O", 3, 3, {(0, 1), (2, 2)}, True)
        self.compare("O", 3, 3, {(1, 1)}, False)
        self.compare("O", 3, 3, {(0, 1), (1, 1), (2, 1)}, False)
        self.compare("O", 2, 2, {(1, 0), (0, 1)}, False)

    def test_exact_projection(self):
        # Fix board literals but never witness variables. SAT <=> direct BFS.
        # Testing every total includes empty/full layouts and one-cell paths.
        for w, h in ((1, 1), (1, 3), (3, 2), (3, 3)):
            cells = [(x, y) for x in range(w) for y in range(h)]
            for tag in ("C", "O", "S"):
                for total in range(len(cells) + 1):
                    solver = z3.Solver()
                    v = {p: z3.FreshBool() for p in cells}
                    layout.add(tag, solver, z3, v, w, h, total)
                    for picked in combinations(cells, total):
                        mines = set(picked)
                        expected = layout.valid(tag, mines, w, h, total)
                        pins = [v[p] if p in mines else z3.Not(v[p]) for p in cells]
                        self.assertEqual(solver.check(*pins), z3.sat if expected else z3.unsat,
                                         msg=f"projection mismatch: {tag} {w}x{h}, total={total}")

    def test_domain_and_count(self):
        for tag in ("C", "O", "S"):
            self.assertFalse(layout.valid(tag, {(2, 0)}, 2, 1, 1))
            self.assertFalse(layout.valid(tag, {(0, 0)}, 2, 1, 2))
            solver = z3.Solver()
            v = {p: z3.FreshBool() for p in ((0, 0), (1, 0))}
            layout.add(tag, solver, z3, v, 2, 1, 2)
            self.assertEqual(solver.check(z3.Not(v[0, 0])), z3.unsat)


if __name__ == "__main__":
    unittest.main()
