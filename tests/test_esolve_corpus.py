"""Decoder and truth-check harness checks for standalone [E] puzzles."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_esolve_corpus as corpus


class ECorpusTests(unittest.TestCase):
    def test_x_major_payload_and_hidden_clue_reveal(self):
        record = ("[E]3x2-1-10000", "IiqfQq", "")
        name, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((name, w, h, total), (record[0], 3, 2, 1))
        self.assertEqual(truth, {(1, 1)})
        self.assertEqual(grid, [["4", "#", "Q"], ["#", "#", "#"]])
        self.assertEqual(raw_at[(0, 1)], "i")
        self.assertEqual(corpus.reveal_value("i", 0, 1, truth, w, h), "2")
        self.assertEqual(corpus.reveal_value("q", 2, 1, truth, w, h), "Q")

    def test_clue_counts_self_and_four_rays_stopping_at_first_mine(self):
        # The four rays contribute 1, 2, 1 and 1. The diagonal mine is irrelevant.
        truth = {(1, 3), (3, 0), (5, 3), (3, 5), (2, 2)}
        self.assertEqual(corpus.displayed_clue(3, 3, truth, 7, 7), 6)
        # Cells behind a first mine do not affect the clue.
        truth.update({(0, 3), (6, 3), (3, 6)})
        self.assertEqual(corpus.displayed_clue(3, 3, truth, 7, 7), 6)
        self.assertEqual(corpus.displayed_clue(0, 0, set(), 3, 2), 4)
        self.assertEqual(corpus.displayed_clue(0, 0, {(1, 0), (0, 1)}, 3, 2), 1)
        self.assertEqual(corpus.displayed_clue(0, 0, set(), 1, 1), 1)

    def test_multidigit_clues_remain_full_decimal_strings(self):
        record = ("[E]8x8-0-10000", "Ii" + "q" * 62, "")
        _name, w, h, _total, truth, _raw_at, grid = corpus.prepare(record)
        self.assertEqual(grid[0][0], "15")
        self.assertEqual(grid[1][0], "#")
        self.assertEqual(corpus.reveal_value("i", 0, 1, truth, w, h), "15")

    def test_composite_and_malformed_ids_are_rejected(self):
        for name in ("[D][E]2x2-1-10000", "[E]2x2-1-10000[D]", "[E']2x2-1-10000"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "standalone"):
                corpus.prepare((name, "fqqq", ""))
        with self.assertRaisesRegex(ValueError, "payload"):
            corpus.prepare(("[E]2x2-1-10000", "fqq", ""))
        with self.assertRaisesRegex(ValueError, "encoded mines"):
            corpus.prepare(("[E]2x2-2-10000", "fqqq", ""))
        with self.assertRaisesRegex(ValueError, "symbol"):
            corpus.prepare(("[E]2x2-1-10000", "fxqq", ""))
        with self.assertRaisesRegex(ValueError, "three-field"):
            corpus.prepare(("[E]2x2-1-10000", "fqqq"))

    def test_loader_selects_only_exact_standalone_e_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "puzzles.txt"
            names = ("[E]2x2-1-10000", "[D][E]2x2-1-10000",
                     "[E]2x2-1-10000[D]", "[E']2x2-1-10000")
            path.write_text("".join(f"{name}\tfqqq\t\n" for name in names),
                            encoding="utf-8")
            self.assertEqual([row[0] for row in corpus.load_records(path)], [names[0]])
            path.write_text("[E]2x2-1-10000\tfqqq\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "three fields"):
                corpus.load_records(path)

    def test_simulation_detects_unsafe_solver_actions(self):
        record = ("[E]2x1-1-10000", "fI", "")
        with patch.object(corpus.esolve, "solve_detailed",
                          return_value=(set(), {(0, 0)}, "complete")):
            status, calls, timed_out, detail = corpus.solve_record(record, 6, 64)
        self.assertEqual((status, calls, timed_out), ("unsafe", 1, False))
        self.assertEqual(detail["wrong_safes"], [(0, 0)])
        with patch.object(corpus.esolve, "solve_detailed",
                          return_value=({(1, 0)}, set(), "complete")):
            status, calls, timed_out, detail = corpus.solve_record(
                ("[E]2x1-0-10000", "Iq", ""), 6, 64)
        self.assertEqual(status, "unsafe")
        self.assertEqual(detail["wrong_mines"], [(1, 0)])

    def test_simulation_rejects_actions_on_already_known_cells(self):
        with patch.object(corpus.esolve, "solve_detailed",
                          return_value=(set(), {(1, 0)}, "complete")):
            status, calls, timed_out, detail = corpus.solve_record(
                ("[E]2x1-1-10000", "fI", ""), 6, 64)
        self.assertEqual((status, calls, timed_out), ("invalid-actions", 1, False))
        self.assertEqual(detail["invalid_cells"], [(1, 0)])

    def test_simulation_propagates_timeout_and_finishes_truthfully(self):
        record = ("[E]2x1-1-10000", "fI", "")
        with patch.object(corpus.esolve, "solve_detailed",
                          return_value=(set(), set(), "timeout")):
            self.assertEqual(corpus.solve_record(record, 6, 64),
                             ("timeout", 1, True, None))
        self.assertEqual(corpus.solve_record(record, 6, 64), ("solved", 1, False, None))
        self.assertEqual(corpus.solve_record(
            ("[E]8x8-0-10000", "Ii" + "q" * 62, ""), 6, 64),
            ("solved", 1, False, None))


if __name__ == "__main__":
    unittest.main()
