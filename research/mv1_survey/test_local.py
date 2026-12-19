"""Synthetic, offline-only regressions for the local survey rules."""
import itertools
import unittest

import z3

if __package__:
    from . import layout_local as rules
else:
    import layout_local as rules


def board(w, h):
    return {(x, y): z3.Bool(f"cell_{x}_{y}") for x in range(w) for y in range(h)}


class LocalRulesTest(unittest.TestCase):
    def test_exhaustive_symbolic_vs_concrete(self):
        # 3x3 covers diagonals, knight pairs, connected ships and all 2x2 blocks.
        for w, h in ((3, 3), (2, 3), (5, 1), (1, 1)):
            cells = board(w, h)
            for tag in rules.SUPPORTED:
                solvers = {}
                for bits in itertools.product((False, True), repeat=len(cells)):
                    mines = {p for p, bit in zip(cells, bits) if bit}
                    total = len(mines)
                    key = total if tag == "B" else None
                    if key not in solvers:
                        solvers[key] = z3.Solver()
                        rules.add(tag, solvers[key], z3, cells, w, h, total)
                    assignments = [b if p in mines else z3.Not(b) for p, b in cells.items()]
                    expected = z3.sat if rules.valid(tag, mines, w, h, total) else z3.unsat
                    self.assertEqual(solvers[key].check(*assignments), expected, (tag, w, h))

    def test_semantic_boundaries(self):
        cases = [
            ("A", 3, 3, [(0, 0), (2, 1)], False),
            ("A", 3, 3, [(0, 0), (2, 2)], True),
            ("B", 4, 2, [(0, 1), (1, 0), (2, 1), (3, 0)], True),
            ("B", 4, 2, [(0, 0), (1, 0), (2, 0), (3, 0)], False),
            ("B", 2, 2, [(0, 0)], False),
            ("D", 3, 3, [(0, 0), (1, 0), (2, 1), (2, 2)], True),
            ("D", 1, 1, [(0, 0)], False),
            ("D'", 1, 5, [(0, i) for i in range(5)], False),
            ("D'", 1, 4, [(0, i) for i in range(4)], True),
            ("D'", 3, 3, [(1, 0), (0, 1)], False),
            ("H", 2, 2, [(0, 0), (0, 1)], False),
            ("H", 2, 2, [(0, 0), (1, 0)], True),
            ("Q", 4, 2, [(0, 0), (3, 1)], False),
            ("Q", 3, 3, [(1, 1)], True),
            ("T", 3, 3, [(0, 2), (1, 1), (2, 0)], False),
            ("T'", 3, 3, [(0, 2), (1, 1), (2, 0), (0, 0)], False),
            ("T'", 4, 1, [(i, 0) for i in range(4)], True),
        ]
        for tag, w, h, coords, expected in cases:
            cells, s, mines = board(w, h), z3.Solver(), set(coords)
            rules.add(tag, s, z3, cells, w, h, len(mines))
            s.add([b == (p in mines) for p, b in cells.items()])
            self.assertEqual(s.check(), z3.sat if expected else z3.unsat, tag)
            self.assertEqual(rules.valid(tag, mines, w, h, len(mines)), expected, tag)

    def test_unknown_rule_rejected(self):
        with self.assertRaises(NotImplementedError):
            rules.add("?", z3.Solver(), z3, board(1, 1), 1, 1, 0)
        with self.assertRaises(NotImplementedError):
            rules.valid("?", set(), 1, 1, 0)


if __name__ == "__main__":
    unittest.main()
