import itertools
import re
import unittest
from run_ring_corpus import ring_clue, wsolve


class WallTests(unittest.TestCase):
    def test_truncation_is_not_a_proof(self):
        grid = [list("#T#")]
        for cap in (1, 2, 400000):
            self.assertEqual(wsolve.solve(grid, 3, 1, 1, {"1,0": "1"}, cap=cap),
                             (set(), set()))

    def test_oracle_matches_all_ring_configurations(self):
        offsets = [(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1)]
        for bits in itertools.product((0, 1), repeat=8):
            mines = {(1+x,1+y) for (x,y), b in zip(offsets,bits) if b}
            s = "".join(map(str,bits))
            if "0" in s:
                j = s.index("0")
                s = s[j:] + s[:j]
            want = " ".join(str(n) for n in sorted(map(len, re.findall("1+", s))))
            self.assertEqual(ring_clue("W", 1, 1, mines, 3, 3), want)
