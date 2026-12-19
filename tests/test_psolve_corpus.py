"""Decoder and truth-check harness checks for standalone [P] puzzles."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_psolve_corpus as corpus


class PCorpusTests(unittest.TestCase):
    def test_x_major_payload_and_hidden_clue_reveal(self):
        record = ("[P]3x2-1-10000", "Sqqfqq", "")
        name, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((name, w, h, total), (record[0], 3, 2, 1))
        self.assertEqual(truth, {(1, 1)})
        self.assertEqual(grid, [["1", "#", "#"], ["#", "#", "#"]])
        self.assertEqual(raw_at[(0, 0)], "S")
        self.assertEqual(corpus.reveal_value("s", 0, 0, truth, w, h), "1")

    def test_ring_group_clue_wraps_and_board_edge_breaks(self):
        self.assertEqual(corpus.displayed_clue(0, 0, {(1, 0), (0, 1)}, 2, 2), 2)
        self.assertEqual(corpus.displayed_clue(1, 1, {(0, 0), (0, 1)}, 3, 3), 1)

    def test_composite_and_malformed_ids_are_rejected(self):
        for name in ("[D][P]2x2-1-10000", "[P]2x2-1-10000[D]", "[P']2x2-1-10000"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "standalone"):
                corpus.prepare((name, "fqqq", ""))

    def test_loader_selects_only_exact_standalone_p_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "puzzles.txt"
            names = ("[P]2x2-1-10000", "[D][P]2x2-1-10000",
                     "[P]2x2-1-10000[D]", "[P']2x2-1-10000")
            path.write_text("".join(f"{name}\tfqqq\t\n" for name in names),
                            encoding="utf-8")
            self.assertEqual([row[0] for row in corpus.load_records(path)], [names[0]])

    def test_simulation_detects_unsafe_solver_actions(self):
        record = ("[P]2x1-1-10000", "fS", "")
        with patch.object(corpus.psolve, "solve_detailed",
                          return_value=(set(), {(0, 0)}, "complete")):
            status, calls, timed_out, detail = corpus.solve_record(record, 6, 64)
        self.assertEqual((status, calls, timed_out), ("unsafe", 1, False))
        self.assertEqual(detail["wrong_safes"], [(0, 0)])


if __name__ == "__main__":
    unittest.main()
