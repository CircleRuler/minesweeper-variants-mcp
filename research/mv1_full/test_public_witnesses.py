"""Check every optimized family against all possible layouts on invented tiny boards.
No corpus payload or game integration needed. This checks soundness, not coverage of game play."""
import hashlib
from itertools import product
from pathlib import Path
import random
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'mv1_survey'))
import clues, layout_global, layout_local, special, survey

WIDTH = 3
CELLS = tuple(product(range(WIDTH), repeat=2))
ALL = [frozenset(q for i,q in enumerate(CELLS) if mask >> i & 1) for mask in range(1 << len(CELLS))]
GLOBAL = {"C", "O", "S"}
VERIFIED = {("D","X"), ("Q","T"), ("Q","X"), ("T","X")}

def legal(pair, mines):
    if pair == special.UW:
        return special.u_valid(mines)
    tags = pair if pair in special.LAY else () if pair in special.DUAL else pair[:1]
    return all((layout_global if t in GLOBAL else layout_local).valid(t, mines, WIDTH, WIDTH, len(mines)) for t in tags)

def codes(pair):
    if pair in special.PAIRS:
        return special.DUAL.get(pair, "T" if pair == special.UW else "O")
    tag = pair[1]
    return tuple(c for c,k in clues.EXTRA.items() if k == tag or tag == "#'" or tag == "#" and c in clues.BASE)

def display(pair, c, p, m):
    return special.render(pair, c, p, m) if pair in special.PAIRS else clues.render(pair[1], c, *p, m, WIDTH, WIDTH)

class PublicWitnessTests(unittest.TestCase):
    def test_opposite_witnesses_for_every_family(self):
        import fast_local, fast_global_v2 as fast_global, full_special
        pairs = (set(product(survey.LAYOUTS, survey.CLUES)) | special.PAIRS) - VERIFIED
        self.assertEqual(len(pairs), 150)
        for pair in sorted(pairs):
            choices = [m for m in ALL if 0 < len(m) < len(CELLS)-2 and legal(pair,m)]
            rng = random.Random(int.from_bytes(hashlib.sha256(str(pair).encode()).digest()[:8]))
            ctor = full_special.Engine if pair in special.PAIRS else fast_global.Engine if pair[0] in GLOBAL else fast_local.Engine
            alphabet = codes(pair)
            for trial in range(max(4, len(alphabet))):
                with self.subTest(pair=pair, trial=trial):
                    truth = rng.choice(choices)
                    safe = [p for p in CELLS if p not in truth]
                    obs = [(p,display(pair,alphabet[(trial+i)%len(alphabet)],p,truth))
                           for i,p in enumerate(rng.sample(safe,1+trial%2))]
                    known_mines = {rng.choice(sorted(truth))} if trial%3 == 0 else set()
                    eng = ctor(pair, WIDTH, len(truth), 3)
                    for p in known_mines: eng.expose(p, "flag")
                    for p,t in obs: eng.expose(p, "clue", t)
                    # Only the displayed kind and value are public; e.g., either liar sign may fit.
                    worlds = [m for m in choices if len(m)==len(truth) and known_mines<=m and
                              all(p not in m and any(display(pair,c,p,m)==t for c in alphabet) for p,t in obs)]
                    self.assertIn(truth, worlds)
                    status, mines, safes = eng.step(time.monotonic()+4)
                    self.assertIn(status, ("stalled","move"))
                    self.assertEqual(bool(mines or safes), status == "move")
                    self.assertFalse(mines & safes)
                    self.assertTrue(mines|safes <= set(CELLS)-known_mines-{p for p,_ in obs})
                    self.assertTrue(all(mines <= m and not safes & m for m in worlds), "counterexample to a forced move")
                    if status == "stalled":
                        self.assertTrue(all(any(p in m for m in worlds) and any(p not in m for m in worlds) for p in eng.unknown))

if __name__ == "__main__":
    unittest.main()
