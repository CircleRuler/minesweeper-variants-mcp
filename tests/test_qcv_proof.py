"""Cross-check Q/C/V forced actions against an independent small-board oracle."""
import itertools
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "solvers"))
from qcv_proof import prove


class QCVProofTests(unittest.TestCase):
    def test_all_small_placements(self):
        w, h = 3, 2
        cells = [(x, y) for y in range(h) for x in range(w)]
        around = {c: {p for p in cells if p != c and max(abs(c[0]-p[0]),abs(c[1]-p[1])) == 1} for c in cells}
        for rule in ("Q", "C", "V"):
            for total in range(4):
                layouts = [set(p) for p in itertools.combinations(cells, total)]
                if rule == "Q":
                    layouts = [p for p in layouts if all(any(x <= cx <= x+1 for cx,cy in p) for x in range(2))]
                if rule == "C":
                    def connected(p):
                        reached = set(list(p)[:1])
                        for _ in p:
                            reached |= {n for c in reached for n in around[c] if n in p}
                        return reached == p
                    layouts = [p for p in layouts if connected(p)]
                for truth in layouts:
                    for visible in (set(), {cells[0]}, set(cells[::2]), set(cells[1::2])):
                        clues = {c: len(around[c] & truth) for c in visible-truth}
                        flags = visible & truth
                        models = [p for p in layouts if p & visible == flags and all(len(around[c]&p) == n for c,n in clues.items())]
                        grid = [[("F" if (x,y) in flags else str(clues[x,y]) if (x,y) in clues else "#") for x in range(w)] for y in range(h)]
                        m,s,_ = prove(grid,w,h,total,rule)
                        self.assertEqual(m, set.intersection(*models) - visible)
                        self.assertEqual(s, set(cells) - set.union(*models) - visible)
    def test_incremental_fallback(self):
        from unittest.mock import patch
        from qcv_proof import prove_bounded
        from variant_sat_utils import _load_z3
        if _load_z3() is None:
            self.skipTest("optional Z3 runtime unavailable")
        for rule, grid, w, h, total in (
            ("C", [["F", "#", "#", "#"]], 4, 1, 2),
            ("C", [["#", "Q", "#", "#"]], 4, 1, 2),
            ("Q", [["#", "Q", "#"], ["Q", "Q", "#"]], 3, 2, 2),
        ):
            expected = prove(grid, w, h, total, rule)
            with patch("qcv_proof.prove", return_value=(set(), set(), "timeout")):
                self.assertEqual(prove_bounded(grid, w, h, total, rule), expected)
                if rule == "C":
                    self.assertEqual(prove_bounded(grid, w, h, total, rule, ranked=True), expected)

    def test_solver_limits(self):
        self.assertEqual(prove([["#"]],1,1,1,"V",budget=0)[2], "timeout")
        self.assertEqual(prove([["#"]],1,1,1,"V",assume_cap=0)[2], "too-many-unknown")
        self.assertEqual(prove([["8", "#"]],2,1,1,"V")[2], "inconsistent")
        self.assertEqual(prove([["F","Q","F","#"]],4,1,2,"C")[2], "inconsistent")
