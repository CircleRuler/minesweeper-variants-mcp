"""Independent answer decoding and safety checks for the [S] corpus runner."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_ssolve_corpus as corpus


class SnakeCorpusTests(unittest.TestCase):
    def test_x_major_decode_and_ordinary_clue(self):
        record = ("[S]3x2-2-10000", "FFOoqo", "")
        name, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((name, w, h, total), (record[0], 3, 2, 2))
        self.assertEqual(truth, {(0, 0), (0, 1)})
        self.assertEqual(grid, [["F", "2", "#"], ["F", "#", "#"]])
        self.assertEqual(raw_at[(1, 0)], "O")

    def test_rejects_payload_length_mismatch(self):
        with self.assertRaisesRegex(ValueError, "payload length"):
            corpus.prepare(("[S]3x2-2-10000", "FFOoq", ""))

    def test_rejects_answer_that_is_not_one_simple_path(self):
        # The two encoded mines are diagonal, so they are not a 4-connected snake.
        with self.assertRaisesRegex(ValueError, "simple snake path"):
            corpus.prepare(("[S]2x2-2-10000", "FoqF", ""))

    def test_loader_selects_only_exact_standalone_snake_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "puzzles.txt"
            ids = ("[S]2x2-2-10000", "[S][#][@c]2x2-2-10000",
                   "[D][S]2x2-2-10000", "[S]2x2-2-10000[D]")
            path.write_text("".join(f"{name}\tFFOO\t\n" for name in ids),
                            encoding="utf-8")
            self.assertEqual([row[0] for row in corpus.load_records(path)], [ids[0]])

    def test_simulation_rejects_a_mine_deduction_on_a_safe_cell(self):
        record = ("[S]3x2-2-10000", "FFOoqo", "")
        with patch.object(corpus.ssolve, "solve_detailed",
                          return_value=({(1, 1)}, set(), "complete")):
            status, calls, detail = corpus.solve_record(record, 1.0, 64)
        self.assertEqual((status, calls), ("unsafe", 1))
        self.assertEqual(detail["wrong_mines"], [(1, 1)])


    def test_failure_is_journaled_and_next_id_runs_and_resumes(self):
        import json
        records = [("[S]2x2-2-10000", "ffOo", ""), ("[S]2x2-2-10001", "ffoO", "")]
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "journal.jsonl"
            argv = ["runner", "--journal", str(log)]
            with patch.object(sys, "argv", argv), patch.object(corpus, "load_records", return_value=records):
                with patch.object(corpus, "solve_record", side_effect=[ValueError("bad"), ("solved",1,None)]):
                    self.assertEqual(corpus.main(), 1)
                # A killed append must not contaminate the preceding verified row.
                with log.open("ab") as fp:
                    fp.write(b'{"puzzle')
                with patch.object(corpus, "solve_record", return_value=("solved",2,None)) as solve:
                    self.assertEqual(corpus.main(), 0)
                    self.assertEqual(solve.call_count, 1)
                    self.assertEqual(solve.call_args.args[0], records[0])
            rows = [json.loads(s) for s in log.read_text().splitlines()]
            self.assertEqual([r["outcome"] for r in rows], ["error", "solved", "solved"])

if __name__ == "__main__":
    unittest.main()
