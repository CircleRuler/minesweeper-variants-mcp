"""Test the second-attempt protocol in temporary synthetic ledgers, never official evidence."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import retry_native as v2
import run_full as d

class TestRetryNative(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = [d.Record(f"synthetic-{i}", pair, 5, 0, "q"*25, str(i)*64) for i, pair in enumerate(
            [("C","T"), ("C","M"), ("D","P"), ("U","W"), ("H","N"), ("O","Q")])]
        self.frozen = {"sources":{"old":"A"}, "python":"test", "z3":"test"}
        self.prov = {**self.frozen, "sources":{"old":"A", "new":"B"}}
        self.outcomes = ["timeout", "stalled", "timeout", "timeout", "solved", "unsafe"]
        self.visited = []
        d.execute(self.plan, 0, 1, self.root, 2., 12., False, True, self.run_board, self.frozen)
        self.outcomes = ["solved"] * len(self.plan); self.visited.clear()

    def run_board(self, r, budget, board_budget):
        self.visited.append(r.id)
        status = self.outcomes[self.plan.index(r)]
        return dict(id=r.id, pair=list(r.pair), size=r.size, status=status, flags=0,
                    reveals=25 if status=="solved" else 0, calls=1, private=r.raw)

    def retry(self, budget=8., frozen=None, prov=None):
        return v2.execute(self.plan, 0, 1, self.root, budget, 30., self.run_board,
                          self.frozen if frozen is None else frozen, self.prov if prov is None else prov)

    def test_single_bound_attempt_and_routes(self):
        first=self.root/"first"/"shard-1-0.jsonl"
        orig=first.read_bytes()
        self.assertEqual(self.retry(), {"solved":4}); self.retry()
        self.assertEqual(self.visited, [r.id for r in self.plan[:4]])
        self.assertEqual(first.read_bytes(),orig)
        cfg=json.loads((self.root/"retry"/"config.json").read_bytes())
        self.assertEqual(cfg["format"],2)
        self.assertEqual(cfg["first_manifest_sha256"],hashlib.sha256((first.parent/"config.json").read_bytes()).hexdigest())
        dest=self.root/"retry"/first.name
        rows=[json.loads(line) for line in dest.read_bytes().splitlines()]
        self.assertEqual([r["engine"] for r in rows],["special_retry_native.replay_special","global_retry.Engine",
                                                   "local_retry_z3.Engine","full_special.replay_special"])
        self.assertNotIn(b"qqqqqqqqqqqqq",dest.read_bytes())
        with self.assertRaises(ValueError):
            self.retry(9.)
        with self.assertRaises(ValueError):
            self.retry(prov={"version":"changed"})
        rows[1]["engine"]="fast_global_v2.Engine"
        dest.write_bytes(b"".join(map(d.encode,rows)))
        with self.assertRaisesRegex(ValueError,"committed"):
            self.retry()

    def test_incomplete_first_and_source_drift(self):
        with self.assertRaisesRegex(ValueError,"fingerprints"):
            self.retry(frozen={"changed": True})
        first = self.root/"first"/"shard-1-0.jsonl"
        first.write_bytes(first.read_bytes().splitlines(keepends=True)[0])
        with self.assertRaisesRegex(ValueError,"incomplete"):
            self.retry()
        self.assertFalse((self.root/"retry").exists())

    def test_torn_retry_after_committed_prefix(self):
        self.retry()
        dest=self.root/"retry"/"shard-1-0.jsonl"
        lines=dest.read_bytes().splitlines(keepends=True)
        dest.write_bytes(b"".join(lines[:2])+lines[2][:20]); self.visited.clear()
        self.retry(); self.assertEqual(self.visited,[r.id for r in self.plan[2:4]])
        self.assertTrue(dest.read_bytes().startswith(b"".join(lines[:2])))

if __name__ == "__main__":
    unittest.main()
