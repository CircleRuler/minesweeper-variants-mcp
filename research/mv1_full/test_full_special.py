"""Public-only synthetic regression tests. Does not read the private corpus."""
from itertools import combinations
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import full_special as f


class SpecialFullTests(unittest.TestCase):
    def test_public_clue_tables_against_private_renderer(self):
        # Exhaust local assignments, at an interior point and at an edge.
        for pair in sorted(f.PAIRS):
            for p in ((2,2),(0,0),(1,2)):
                tag = "V" if pair in f.sp.LAY else ("W" if pair == f.sp.UW else "+".join(pair))
                cells, weights, slots = f._scope(tag, p, 5)
                observed = {}
                for m in range(1 << len(cells)):
                    truth = {q for i,q in enumerate(cells) if m >> i & 1}
                    for c in f.sp.DUAL.get(pair, "T" if pair == f.sp.UW else "O"):
                        k, value = f.sp.render(pair,c,p,truth)
                        self.assertEqual(k,tag)
                        observed[value] = observed.get(value,0) | (1 << m)
                for value, masks in observed.items():
                    self.assertEqual(f._pattern(tag,value,weights,slots),masks)

    def test_local_layouts_match_direct_rules(self):
        for pair in sorted(f.PAIRS):
            if pair not in f.sp.LAY and pair != f.sp.UW:
                continue
            coords = [divmod(i,3) for i in range(9)]
            for mask in range(512):
                truth = {p for i,p in enumerate(coords) if mask >> i & 1}
                if pair == f.sp.UW:
                    expected = f.sp.u_valid(truth)
                else:
                    expected = f.sp.layout_mod(pair[1]).valid(pair[1],truth,3,3,len(truth))
                    if pair[0] == "O":
                        for x in (0,1):
                            for y in (0,1):
                                a,b,c,d = (p in truth for p in ((x,y),(x+1,y),(x,y+1),(x+1,y+1)))
                                expected &= not (a==d and b==c and a!=b)
                accepts = all(table & (1 << sum((1 << n) for n,b in enumerate(bits) if b & mask))
                              for bits,cols,table in f._layout(pair,3))
                self.assertEqual(accepts,expected)

    def test_every_move_matches_all_public_completions(self):
        for pair in sorted(f.PAIRS):
            cells = list(f.sp.clues._cells("V",1,1,3,3)) + [(1,1)]
            worlds = [set(t) for t in combinations(cells, 3 if pair != ("C","D") else 4)]
            if pair in f.sp.LAY:
                worlds = [t for t in worlds if all(f.sp.layout_mod(k).valid(k,t,3,3,len(t)) for k in pair)]
            if pair == f.sp.UW:
                worlds = [t for t in worlds if f.sp.u_valid(t)]
            self.assertTrue(worlds)
            oracle = worlds[0]
            e = f.Public(pair,3,len(oracle),1)
            p = min(set(cells)-oracle)
            codes = f.sp.DUAL.get(pair,"T" if pair == f.sp.UW else "O")
            token = f.sp.render(pair,codes[0],p,oracle)
            e.expose(p,"clue",token)
            legal = [t for t in worlds if p not in t and any(f.sp.render(pair,c,p,t)==token for c in codes)]
            status, flags, opens = e.step(time.monotonic()+2)
            self.assertIn(status,("stalled","move"))
            for t in legal:
                self.assertLessEqual(flags,t)
                self.assertFalse(opens&t)
            if status == "stalled":
                for q in set(cells)-{p}:
                    self.assertEqual({q in t for t in legal},{True,False})

    def test_referee_rejects_entire_bad_batch(self):
        with patch.object(f.Public,"step",return_value=("move",{(0,1)},{(1,1)})):
            row = f.replay_special(f.sp.UW,2,("synthetic","Fqtt",1),1,1)
        self.assertEqual((row["status"],row["flags"],row["reveals"]),("unsafe",0,0))

    def test_private_subtypes_indistinguishable(self):
        seen = []
        class Capture:
            def __init__(self,*args):
                seen.append(args)
            def expose(self,*event):
                seen.append(event)
            def step(self,end):
                return "timeout",set(),set()
        with patch.object(f,"Public",Capture):
            a = f.replay_special(tuple("LM"),2,("private-a","Lllq",0),1,1)
            first = seen.copy(); seen.clear()
            b = f.replay_special(tuple("LM"),2,("private-b","Gqgg",0),1,1)
        self.assertEqual(seen,first)
        self.assertEqual(seen,[(tuple("LM"),2,0,1),((0,0),"clue",("L+M",1))])
        self.assertEqual(a["status"],b["status"])

    def test_contract_and_deadline(self):
        for pair, raw, total, budget, expected in [("UW","fftt",2,1,"layout-mismatch"),
                ("UW","zzzz",0,1,"invalid-record"),("UW","Fqtt",1,0,"timeout"),
                ("XX","ZZZZ",0,1,"unsupported"),("UW","Fqtt",1,1,"solved")]:
            row=f.replay_special(tuple(pair),2,("t",raw,total),budget,budget)
            self.assertEqual(set(row),set("id pair size status flags reveals calls seconds".split()))
            self.assertEqual(row["status"],expected)
            if expected=="solved":
                self.assertEqual((row["flags"],row["reveals"]),(0,3))


if __name__ == "__main__":
    unittest.main()
