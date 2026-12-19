"""Offline oracle tests for fast_local; no game, puzzle payloads or network required."""
from itertools import product
from pathlib import Path
import random
import sys
import time
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mv1_survey"))
import clues
import layout_local
import fast_local as f

def bits(cells,w):
    return sum(1<<(x*w+y) for x,y in cells)

class LocalTests(unittest.TestCase):
    def test_ternary_projection(self):
        # Independent full-assignment filter for ternary support entries.
        rng=random.Random(8603)
        for n in range(9):
            for density in (0,.12,.7,1):
                allow=bytes(rng.random()<density for _ in range(1<<n)); tab=f._support(allow)
                for code in (range(3**n) if n<=5 else [rng.randrange(3**n) for _ in range(200)]):
                    mine=safe=0; k=code
                    for i in range(n):
                        k,v=divmod(k,3)
                        mine |= (v==1)<<i; safe |= (v==2)<<i
                    worlds=[v for v,ok in enumerate(allow) if ok and v&mine==mine and not v&safe]
                    expected=-1
                    if worlds:
                        m=s=(1<<n)-1
                        for v in worlds: m &= v; s &= ~v
                        expected=m+(s<<8)
                    self.assertEqual(tab[code],expected)
    def test_full_board_layouts(self):
        rng=random.Random(4564)
        for w in (3,5,8):
            allmask=(1<<(w*w))-1
            candidates=range(512) if w==3 else [rng.getrandbits(w*w)&rng.getrandbits(w*w) for _ in range(150)]
            for tag in sorted(f.LOCAL):
                eng={}
                for mask in candidates:
                    total=mask.bit_count()
                    if total not in eng: eng[total]=f.Engine((tag,"M"),w,total,1)
                    good=layout_local.valid(tag,set(f.points(mask,w)),w,w,total)
                    st,answer=eng[total].find(mask,allmask^mask)
                    self.assertEqual(st,"sat" if good else "unsat")
                    if good:self.assertEqual(answer,mask)
    def test_all_public_clues(self):
        rng=random.Random(12912); w=8; allmask=(1<<64)-1
        for code,kind in clues.EXTRA.items():
            for p in ((0,0),(0,7),(7,7),(3,4)):
                for _ in range(5):
                    a=rng.getrandbits(64)&~bits([p],w); truth=set(f.points(a,w))
                    token=clues.render("#'",code,*p,truth,w,w)
                    # Use the documented blank C relaxation to isolate just the clue.
                    for trial in range(4):
                        b=a if not trial else rng.getrandbits(64)&~bits([p],w)
                        other=set(f.points(b,w))
                        good=any(clues.render("#'",c,*p,other,w,w)==token for c,k in clues.EXTRA.items() if k==kind)
                        e=f.Engine(("C","#'"),w,len(other),2);e.expose(p,"clue",token)
                        st,answer=e.find(b,allmask^b)
                        self.assertEqual(st,"sat" if good else "unsat")
    def test_no_guess_stall_and_conflict(self):
        e=f.Engine(("H","M"),3,1,3)
        self.assertEqual(e.step(time.monotonic()-1),("timeout",set(),set()))
        self.assertEqual(e.step(time.monotonic()+1),("stalled",set(),set()))
        e.add_clause(1,0)
        status,mines,safes=e.step(time.monotonic()+1)
        self.assertEqual(status,"move");self.assertEqual(len(mines),1);self.assertEqual(len(safes),8)
        e.add_clause(0,1)
        self.assertEqual(e.step(time.monotonic()+1),("inconsistent",set(),set()))
    def test_small_board_public_backbones(self):
        rng=random.Random(72);w=3; allmask=511
        for tag in sorted(f.LOCAL):
            masks=[a for a in range(1,511) if layout_local.valid(tag,set(f.points(a,w)),w,w,a.bit_count())]
            for _ in range(16):
                a=rng.choice(masks); total=a.bit_count(); expose=rng.getrandbits(9)
                expected=[z for z in masks if z.bit_count()==total and (z^a)&expose==0]
                e=f.Engine((tag,"M"),w,total,1)
                for p in f.points(expose,w): e.expose(p,"flag" if bits([p],w)&a else "safe")
                # Full sequence, exposing only proved flags/safes. No hidden sample passed in.
                while e.unknown:
                    status,m,s=e.step(time.monotonic()+1)
                    self.assertIn(status,("move","stalled")); known_m=bits(m,w); known_s=bits(s,w)
                    self.assertTrue(all(known_m&~z==0 and known_s&z==0 for z in expected))
                    if status=="stalled":
                        for p in e.unknown: self.assertEqual({bool(bits([p],w)&z) for z in expected},{False,True})
                        break
                    self.assertTrue(m|s);self.assertFalse(m&s)
                    for p in m:e.expose(p,"flag")
                    for p in s:e.expose(p,"safe")

if __name__=="__main__":unittest.main()
