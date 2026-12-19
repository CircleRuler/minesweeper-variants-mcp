"""Tiny-board brute force, independent of solver tables, propagation and ray traversal."""
import itertools
import unittest
from ce_diagnose import PAIR, PatternBoard, audit_impossible, clock


def valid(mines, require_c, observations):
    if require_c:
        seen = set(list(mines)[:1])
        while True:
            new = {q for q in mines if any(max(abs(q[0]-p[0]),abs(q[1]-p[1]))==1 for p in seen)} - seen
            if not new:
                break
            seen |= new
        if seen != mines:
            return False
    for (x,y),value in observations:
        if (x,y) in mines:
            return False
        row = sorted([-1,3]+[a for a,b in mines if b==y])
        col = sorted([-1,3]+[b for a,b in mines if a==x])
        span = min(a for a in row if a>x)-max(a for a in row if a<x)-1
        span += min(b for b in col if b>y)-max(b for b in col if b<y)-2
        if value != span:
            return False
    return True


class ExactTest(unittest.TestCase):
    def test_witness_and_impossibility(self):
        cells = list(itertools.product(range(3),repeat=2))
        boards = [set(g) for g in itertools.combinations(cells,3)]
        for center in cells:
            for value in range(1,7):
                eng = PatternBoard(PAIR,3,3,1)
                eng.expose(center,"clue",("E",value))
                for conn in (True,False):
                    valid_sets = [g for g in boards if valid(g,conn,[(center,value)])]
                    for p in cells:
                        for mine in (False,True):
                            b = 1 << (p[1]*3+p[0])
                            got = eng.find(b if mine else 0,eng.s|(0 if mine else b),conn,eng.tables,clock()+1)
                            possible = [g for g in valid_sets if (p in g)==mine]
                            self.assertEqual(got is not None,bool(possible))
                            if conn:
                                no = audit_impossible(3,3,{p:mine},{center:value},clock()+1)
                                self.assertEqual(no,not bool(possible))
                            if got is not None:
                                self.assertIn({q for q in cells if got>>(3*q[1]+q[0])&1},possible)


if __name__ == "__main__":
    unittest.main()
