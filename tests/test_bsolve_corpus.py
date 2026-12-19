"""Regression checks for B corpus decoding and independent truth validation."""
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_bsolve_corpus as corpus


class BCorpusTests(unittest.TestCase):
    def test_rectangular_x_major_decode_and_initial_visibility(self):
        record = ("[B]4x2-4-test", "fQQffqqF", "")
        name, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((w, h, total), (4, 2, 4))
        self.assertEqual(truth, {(0, 0), (1, 1), (2, 0), (3, 1)})
        self.assertEqual(grid, [["#", "Q", "#", "#"], ["Q", "#", "#", "F"]])
        self.assertEqual(raw_at[(3, 1)], "F")

    def test_numeric_clues_count_eight_neighbors(self):
        _, w, h, _, truth, _, grid = corpus.prepare(("[B]3x3-3-test", "foOofOoof", ""))
        self.assertEqual(grid[2][0], "1")
        self.assertEqual(grid[2][1], "2")
        self.assertEqual(corpus.reveal_value("o", 1, 0, truth, w, h), "2")
        self.assertEqual(corpus.reveal_value("q", 0, 1, truth, w, h), "Q")

    def test_unbalanced_rows_are_rejected_even_when_columns_balance(self):
        with self.assertRaisesRegex(ValueError, "balanced rule"):
            corpus.prepare(("[B]2x2-2-test", "fqfq", ""))

    def test_unbalanced_columns_are_rejected_even_when_rows_balance(self):
        with self.assertRaisesRegex(ValueError, "balanced rule"):
            corpus.prepare(("[B]2x2-2-test", "ffqq", ""))

    def test_encoded_mine_count_is_checked(self):
        with self.assertRaisesRegex(ValueError, "encoded mines"):
            corpus.prepare(("[B]2x2-2-test", "fqqq", ""))

    def test_unexpected_raw_clue_type_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unexpected standalone"):
            corpus.prepare(("[B]2x2-2-test", "fBbF", ""))

    def test_composite_ids_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "standalone"):
            corpus.prepare(("[B][M]2x2-2-test", "fqqf", ""))

    def test_record_loader_excludes_composites_and_other_variants(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "puzzles.txt"
            path.write_text("!!CLEARED\n[B]2x2-2-test\tfqqf\t\n[B][M]2x2-2-test\tfqqf\t\n[D]2x2-2-test\tffqq\t\n", encoding="utf-8")
            self.assertEqual(corpus.load_records(path), [("[B]2x2-2-test", "fqqf", "")])


if __name__ == "__main__":
    unittest.main()
