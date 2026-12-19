"""Decoder and truth-check harness checks for standalone [T] puzzles."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_tsolve_corpus as corpus


class TCorpusTests(unittest.TestCase):
    def test_x_major_payload_and_hidden_reveal(self):
        record = ("[T]3x2-1-10000", "Ooqfqq", "")
        name, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((name, w, h, total), (record[0], 3, 2, 1))
        self.assertEqual(truth, {(1, 1)})
        self.assertEqual(grid, [["1", "#", "#"], ["#", "#", "#"]])
        self.assertEqual(raw_at[(1, 1)], "f")
        self.assertEqual(corpus.reveal("o", 0, 1, truth, w, h), "1")
        self.assertEqual(corpus.reveal("q", 2, 1, truth, w, h), "Q")

    def test_no_three_rule_validation(self):
        with self.assertRaisesRegex(ValueError, "invalid encoded truth"):
            corpus.prepare(("[T]3x1-3-10000", "fff", ""))

    def test_loader_selects_only_exact_standalone_t_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "puzzles.txt"
            names = ("[T]2x2-1-10000", "[D][T]2x2-1-10000",
                     "[T]2x2-1-10000[D]", "[T']2x2-1-10000")
            path.write_text("".join(f"{name}\tfqqq\t\n" for name in names),
                            encoding="utf-8")
            self.assertEqual([row[0] for row in corpus.load_records(path)], [names[0]])

    def test_only_forced_cells_returned_across_multiple_models(self):
        # With three mines in four cells, only 1101 and 1011 are legal.
        m, s = corpus.tsolve.solve([list("####")], 4, 1, 3)
        self.assertEqual((m, s), ({(0, 0), (3, 0)}, set()))

    def test_reuse_requires_success_and_matching_payload(self):
        import json
        rec = ("[T]2x1-1-10000", "fO", "")
        row = dict(puzzle_id=rec[0], outcome="solved", calls=1,
                   record_sha256=corpus.record_hash(rec))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ledger"
            for change in ({"outcome": "timeout"}, {"record_sha256": "old"}, {}):
                p.write_text(json.dumps({**row, **change}) + "\n", encoding="utf-8")
                self.assertEqual(bool(corpus.verified_entries([p], [rec])), not change)

    def test_exception_does_not_skip_following_record(self):
        import contextlib
        import io
        import json
        records = [(f"[T]2x1-1-{i}", "fO", "") for i in (10000, 10001)]
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "results.jsonl"
            with (patch.object(sys, "argv", ["runner", "--jsonl", str(target)]),
                  patch.object(corpus, "load_records", return_value=records),
                  patch.object(corpus, "solve_record", side_effect=[ValueError("bad"),
                                                                    ("solved", 1, None)]),
                  contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit)):
                corpus.main()
            entries = list(map(json.loads, target.read_text().splitlines()))
        self.assertEqual([e["outcome"] for e in entries], ["error", "solved"])

    def test_simulation_detects_unsafe_solver_action(self):
        record = ("[T]2x1-1-10000", "fO", "")
        with patch.object(corpus.tsolve, "solve",
                          return_value=(set(), {(0, 0)})):
            status, calls, detail = corpus.solve_record(record)
        self.assertEqual((status, calls), ("unsafe", 1))
        self.assertEqual(detail["wrong_safes"], [(0, 0)])


if __name__ == "__main__":
    unittest.main()
