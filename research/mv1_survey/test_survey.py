"""Public proof search and referee tests on invented boards; no private data needed."""
import unittest
from unittest.mock import patch
from survey import PublicSolver,replay,select


class TestSurvey(unittest.TestCase):
    def test_blind_orientation_and_clue(self):
        # One horizontal domino on a 2x2 board, fixed upper-left mine and lower-left safe.
        e = PublicSolver(("D","X"),2,2,3)
        e.expose((0,0),"flag")
        e.expose((0,1),"safe")
        self.assertEqual(e.step(float("inf")),("move",{(1,0)},{(1,1)}))

    def test_symmetry_inconsistency_and_expiry_are_not_moves(self):
        e = PublicSolver(("D","X"),2,2,3)
        self.assertEqual(e.step(float("inf")),("stalled",set(),set()))
        self.assertEqual(e.step(-1),("timeout",set(),set()))
        e.expose((0,0),"flag")
        e.expose((1,1),"flag")
        self.assertEqual(e.step(float("inf")),("inconsistent",set(),set()))

    def test_referee_rejects_whole_unsafe_batch(self):
        # Column-major truth: both mines in top row. No initial clue.
        rec=("synthetic","fqfq",2)
        with patch.object(PublicSolver,"step",return_value=("move",{(0,0)},{(1,0)})):
            r = replay(("D","X"),2,rec,1,2)
            self.assertEqual((r["status"],r["flags"],r["reveals"]),("unsafe",0,0))
        rec=("synthetic","FQfq",2)
        r = replay(("D","X"),2,rec,1,2)
        self.assertEqual((r["status"],r["flags"],r["reveals"]),("solved",1,1))

    def test_selection_does_not_use_order_or_private_payload(self):
        a,b=("aa","payload1",2),("bb","payload2",4)
        c,d=(a[0],"other",0),(b[0],"something",3)
        self.assertEqual(select([a,b])[0],select([d,c])[0])
