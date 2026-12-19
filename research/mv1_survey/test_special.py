"""Synthetic, no-corpus tests for the special-pair evidence."""
import unittest
from unittest.mock import patch
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import special as sp
import z3


class SpecialTests(unittest.TestCase):
    def test_u_matches_oracle_on_two_by_three(self):
        coords=[(x,y) for x in range(2) for y in range(3)]
        v={p:z3.Bool(f"t{p}") for p in coords}
        s=z3.Solver(); sp.add_u(s,v)
        for mask in range(64):
            mines={p for i,p in enumerate(coords) if mask>>i&1}
            expected=all(abs(a-c)+abs(b-d)!=1 for a,b in mines for c,d in mines)
            self.assertEqual(sp.u_valid(mines),expected)
            fixed=[v[p] if p in mines else z3.Not(v[p]) for p in coords]
            self.assertEqual(s.check(*fixed)==z3.sat,expected)
        self.assertTrue(sp.u_valid({(0,0),(1,1)}))

    def test_component_cuts_preserve_all_legal_boards(self):
        from itertools import combinations
        for pair in (("C","D"),("O","T")):
            engine=sp.Engine(pair,3,3 if pair[0]=="O" else 4,1,cuts=True)
            n=engine.s.total
            for chosen in combinations(engine.v,n):
                truth=set(chosen)
                wanted=all(sp.layout_mod(t).valid(t,truth,3,3,n) for t in pair)
                engine.s.set(timeout=1000)
                fixed=[b if p in truth else z3.Not(b) for p,b in engine.v.items()]
                result=engine.s.check(*fixed)
                self.assertNotEqual(result,z3.unknown)
                self.assertEqual(result==z3.sat,wanted)

    def test_special_clues(self):
        # Only one orthogonal odd mine contributes in the cross; the
        # even diagonal affects the ordinary region but not the cross.
        p=(2,2); truth={(2,1),(1,1),(4,2)}
        for pair,c,k,n in (("LM","L","L+M",2),("LM","G","L+M",4),
                           ("MX","M","M+X",3),("NX","N","N+X",0),
                           ("MN","N","M+N",1),("CQ","O","V",2)):
            self.assertEqual(sp.render(tuple(pair),c,p,truth),(k,n))
        self.assertEqual(sp.render(tuple("LM"),"L",p,set()),("L+M",1))
        self.assertEqual(sp.render(tuple("LM"),"G",p,set()),("L+M",1))
        self.assertEqual(sp.render(sp.UW,"T",(0,0),{(1,0),(1,1)}),("W",(2,)))
        self.assertEqual(sp.render(sp.UW,"T",(1,1),{(0,0),(1,0)}),("W",(2,)))

    def test_l_sign_is_not_public(self):
        p=(1,1); engine=sp.Engine(tuple("LM"),3,1,1)
        engine.expose(p,"clue",("L+M",1))
        # A weighted score 2 (one odd mine) fits display 1, score 1 does not.
        self.assertEqual(engine.s.check(engine.v[0,1]),z3.sat)
        self.assertEqual(engine.s.check(engine.v[0,0]),z3.unsat)

    def test_wrong_batch_never_applied(self):
        with patch.object(sp.Engine,"step", return_value=("move",{(0,1)},{(1,1)})):
            row=sp.replay(sp.UW,2,("synthetic","Fqtt",1))
        self.assertEqual((row["status"],row["flags"],row["reveals"]),("unsafe",0,0))

    def test_bad_truth_stops_before_engine(self):
        with patch.object(sp,"Engine",side_effect=AssertionError):
            row=sp.replay(sp.UW,2,("synthetic","fftt",2))
        self.assertEqual(row["status"],"layout-mismatch")


if __name__=="__main__":
    unittest.main()
