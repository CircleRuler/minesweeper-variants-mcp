"""Regression checks for standalone [C] corpus decoding."""
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_csolve_corpus as corpus


class CSolveCorpusTests(unittest.TestCase):
    def test_prepare_rejects_composite_ids(self):
        with self.assertRaises(ValueError):
            corpus.prepare(("[C][T]2x2-1-test", "fOqq", ""))

    def test_clue_and_truth_decode_x_major_payload(self):
        # 2x2 with a single mine at (0, 0), clue at (1, 1).
        record = ("[C]2x2-1-10000", "FqQO", "")
        name, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((name, w, h, total), ("[C]2x2-1-10000", 2, 2, 1))
        self.assertEqual(truth, {(0, 0)})
        self.assertEqual(grid, [["F", "Q"], ["#", "1"]])
        self.assertEqual(raw_at[(0, 0)], "F")

    def test_connectivity_reference(self):
        self.assertTrue(corpus.connected8_bounded({(0, 0), (1, 1)}, 2, 2))
        self.assertFalse(corpus.connected8_bounded({(0, 0), (2, 2)}, 3, 3))


if __name__ == "__main__":
    unittest.main()
