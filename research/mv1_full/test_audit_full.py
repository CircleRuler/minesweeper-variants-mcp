"""Offline negative tests. All synthetic attempts live in temporary directories only."""
import csv
import hashlib
import io
import json
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit_full as audit


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        for stage in ("first", "retry"):
            (self.base / stage).mkdir()
        self.out = self.base / "report"
        src = {"research/mv1_survey/" + x + ".py": "0"*64 for x in
               ("survey", "clues", "special", "layout_local", "layout_global", "retry_cuts")}
        src["research/mv1_full/run_full.py"] = "0" * 64
        self.cfg = dict(format=1, corpus=audit.CORPUS_SHA, partition="target-source-order-modulo-v1",
                        shards=1, budget=1.0, board_budget=2.0, optimized=False,
                        provenance=dict(sources=src, python="test", z3="test"))
        h = self.manifest("first", self.cfg)
        self.retry_cfg = dict(self.cfg, first_manifest_sha256=h)
        self.manifest("retry", self.retry_cfg)
        self.ids = {k: audit.Spec(("A", "M"), 5, 5, 4, 11, "a" * 64) for k in ("p", "q")}

    def manifest(self, stage, cfg):
        raw = (json.dumps(cfg, sort_keys=True, separators=(",", ":"))+"\n").encode()
        (self.base / stage / "config.json").write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def row(self, **changes):
        data = dict(id="p", pair=["A", "M"], size=5, total=5, flags=4, reveals=11,
                    calls=2, status="solved", budget=1.0, board_budget=2.0, seconds=0.3,
                    record_sha256="a" * 64, engine="survey.PublicSolver")
        return dict(data, **changes)

    def log(self, stage, *rows, name="shard-1-0.jsonl"):
        (self.base / stage / name).write_text("".join(json.dumps(row)+"\n" for row in rows), encoding="utf8")

    def scan(self):
        return audit.read_ledgers(self.base, self.ids)

    def invoke(self, partial=False):
        args = ["--ledgers", str(self.base), "--output", str(self.out)]
        with patch.object(audit, "inventory", return_value=self.ids), patch.object(audit, "verify_current_sources", return_value={}), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return audit.main(args + (["--partial"] if partial else []))

    def test_pinned_raw_inventory_and_independent_row_crosscheck(self):
        ids = audit.inventory()
        self.assertEqual(len(ids), 118098)
        counts = audit.Counter(spec.pair for spec in ids.values())
        self.assertEqual(len(counts), 150)
        self.assertFalse(set(counts) & audit.EXCLUDED)
        self.assertGreater(len(set(counts.values())), 1)
        with audit.CORPUS.open("rb") as source:
            for line in source:
                cols = line.rstrip(b"\r\n").split(b"\t")
                key = cols[0].decode("utf8")
                if key in ids:
                    spec = ids[key]
                    self.assertEqual(spec.digest, hashlib.sha256(b"\t".join(cols)).hexdigest())
                    self.assertEqual((spec.flags, spec.reveals), (cols[1].count(b"f"), sum(
                        v.islower() and v != "f" for v in cols[1].decode("ascii"))))
                    break
            else:
                self.fail("no target record")

    def test_wrong_raw_hash_refused(self):
        wrong = self.base / "tiny.txt"
        wrong.write_bytes(b"header\r\n")
        with self.assertRaisesRegex(audit.Error, "raw source SHA"):
            audit.inventory(wrong)

    def test_ledger_bounds_types_ranges_and_digest(self):
        cases = [dict(id="unknown"), dict(pair=["M", "A"]), dict(pair="AM"), dict(total=True),
                 dict(size=6), dict(total=4), dict(record_sha256="b"*64), dict(status="ok"),
                 dict(status=["solved"]), dict(flags=-1), dict(flags=4.0), dict(reveals=10),
                 dict(flags=3, reveals=12), dict(status="timeout", flags=5), dict(calls=0),
                 dict(calls=16), dict(seconds=float("inf")), dict(seconds=-0.01), dict(seconds=True),
                 dict(budget=0), dict(board_budget=float("nan")), dict(engine=" "), dict(engine=None)]
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(audit.Error):
                audit.parse_run(self.row(**changes), self.ids)
        for k in self.row():
            row = self.row()
            del row[k]
            with self.subTest(missing=k), self.assertRaises(audit.Error):
                audit.parse_run(row, self.ids)

    def test_duplicate_initial(self):
        self.log("first", self.row(), self.row())
        with self.assertRaisesRegex(audit.Error, "duplicate attempt"):
            self.scan()

    def test_duplicate_or_disallowed_retry(self):
        self.log("retry", self.row())
        for first_status in [None, "solved", *sorted(audit.HARD)]:
            if first_status is not None:
                self.log("first", self.row(status=first_status), self.row(id="q"))
            with self.subTest(first_status=first_status), self.assertRaises(audit.Error):
                self.scan()
        self.log("first", self.row(status="timeout"), self.row(id="q"))
        self.log("retry", self.row(), self.row())
        with self.assertRaisesRegex(audit.Error, "duplicate attempt"):
            self.scan()

    def test_partial_distinguishes_missing_from_failure_and_preserves_failed_first(self):
        self.log("first", self.row(status="stalled", flags=1, reveals=0, calls=2))
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.invoke(partial=True), 0)
        def report():
            return json.loads((self.out / "summary.json").read_text(encoding="utf8"))
        a = report()
        self.assertFalse(a["passed"])
        self.assertEqual((a["not_run"], a["failed"], a["solved"]), (1, 1, 0))
        self.log("retry", self.row())
        self.log("first", self.row(status="stalled", flags=1, reveals=0, calls=2), self.row(id="q"))
        self.assertEqual(self.invoke(), 0)
        a = report()
        self.assertTrue(a["passed"])
        self.assertEqual(a["statuses"]["first"], {"stalled": 1, "solved": 1})
        self.assertEqual(a["statuses"]["retry"], {"solved": 1})
        self.assertEqual(a["actions"]["final"]["flags"], 8)  # not double-counted
        with (self.out / "matrix.csv").open(encoding="utf-8-sig", newline="") as fp:
            rows = list(csv.DictReader(fp))
            self.assertEqual([int(rows[0][k]) for k in ("5×5初考", "5×5初考通过", "5×5复考通过",
                                                       "5×5已跑未过", "5×5尚未跑")], [2,1,1,0,0])

    def test_unsafe_on_retry_never_passes(self):
        self.log("first", self.row(status="timeout"), self.row(id="q"))
        self.log("retry", self.row(status="unsafe"))
        self.assertEqual(self.invoke(), 1)
        a = json.loads((self.out / "summary.json").read_text(encoding="utf8"))
        self.assertEqual((a["unsafe_attempts"], a["hard_failures"], a["not_run"], a["failed"]), (1,1,0,1))
        self.assertTrue(a["coverage_complete"])
        self.assertFalse(a["passed"])

    def test_stage_budget_engine_match_and_missing_or_wrong_config(self):
        for changes in (dict(engine="fast_local.Engine"),dict(budget=1),dict(board_budget=8.0)):
            self.log("first", self.row(**changes))
            with self.subTest(changes=changes), self.assertRaisesRegex(audit.Error, "stage configuration"):
                self.scan()
        self.log("first", self.row())
        self.manifest("first", dict(self.cfg, corpus="f"*64))
        with self.assertRaisesRegex(audit.Error, "configuration"):
            self.scan()
        (self.base / "first" / "config.json").unlink()
        with self.assertRaisesRegex(audit.Error, "missing stage config"):
            self.scan()

    def test_shard_ownership_and_source_order(self):
        self.log("first", self.row(id="q"))
        with self.assertRaisesRegex(audit.Error, "source-order"):
            self.scan()
        self.manifest("first", dict(self.cfg, shards=2))
        with self.assertRaisesRegex(audit.Error, "modulus"):
            self.scan()
        (self.base/"first"/"shard-1-0.jsonl").unlink()
        self.log("first", self.row(), name="shard-2-1.jsonl")
        with self.assertRaisesRegex(audit.Error, "outside expected shard"):
            self.scan()
        self.log("first", self.row(id="q"), name="shard-2-1.jsonl")
        self.assertEqual(self.invoke(partial=True), 0)

    def test_retry_requires_complete_first_shard_and_raw_hash(self):
        self.log("first", self.row(status="timeout"))
        self.log("retry", self.row())
        with self.assertRaisesRegex(audit.Error, "incomplete first shard"):
            self.scan()
        self.log("first", self.row(status="timeout"), self.row(id="q"))
        self.manifest("retry", dict(self.retry_cfg, first_manifest_sha256="0" * 64))
        with self.assertRaisesRegex(audit.Error, "not bound"):
            self.scan()

    def test_committed_tail_and_evidence_hashes(self):
        self.log("first", self.row())
        path = self.base / "first" / "shard-1-0.jsonl"
        raw = path.read_bytes()
        path.write_bytes(raw[:-1])
        with self.assertRaisesRegex(audit.Error, "missing final newline"):
            self.scan()
        path.write_bytes(raw)
        _, _, hashes, configs = self.scan()
        self.assertEqual(set(configs), {"first"})
        for rel, digest in hashes.items():
            self.assertEqual(digest, hashlib.sha256((self.base / rel).read_bytes()).hexdigest())
        self.assertIn("first/shard-1-0.jsonl", hashes)
        self.assertIn("first/config.json", hashes)

    def test_empty_stage_without_config_is_valid_progress(self):
        for stage in ("first", "retry"):
            (self.base/stage/"config.json").unlink()
        self.log("first")
        self.assertEqual(self.invoke(partial=True), 0)
        self.assertEqual(self.invoke(), 1)

    def test_optimized_manifest_requires_both_native_builds(self):
        cfg = dict(self.cfg, optimized=True)
        src = cfg["provenance"]["sources"]
        for name in ("fast_local.py", "full_special.py", "fast_global_v2.py", "fastcore.c",
                     "fastcore.dll", "fast_global_native.c", "fast_global_native.dll",
                     "fast_global_build.ps1", "fastcore_build.ps1"):
            src["research/mv1_full/"+name] = "0"*64
        self.manifest("first", cfg)
        self.log("first", self.row(engine="fast_local.Engine"))
        self.assertEqual(self.invoke(partial=True), 0)
        del src["research/mv1_full/fast_global_build.ps1"]
        self.manifest("first", cfg)
        with self.assertRaisesRegex(audit.Error, "source provenance"):
            self.scan()

    def native_case(self):
        from copy import deepcopy
        first = deepcopy(self.cfg)
        first["optimized"] = True
        for name in ("fast_local.py", "full_special.py", "fast_global_v2.py", "fastcore.c",
                     "fastcore.dll", "fast_global_native.c", "fast_global_native.dll",
                     "fast_global_build.ps1", "fastcore_build.ps1"):
            first["provenance"]["sources"]["research/mv1_full/"+name] = "0"*64
        retry = deepcopy(first)
        retry.update(format=2, first_manifest_sha256=self.manifest("first", first))
        for name in ("retry_native.py", "global_retry.py", "special_retry_native.py", "local_retry_z3.py"):
            retry["provenance"]["sources"]["research/mv1_full/"+name] = "1"*64
        self.manifest("retry", retry)
        self.ids = {k: self.ids[k]._replace(pair=pair) for k, pair in zip(self.ids, [("C", "T"), ("C", "E")])}
        self.log("first", self.row(pair=["C", "T"], status="timeout", engine="full_special.replay_special"),
                 self.row(id="q", pair=["C", "E"], status="stalled", engine="fast_global_v2.Engine"))
        self.log("retry", self.row(pair=["C", "T"], engine="special_retry_native.replay_special"),
                 self.row(id="q", pair=["C", "E"], engine="global_retry.Engine"))
        return first, retry

    def test_native_retry_keeps_first_results_and_accepts_only_its_labels(self):
        self.native_case()
        self.assertEqual(self.invoke(), 0)
        r = json.loads((self.out / "summary.json").read_text(encoding="utf8"))
        self.assertEqual(r["statuses"]["first"], {"timeout": 1, "stalled": 1})
        self.assertEqual(r["statuses"]["retry"], {"solved": 2})
        self.assertEqual(r["stage_configs"]["retry"]["format"], 2)
        for bad in ("global_retry.Engine", "full_special.replay_special"):
            self.log("retry", self.row(pair=["C", "T"], engine=bad))
            with self.subTest(bad=bad), self.assertRaisesRegex(audit.Error, "stage configuration"):
                self.scan()

    def test_new_sources_cannot_be_smuggled_into_first_or_baseline_retry(self):
        first, retry = self.native_case()
        self.manifest("first", dict(first, format=2))
        with self.assertRaisesRegex(audit.Error, "configuration schema"):
            self.scan()
        self.manifest("first", first)
        self.manifest("retry", dict(retry, format=1))
        with self.assertRaisesRegex(audit.Error, "source provenance set"):
            self.scan()

    def test_new_retry_freezes_versions_and_complete_source_set(self):
        from copy import deepcopy
        _, retry = self.native_case()
        for field in ("python", "z3", "freeze", "remove", "extra", "optimized"):
            cfg = deepcopy(retry)
            p = cfg["provenance"]
            if field in ("python", "z3"):
                p[field] += " other"
            elif field == "freeze":
                p["sources"]["research/mv1_full/run_full.py"] = "f"*64
            elif field == "extra":
                p["sources"]["research/mv1_full/unapproved.py"] = "f"*64
            elif field == "optimized":
                cfg[field] = False
            else:
                del p["sources"]["research/mv1_full/global_retry.py"]
            self.manifest("retry", cfg)
            with self.subTest(field=field), self.assertRaises(audit.Error):
                self.scan()

    def test_native_route_whitelist(self):
        for pair in (("C", "D"), ("C", "Q"), ("C", "T"), ("O", "Q"), ("O", "T")):
            self.assertEqual(audit.expected_engine(pair, True, 2), "special_retry_native.replay_special")
        for pair in (("L", "M"), ("M", "N"), ("M", "X"), ("N", "X"), ("U", "W")):
            self.assertEqual(audit.expected_engine(pair, True, 2), "full_special.replay_special")
        for pair in (("C", "E"), ("O", "L"), ("S", "X")):
            self.assertEqual(audit.expected_engine(pair, True, 2), "global_retry.Engine")

        for tag in ("A", "B", "D", "D'", "H", "Q", "T", "T'"):
            self.assertEqual(audit.expected_engine((tag, "E"), True, 2), "local_retry_z3.Engine")

    def test_independent_source_bytes_and_missing_source(self):
        path = self.base / "local_retry_z3.py"
        path.write_bytes(b"immutable source bytes\r\n")
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        configs = {"retry": {"provenance": {"sources": {path.name: sha}}}}
        self.assertEqual(audit.verify_current_sources(configs, self.base), {path.name: sha})
        path.write_bytes(b"changed\n")
        with self.assertRaisesRegex(audit.Error, "source SHA-256 mismatch"):
            audit.verify_current_sources(configs, self.base)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            audit.verify_current_sources(configs, self.base)

    def test_native_requires_local_z3_source_and_matching_label(self):
        _, retry = self.native_case()
        self.ids = {k: self.ids[k]._replace(pair=("T", "M")) for k in self.ids}
        self.log("first", self.row(pair=["T", "M"], status="timeout", engine="fast_local.Engine"),
                 self.row(id="q", pair=["T", "M"], engine="fast_local.Engine"))
        self.log("retry", self.row(pair=["T", "M"], engine="fast_local.Engine"))
        with self.assertRaisesRegex(audit.Error, "stage configuration"):
            self.scan()
        self.log("retry", self.row(pair=["T", "M"], engine="local_retry_z3.Engine"))
        self.assertEqual(self.invoke(), 0)
        del retry["provenance"]["sources"]["research/mv1_full/local_retry_z3.py"]
        self.manifest("retry", retry)
        with self.assertRaisesRegex(audit.Error, "source provenance set"):
            self.scan()

    def test_special_and_regular_engine_labels(self):
        for pair, baseline, fast in (( ("O", "Q"), "special.replay(cuts=True)", "full_special.replay_special"),
                  (("O", "P"), "retry_cuts.CutEngine", "fast_global_v2.Engine"),
                  (("S", "P"), "survey.PublicSolver", "fast_global_v2.Engine"),
                  (("D", "P"), "survey.PublicSolver", "fast_local.Engine")):
            with self.subTest(pair=pair):
                self.assertEqual(audit.expected_engine(pair, False), baseline)
                self.assertEqual(audit.expected_engine(pair, True), fast)

    def test_broken_json_and_duplicate_keys_rejected_even_in_partial(self):
        path = self.base / "first" / "shard-1-0.jsonl"
        for payload in (b"{", b"\n", b"\xff", b"[]", b'{"id":"p","id":"q"}', b'{"x":NaN}'):
            path.write_bytes(payload)
            with self.subTest(payload=payload):
                self.assertEqual(self.invoke(partial=True), 2)
                self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
