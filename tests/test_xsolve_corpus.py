"""Corpus decoder checks for standalone [X] puzzles."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_xsolve_corpus as corpus


class XCorpusTests(unittest.TestCase):
    def test_x_major_payload_decode_and_visible_cross_clue(self):
        record = ("[X]3x2-1-10000", "zfzzqZ", "")
        name, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((name, w, h, total), (record[0], 3, 2, 1))
        self.assertEqual(truth, {(0, 1)})
        self.assertEqual(grid, [["#", "#", "#"], ["#", "#", "1"]])
        self.assertEqual(raw_at[(2, 1)], "Z")

    def test_cross_clue_counts_only_center_and_orthogonal_rays_to_distance_two(self):
        truth = {(0, 1), (2, 0), (1, 2), (3, 1)}
        self.assertEqual(corpus.displayed_clue(1, 1, truth, 4, 3), 3)
        self.assertEqual(corpus.reveal_value("z", 1, 1, truth, 4, 3), "3")

    def test_composite_and_x_prime_ids_are_rejected(self):
        for name in ("[D][X]2x2-1-10000", "[X']2x2-1-10000", "[X]2x2-1-10000[D]"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "standalone"):
                corpus.prepare((name, "fzzz", ""))

    def test_loader_selects_only_exact_standalone_x_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "puzzles.txt"
            rows = ("[X]2x2-1-10000", "[D][X]2x2-1-10000",
                    "[X']2x2-1-10000", "[X]2x2-1-10000[D]")
            path.write_text("".join(f"{name}\tfzzz\t\n" for name in rows), encoding="utf-8")
            self.assertEqual([row[0] for row in corpus.load_records(path)], [rows[0]])

    def test_simulation_rejects_actions_that_disagree_with_truth(self):
        record = ("[X]2x1-1-10000", "fz", "")
        with patch.object(corpus.xsolve, "solve_detailed",
                          return_value=({(1, 0)}, set(), "complete")):
            status, calls, timed_out, detail = corpus.solve_record(record, 6, 64)
        self.assertEqual((status, calls, timed_out), ("unsafe", 1, False))
        self.assertEqual(detail["wrong_mines"], [(1, 0)])


if __name__ == "__main__":
    unittest.main()
