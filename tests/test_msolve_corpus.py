"""Regression checks for pure M corpus decoding and independent truth validation."""
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_msolve_corpus as corpus


class MCorpusTests(unittest.TestCase):
    def test_rectangular_x_major_decode_and_initial_visibility(self):
        record = ("[M][@c]4x2-4-test", "fQQffqqF", "")
        _, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((w, h, total), (4, 2, 4))
        self.assertEqual(truth, {(0, 0), (1, 1), (2, 0), (3, 1)})
        self.assertEqual(grid, [["#", "Q", "#", "#"], ["Q", "#", "#", "F"]])
        self.assertEqual(raw_at[(3, 1)], "F")

    def test_weights_belong_to_mines_not_to_clue_cells(self):
        _, w, h, _, truth, _, grid = corpus.prepare(("[M][@c]2x2-3-test", "Mfff", ""))
        self.assertEqual(grid[0][0], "5")
        self.assertEqual(corpus.reveal_value("m", 0, 0, truth, w, h), "5")
        self.assertEqual(corpus.reveal_value("q", 0, 0, truth, w, h), "Q")

    def test_clues_include_diagonal_mines(self):
        _, _, _, _, _, _, grid = corpus.prepare(("[M][@c]2x2-1-test", "Mqqf", ""))
        self.assertEqual(grid[0][0], "1")

    def test_multiple_digit_clues_are_single_grid_cells(self):
        examples = (("qfffMfffq", 6, "10"), ("qfffMffff", 7, "11"), ("ffffMffff", 8, "12"))
        for raw, total, expected in examples:
            with self.subTest(expected=expected):
                _, _, _, _, _, _, grid = corpus.prepare((f"[M][@c]3x3-{total}-test", raw, ""))
                self.assertEqual(grid[1][1], expected)
                self.assertEqual(len(grid[1]), 3)

    def test_encoded_mine_count_is_checked(self):
        with self.assertRaisesRegex(ValueError, "encoded mines"):
            corpus.prepare(("[M][@c]2x2-2-test", "fqqq", ""))

    def test_unexpected_raw_clue_type_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unexpected standalone"):
            corpus.prepare(("[M][@c]2x2-2-test", "fOoF", ""))

    def test_source_length_is_checked(self):
        with self.assertRaisesRegex(ValueError, "board length"):
            corpus.prepare(("[M][@c]2x2-1-test", "fqf", ""))

    def test_composite_and_other_coloring_ids_are_rejected(self):
        for meta in ("[M]", "[M][@s]", "[M][X][@c]", "[M][@c][P]", "[X][M][@c]"):
            with self.subTest(meta=meta), self.assertRaisesRegex(ValueError, "standalone"):
                corpus.prepare((f"{meta}2x2-2-test", "fqqf", ""))

    def test_record_loader_includes_only_exact_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "puzzles.txt"
            ids = ["[M][@c]2x2-2-test", "[M]2x2-2-test", "[M][@s]2x2-2-test", "[M][X][@c]2x2-2-test", "[M][@c][P]2x2-2-test", "[X][M][@c]2x2-2-test"]
            path.write_text("!!CLEARED\n" + "".join(f"{name}\tfqqf\t\n" for name in ids), encoding="utf-8")
            self.assertEqual(corpus.load_records(path), [(ids[0], "fqqf", "")])

    def test_all_deductions_are_checked_against_answer(self):
        record = ("[M][@c]2x1-1-test", "fq", "")
        with patch.object(corpus.msolve, "solve_detailed", return_value=({(1, 0)}, {(0, 0)}, "complete")):
            status, calls, timed_out, detail = corpus.solve_record(record, 6, 64)
        self.assertEqual((status, calls, timed_out), ("unsafe", 1, False))
        self.assertEqual(detail["wrong_mines"], [(1, 0)])
        self.assertEqual(detail["wrong_safes"], [(0, 0)])

    def test_known_or_outside_cells_are_rejected(self):
        record = ("[M][@c]2x1-1-test", "fQ", "")
        for cell in ((1, 0), (8, 8)):
            with self.subTest(cell=cell), patch.object(corpus.msolve, "solve_detailed", return_value=({cell}, set(), "complete")):
                status, _, _, detail = corpus.solve_record(record, 6, 64)
            self.assertEqual(status, "invalid-actions")
            self.assertEqual(detail["invalid_cells"], [cell])

    def test_simulation_reveals_weighted_clues_without_answer_leakage(self):
        record = ("[M][@c]3x3-8-test", "ffffmffff", "")
        calls = []
        def deductions(grid, w, h, total, **kwargs):
            calls.append([list(row) for row in grid])
            if len(calls) == 1:
                self.assertEqual(grid, [["#"] * 3 for _ in range(3)])
                return set(), {(1, 1)}, "complete"
            self.assertEqual(grid[1][1], "12")
            mines = {(x, y) for y in range(3) for x in range(3) if (x, y) != (1, 1)}
            return mines, set(), "complete"
        with patch.object(corpus.msolve, "solve_detailed", side_effect=deductions):
            self.assertEqual(corpus.solve_record(record, 6, 64), ("solved", 2, False, None))
        self.assertEqual(len(calls), 2)



if __name__ == "__main__":
    unittest.main()
