"""Corpus decoder and answer checks for standalone [N][@c] puzzles."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_nsolve_corpus as corpus


class NCorpusTests(unittest.TestCase):
    def test_x_major_decode_raw_symbols_and_visible_start(self):
        record = ("[N][@c]4x2-3-sample", "fQfnnqfN", "")
        _name, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((w, h, total), (4, 2, 3))
        self.assertEqual(truth, {(0, 0), (1, 0), (3, 0)})
        self.assertEqual(grid, [["#", "#", "#", "#"], ["Q", "#", "#", "1"]])
        self.assertEqual(raw_at[(3, 1)], "N")

    def test_n_clue_is_absolute_difference_of_checkerboard_mines(self):
        self.assertEqual(corpus.displayed_clue(0, 0, {(1, 0)}, 2, 2), 1)
        self.assertEqual(corpus.displayed_clue(0, 0, {(1, 0), (0, 1)}, 2, 2), 2)
        self.assertEqual(corpus.displayed_clue(0, 0, {(1, 0), (0, 1), (1, 1)}, 2, 2), 1)
        self.assertEqual(corpus.reveal_value("n", 0, 0, {(1, 0)}, 2, 2), "1")

    def test_composite_metadata_is_rejected(self):
        for name in ("[N][X][@c]2x2-2-sample", "[N]2x2-2-sample", "[X][N][@c]2x2-2-sample"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "standalone"):
                corpus.prepare((name, "ffnn", ""))

    def test_loader_selects_only_exact_standalone_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "puzzles.txt"
            rows = ["[N][@c]2x2-2-10000", "[N][X][@c]2x2-2-b", "[N]2x2-2-c",
                    "[X][N][@c]2x2-2-d", "[N][@c]2x2-2-10000[X]"]
            path.write_text("".join(f"{name}\tffnn\t\n" for name in rows), encoding="utf-8")
            self.assertEqual([row[0] for row in corpus.load_records(path)], [rows[0]])

    def test_simulation_rejects_solver_actions_that_disagree_with_truth(self):
        record = ("[N][@c]2x1-1-sample", "fn", "")
        with patch.object(corpus.nsolve, "solve_detailed", return_value=({(1, 0)}, set(), "complete")):
            status, calls, timed_out, detail = corpus.solve_record(record, 6, 64)
        self.assertEqual((status, calls, timed_out), ("unsafe", 1, False))
        self.assertEqual(detail["wrong_mines"], [(1, 0)])


if __name__ == "__main__":
    unittest.main()
