"""Compare native graph partial-closures and exact SAT with independent tiny layouts."""
from random import Random
from time import monotonic
import unittest
from fast_global_v2 import Engine,points
import layout_global


class NativeChecks(unittest.TestCase):
    def test_native_exact(self):
        rng = Random(41)
        for w in (2,3):
            a = (1<<(w*w))-1
            for layout in ("O","C","S"):
                for total in range(w*w+1):
                    e = Engine((layout,"#"),w,total,1); e.sync()
                    models = [mask for mask in range(a+1) if mask.bit_count()==total and
                              layout_global.valid(layout,set(points(mask,w)),w,w,total)]
                    for mask in range(a+1):
                        self.assertEqual(e.close(mask,a^mask) is not None,mask in models)
                    for _ in range(40):
                        m,s = rng.randrange(a+1),rng.randrange(a+1)
                        s &= ~m
                        cs = [v for v in models if not (m&~v or s&v)]
                        row = e.close(m,s)
                        if cs: self.assertTrue(row and all(not (row[0]&~v or row[1]&v) for v in cs))
                        st,sol = e.find(m,s,monotonic()+1)
                        self.assertEqual(st,"sat" if cs else "unsat")
                        if cs: self.assertIn(sol,cs)


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--benchmark"]:
        from test_fast_global import benchmark
        # The same preselected records, independent solver engine.
        import test_fast_global
        test_fast_global.Engine=Engine
        benchmark()
    else: unittest.main()
