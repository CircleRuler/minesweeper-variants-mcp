"""Offline, synthetic ledgers in temporary directories; no official run is started."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_full as d

class LedgerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.plan = [d.Record(f"synthetic-{i}", ("A", "X"), 5, 1, "F"+"a"*24, str(i)*64) for i in range(4)]
        self.seen = []
        self.outcomes = ["timeout", "solved", "stalled", "raise"]

    def run_board(self, r, budget, board_budget):
        self.seen.append(r.id)
        outcome = self.outcomes[self.plan.index(r)]
        if outcome == "raise":
            raise RuntimeError("PRIVATE_TEXT")
        return dict(id=r.id, pair=list(r.pair), size=r.size, status=outcome, flags=0,
                    reveals=24 if outcome == "solved" else 0, calls=1, private="PRIVATE_TEXT")

    def call(self, retry=False, budget=2.0, optimized=False, prov="one", shards=1):
        return d.execute(self.plan, 0, shards, self.home, budget, 12.0, retry, optimized,
                         self.run_board, {"version":prov})

    def path(self, phase="first"):
        return self.home / phase / "shard-1-0.jsonl"

    def test_failure_persistence_privacy_and_idempotence(self):
        self.assertEqual(self.call(), dict(timeout=1, solved=1, stalled=1, **{"engine-error":1}))
        data = self.path().read_bytes()
        self.assertNotIn(b"PRIVATE", data)
        self.assertNotIn(b"aaaaaaaaaaaa", data)
        rows = [json.loads(l) for l in data.splitlines()]
        self.assertEqual([r["id"] for r in rows], self.seen)
        self.assertEqual(set(rows[0]), set("id pair size total status flags reveals calls seconds budget board_budget record_sha256 engine".split()))
        self.call()
        self.assertEqual(data, self.path().read_bytes())
        self.assertEqual(len(self.seen), len(self.plan))

    def test_torn_tail_is_replayed_but_committed_corruption_rejected(self):
        self.call()
        content = self.path().read_bytes().splitlines(keepends=True)
        self.path().write_bytes(b"".join(content[:2]) + content[2][:18])
        self.seen.clear(); self.call()
        self.assertEqual(self.seen, [r.id for r in self.plan[2:]])
        self.assertEqual(self.path().read_bytes().splitlines(keepends=True)[:2], content[:2])
        for bad in (b"{}\n", b"not-json\n", content[0], content[2].replace(b"stalled", b"unknown")):
            corrupt = b"".join(content[:2]) + bad
            self.path().write_bytes(corrupt)
            with self.assertRaises(ValueError):
                self.call()
            self.assertEqual(self.path().read_bytes(), corrupt)

    def test_phase_pins_budget_engine_source_and_partition(self):
        self.call()
        for kwargs in (dict(budget=3.0), dict(optimized=True), dict(prov="two"), dict(shards=2)):
            with self.assertRaisesRegex(ValueError, "configuration mismatch"):
                self.call(**kwargs)

    def test_only_retry_stalled_timeout_after_complete_first(self):
        self.call()
        data = self.path().read_bytes()
        self.path().write_bytes(data.rsplit(b"\n", 2)[0]+b"\n")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.call(retry=True)
        self.path().write_bytes(data)
        self.seen.clear(); self.outcomes = ["solved"]*4
        self.assertEqual(self.call(retry=True, optimized=True, budget=5.0, prov="two"), {"solved": 2})
        self.assertEqual(self.seen, [self.plan[0].id, self.plan[2].id])
        self.call(retry=True, optimized=True, budget=5.0, prov="two")
        self.assertEqual(len(self.seen), 2)
        self.assertEqual(self.path().read_bytes(), data)

    def test_unmanaged_ledger_never_adopted(self):
        self.path().parent.mkdir(); self.path().write_bytes(b"old\n")
        with self.assertRaisesRegex(ValueError,"unmanaged"):
            self.call()
        self.assertEqual(self.path().read_bytes(), b"old\n")

    def test_lock_prevents_concurrent_writer_and_releases_on_exit(self):
        path = self.home / "shard.lock"
        cmd = [sys.executable, "-B", "-c",
               "import sys,pathlib; sys.path.insert(0,sys.argv[1]); import run_full as d; "
               "ctx=d.locked(pathlib.Path(sys.argv[2])); ctx.__enter__(); print(1,flush=True); input()",
               str(d.HERE), str(path)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
            try:
                self.assertEqual(p.stdout.readline().strip(), "1")
                with self.assertRaisesRegex(RuntimeError, "locked"):
                    with d.locked(path):
                        self.fail("concurrent owner")
            finally:
                p.kill(); p.wait()
        with d.locked(path):
            pass

    def test_fail_closed_on_bad_success_and_extra_result_content(self):
        cfg = dict(optimized=False,budget=2.0,board_budget=12.0)
        r = self.plan[1]
        for changes, expected in [(dict(status="PRIVATE"),"engine-error"), (dict(id="wrong"),"engine-error"),
                                  (dict(reveals=0),"accounting-error")]:
            row=d.result(r,cfg,lambda *args: {**self.run_board(*args),**changes})
            self.assertEqual(row["status"],expected)
            self.assertNotIn("PRIVATE", str(row))

class InventoryTest(unittest.TestCase):
    @unittest.skipUnless(d.survey.CORPUS.exists(), "local MV1 corpus not installed")
    def test_real_shards_are_disjoint_complete_and_balanced(self):
        parts = [d.inventory(i, 3) for i in range(3)]
        self.assertEqual([len(p) for p in parts], [39366]*3)
        self.assertEqual(len({r.id for p in parts for r in p}), 118098)
        self.assertEqual(len({r.pair for p in parts for r in p}), 150)
        self.assertFalse({r.pair for p in parts for r in p} & d.SKIP)
        self.assertEqual(d.inventory(1,118098)[0], parts[1][0])

    def test_referee_engine_boundary(self):
        class Probe:
            def __init__(inner, pair, w, total, budget):
                self.assertEqual((pair,w,total,budget), (("A","X"),5,0,2.0))
                inner.unknown = {(i,j) for i in range(w) for j in range(w)}
            def expose(inner, p, kind, token=None):
                self.assertEqual((kind,token), ("safe",None)); inner.unknown.remove(p)
            def step(inner, deadline):
                return "move", set(), inner.unknown.copy()
        # Synthetic private ID/payload never enter the public solver. Judge verifies all 24 moves.
        with patch("layout_local.valid",return_value=True):
            row = d.survey.replay(("A","X"),5,("PRIVATE","Q"+"q"*24,0),2.0,12.0,engine_class=Probe)
        self.assertEqual((row["status"],row["reveals"],row["calls"]),("solved",24,1))

if __name__ == "__main__":
    unittest.main()
