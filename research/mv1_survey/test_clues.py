"""Synthetic-only differential/referee tests; no puzzle records or payloads."""
from collections import defaultdict
from pathlib import Path
import random
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tests"))
import clues
import run_ahksolve_corpus as knight
import run_esolve_corpus as cave
import run_lsolve_corpus as liar
import run_msolve_corpus as weighted
import run_nsolve_corpus as signed
import run_psolve_corpus as partitions
import run_xsolve_corpus as cross
import run_prime_corpora as primes
import run_prime_corpus as cave2
import run_rainbow_corpora as rainbow
import wsolve
import z3


def text(value):
    return " ".join(map(str, value)) if isinstance(value, tuple) else str(value)


class PublicClueTests(unittest.TestCase):
    def test_display_differential(self):
        # Asymmetric boards and a fixed RNG for reproducible, non-corpus fixtures.
        rng = random.Random(714)
        for w, h in ((1, 1), (2, 5), (5, 3), (5, 5)):
            for _ in range(16):
                pos = (rng.randrange(w), rng.randrange(h))
                mines = {(x,y) for x in range(w) for y in range(h) if rng.getrandbits(1)} - {pos}
                args = (*pos, mines, w, h)
                for code, mapped in rainbow.EXTRA_TAGS.items():
                    kind = mapped.strip("[]").replace("][", "+")
                    token = clues.render("#'", code.lower(), *args)
                    self.assertEqual(token[0],kind)
                    self.assertEqual(text(token[1]), rainbow._display(code, *args))
                    self.assertEqual(token, clues.render(mapped, code, *args))
                    if code in rainbow.BASE_TAGS:
                        self.assertEqual(token, clues.render("#", code, *args))
                refs = {"M": weighted.weighted_clue(*args), "N": signed.displayed_clue(*args),
                        "S": partitions.displayed_clue(*args), "I": cave.displayed_clue(*args),
                        "H": cave2.clue("E'", *args), "Z": cross.displayed_clue(*args),
                        "Y": primes.clue_value("X'", *args), "R": primes.clue_value("W'", *args),
                        "X": knight.rule_clue("K", *args)}
                for code in "GL":
                    refs[code] = liar.displayed_clue(code, *args)
                for code, expected in refs.items():
                    self.assertEqual(text(clues.render("#'", code, *args)[1]), str(expected))

    def test_all_ring_displays_including_wrap_and_full(self):
        cells = wsolve.ring_cells(1, 1, 3, 3)
        for mask in range(256):
            bits = [bool(mask & (1 << i)) for i in range(8)]
            runs = tuple(wsolve.runs_of(bits))
            mines = {(col,row) for (row,col), bit in zip(cells,bits) if bit}
            for code, expected in (("T",runs or (0,)),("R",max(runs,default=0)),("S",len(runs))):
                self.assertEqual(clues.render("#'",code,1,1,mines,3,3)[1],expected)

    def test_encoder_models_equal_public_display_preimages(self):
        # For each token, enumerate the encoder's entire model set on a tiny
        # rectangle. Each reference preimage is a UNION across raw directions.
        w,h = 3,2
        pos = (0,0)
        v = {(x,y): z3.Bool(f"p{x}_{y}") for x in range(w) for y in range(h)}
        cells = list(v.keys() - {pos})
        expect = defaultdict(set)
        for mask in range(1 << len(cells)):
            mines = frozenset(p for i,p in enumerate(cells) if mask >> i & 1)
            for code, mapped in rainbow.EXTRA_TAGS.items():
                kind = mapped.strip("[]").replace("][", "+")
                s = rainbow._display(code,*pos,mines,w,h)
                value = tuple(map(int,s.split())) if kind == "W" else int(s)
                expect[kind,value].add(mines)
        for token, preimage in expect.items():
            solver = z3.Solver()
            clues.add("#'",token,*pos,solver,z3,v,w,h)
            actual = set()
            while solver.check() == z3.sat:
                model = solver.model()
                mines = frozenset(p for p,b in v.items() if z3.is_true(model.eval(b,model_completion=True)))
                actual.add(mines)
                solver.add(z3.Or([z3.Not(b) if p in mines else b for p,b in v.items()]))
            self.assertEqual(actual, preimage)

    def test_no_private_direction_or_fallback(self):
        # Identical public token from different private codes/worlds.
        for tag, plus, minus in (("L","G","L"),("L+M","D","E")):
            a = clues.render("#'",plus,1,1,set(),3,3)
            b = clues.render("#'",minus,1,1,{(0,0),(2,0)},3,3)
            self.assertEqual(a, (tag,1))
            self.assertEqual(a,b)
        with self.assertRaises(NotImplementedError):
            clues.render("#","R",1,1,set(),3,3)
        with self.assertRaises(NotImplementedError):
            clues.render("L","M",1,1,set(),3,3)
        with self.assertRaises(ValueError):
            clues.add("#",("L",1,"G"),0,0,None,z3,{},1,1)


if __name__ == "__main__":
    unittest.main()
