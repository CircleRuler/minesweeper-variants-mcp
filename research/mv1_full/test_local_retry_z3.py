"""Offline small-board cross-checks; no corpus IDs or private cells used by Engine."""
from itertools import combinations
from pathlib import Path
import sys
import time
import unittest
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent / "mv1_survey"))
import clues
import layout_local
import z3
from local_retry_z3 import Engine, eye


class RetryTests(unittest.TestCase):
    def test_every_small_eye_display(self):
        # Compare two independent eye encodings over every 3x3 assignment.
        v = {(x,y):z3.Bool(f"a{x}_{y}") for x in range(3) for y in range(3)}
        for p in v:
            for kind in ("E", "E'"):
                for value in range(-3,7):
                    prefix = z3.Solver()
                    clues.add(kind,(kind,value),*p,prefix,z3,v,3,3)
                    ref = z3.And(prefix.assertions())
                    s = z3.Solver()
                    s.add(eye(v,p,kind,value,3) != ref)
                    self.assertEqual(s.check(),z3.unsat)

    def test_valid_moves_on_tiny_layouts(self):
        cells = [(x,y) for x in range(3) for y in range(3)]
        for layout in sorted(layout_local.SUPPORTED):
            for kind,code in (("M","M"),("K","X"),("E","I"),("E'","H")):
                total = 4 if layout=="D" else 3
                worlds = [set(g) for g in combinations(cells,total) if layout_local.valid(layout,set(g),3,3,total)]
                self.assertTrue(worlds)
                first = worlds[0]
                eng = Engine((layout,kind),3,total,1)
                p = next(q for q in cells if q not in first)
                view = clues.render(kind,code,*p,first,3,3)
                eng.expose(p,"clue",view)
                worlds = [g for g in worlds if p not in g and clues.render(kind,code,*p,g,3,3)==view]
                true_m = set.intersection(*worlds)&eng.unknown
                true_s = eng.unknown-set.union(*worlds)
                state,ms,ss = eng.step(time.monotonic()+2)
                self.assertEqual(state,"move" if true_m or true_s else "stalled")
                self.assertLessEqual(ms,true_m)
                self.assertLessEqual(ss,true_s)
                if state=="move":
                    self.assertTrue(ms or ss)

    def test_alternate_exact_solver_tracks_new_exposures(self):
        class UnknownPrimary:
            def __init__(self, base):
                self.base = base
            def __getattr__(self, name):
                return getattr(self.base,name)
            def check(self,*assumptions):
                return z3.unknown
        a = Engine(("T","E'"),3,1,1)
        a.s = UnknownPrimary(a.s)
        self.assertEqual(a.step(time.monotonic()+2),("stalled",set(),set()))
        self.assertIsNotNone(a.alt)
        a.expose((0,0),"flag")
        state,ms,ss = a.step(time.monotonic()+2)
        self.assertEqual(state,"move")
        self.assertFalse(ms)
        self.assertEqual(ss,a.unknown)

    def test_timeout_is_not_infeasibility(self):
        a = Engine(("T","E'"),3,3,.3)
        self.assertEqual(a.step(time.monotonic()-1),("timeout",set(),set()))
        a.expose((0,0),"clue",("E'",999))
        self.assertEqual(a.step(time.monotonic()+1),("inconsistent",set(),set()))


if __name__ == "__main__":
    unittest.main()
