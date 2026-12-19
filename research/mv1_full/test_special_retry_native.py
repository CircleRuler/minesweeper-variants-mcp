"""No-corpus, joint-constraint tests for the isolated retry backend."""
import time
import unittest
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import special_retry_native as s


class NativeRetryTests(unittest.TestCase):
    def test_all_complete_three_by_three_worlds(self):
        for pair in sorted(s.PAIRS):
            engines = [s.Engine(pair,3,n,1) for n in range(10)]
            for mask in range(512):
                truth = {divmod(i,3) for i in range(9) if mask >> i & 1}
                valid = all(s.special.layout_mod(k).valid(k,truth,3,3,len(truth)) for k in pair)
                status,_ = engines[len(truth)].find(mask,511^mask)
                self.assertEqual(status,"sat" if valid else "unsat")

    def test_partial_actions_against_every_completion(self):
        for pair in sorted(s.PAIRS):
            n = 4
            legal = []
            for mask in range(512):
                if mask.bit_count() != n: continue
                t = {divmod(i,3) for i in range(9) if mask >> i & 1}
                if all(s.special.layout_mod(k).valid(k,t,3,3,n) for k in pair):
                    legal.append(t)
            self.assertTrue(legal)
            for truth in legal[::max(1,len(legal)//4)]:
                engine = s.Engine(pair,3,n,1)
                worlds = legal.copy()
                p = min(truth)
                engine.expose(p,"flag")
                worlds = [t for t in worlds if p in t]
                for q in sorted(engine.unknown-truth)[:2]:
                    token = s.special.render(pair,"O",q,truth)
                    engine.expose(q,"clue",token)
                    worlds = [t for t in worlds if q not in t and s.special.render(pair,"O",q,t)==token]
                status,mines,safes = engine.step(time.monotonic()+1)
                self.assertIn(status,("move","stalled"))
                self.assertFalse(mines & safes)
                self.assertLessEqual(mines|safes,engine.unknown)
                for t in worlds:
                    self.assertLessEqual(mines,t)
                    self.assertFalse(safes & t)
                if status == "stalled":
                    for q in engine.unknown:
                        self.assertEqual({q in t for t in worlds},{False,True})

    def test_bad_batch_and_unsupported(self):
        with patch.object(s.Engine,"step",return_value=("move",{(1,1)},{(1,0)})):
            row = s.replay_special(tuple("CT"),2,("fixture","Fqoq",1),1,1)
        self.assertEqual((row["status"],row["flags"],row["reveals"]),("unsafe",0,0))
        self.assertEqual(s.replay_special(tuple("LM"),2,("x","Gqgg",0),1,1)["status"],"unsupported")
        self.assertEqual(s.replay_special(tuple("CT"),2,("x","Fqoq",1),0,0)["status"],"timeout")


if __name__ == "__main__":
    unittest.main()
