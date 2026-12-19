"""Tiny exhaustive public-state checks and an optional fixed, aggregate-only corpus sample."""
from itertools import product
from random import Random
from time import monotonic
import unittest
from fast_global import Engine, bits, clue_table
import layout_global
import clues


class OracleTests(unittest.TestCase):
    def test_complete_and_partial_layouts(self):
        rng = Random(150)
        for layout in ("C","S","O"):
            w = 3
            cells = [(x,y) for y in range(w) for x in range(w)]
            for total in range(w*w+1):
                eng = Engine((layout,"M"),w,total,2)
                models = []
                for mask in range(1<<(w*w)):
                    if mask.bit_count()!=total: continue
                    expected = layout_global.valid(layout,{p for i,p in enumerate(cells) if mask>>i&1},w,w,total)
                    self.assertEqual(eng.prop(mask,eng.all^mask,True) is not None,expected)
                    if expected: models.append(mask)
                for _ in range(40):
                    m = rng.randrange(512) & rng.randrange(512)
                    s = rng.randrange(512) & ~m
                    ok = [v for v in models if (m&~v)==0 and not (s&v)]
                    row = eng.prop(m,s,True)
                    if ok:
                        self.assertIsNotNone(row)
                        self.assertTrue(all(not (row[0]&~v or row[1]&v) for v in ok))
                    witness = eng.search(m,s,True,0,monotonic()+1)
                    self.assertEqual(witness is not None,bool(ok))
                    if ok: self.assertIn(witness,ok)

    def test_clue_domains(self):
        w,p = 3,(1,1)
        cells = [(x,y) for y in range(w) for x in range(w)]
        for kind in set(clues.EXTRA.values()):
            codes = [c for c,k in clues.EXTRA.items() if k==kind]
            tokens = {}
            for m in range(512):
                if m&16: continue
                truth = {v for i,v in enumerate(cells) if m>>i&1}
                tokens[m] = {clues.render("#'",c,*p,truth,w,w) for c in codes}
            for t in set.union(*tokens.values()):
                allowed,cols = clue_table(w,p,t)
                for m,shown in tokens.items():
                    live = allowed
                    for b,ones,zeros in cols: live &= ~(zeros if m&b else ones)
                    self.assertEqual(bool(live),t in shown)


def benchmark():
    from survey import catalog, replay, select
    db = catalog()
    for la,cl in product(("C","O","S"),("E","E'","#","#'","W","N")):
        pair = la,cl
        row = replay(pair,8,select(db[pair][8]),2,12,Engine)
        print(" ".join(pair),row["status"],row["seconds"],row["calls"],flush=True)


if __name__ == "__main__":
    import sys
    if sys.argv[1:]==["--benchmark"]: benchmark()
    else: unittest.main()
