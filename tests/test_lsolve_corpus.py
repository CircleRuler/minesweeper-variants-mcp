"""Regression checks for pure L corpus decoding and independent truth validation."""
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import run_lsolve_corpus as corpus


class LCorpusTests(unittest.TestCase):
    def test_rectangular_x_major_decode_and_initial_visibility(self):
        record = ("[L]4x2-4-test", "fQQffqqF", "")
        _, w, h, total, truth, raw_at, grid = corpus.prepare(record)
        self.assertEqual((w, h, total), (4, 2, 4))
        self.assertEqual(truth, {(0, 0), (1, 1), (2, 0), (3, 1)})
        self.assertEqual(grid, [["#", "Q", "#", "#"], ["Q", "#", "#", "F"]])
        self.assertEqual(raw_at[(3, 1)], "F")

    def test_g_clues_show_one_more_than_actual_neighbor_count(self):
        for raw, total, expected in (("Gqqq", 0, "1"), ("Gfff", 3, "4")):
            with self.subTest(raw=raw):
                _, w, h, _, truth, _, grid = corpus.prepare((f"[L]2x2-{total}-test", raw, ""))
                self.assertEqual(grid[0][0], expected)
                self.assertEqual(corpus.reveal_value("g", 0, 0, truth, w, h), expected)

    def test_l_clues_show_absolute_difference_from_one(self):
        for raw, total, expected in (("Lqqq", 0, "1"), ("Lfqq", 1, "0"), ("Lfff", 3, "2")):
            with self.subTest(raw=raw):
                _, w, h, _, truth, _, grid = corpus.prepare((f"[L]2x2-{total}-test", raw, ""))
                self.assertEqual(grid[0][0], expected)
                self.assertEqual(corpus.reveal_value("l", 0, 0, truth, w, h), expected)

    def test_clues_include_diagonal_mines_and_exclude_distant_mines(self):
        _, _, _, _, _, _, grid = corpus.prepare(("[L]3x3-2-test", "Gqqqfqqqf", ""))
        self.assertEqual(grid[0][0], "2")

    def test_maximum_displayed_number_is_nine(self):
        _, _, _, _, _, _, grid = corpus.prepare(("[L]3x3-8-test", "ffffGffff", ""))
        self.assertEqual(grid[1][1], "9")

    def test_encoded_mine_count_is_checked(self):
        with self.assertRaisesRegex(ValueError, "encoded mines"):
            corpus.prepare(("[L]2x2-2-test", "fqqq", ""))

    def test_unexpected_raw_clue_type_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unexpected standalone"):
            corpus.prepare(("[L]2x2-2-test", "fOoF", ""))

    def test_source_length_is_checked(self):
        with self.assertRaisesRegex(ValueError, "board length"):
            corpus.prepare(("[L]2x2-1-test", "fqf", ""))

    def test_composite_and_other_coloring_ids_are_rejected(self):
        for meta in ("[L\']", "[L][M][@c]", "[L][X]", "[L][@c]", "[X][L]"):
            with self.subTest(meta=meta), self.assertRaisesRegex(ValueError, "standalone"):
                corpus.prepare((f"{meta}2x2-2-test", "fqqf", ""))

    def test_record_loader_includes_only_exact_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "puzzles.txt"
            ids = ["[L]2x2-2-test", "[L\']2x2-2-test", "[L][M][@c]2x2-2-test", "[L][X]2x2-2-test", "[L][@c]2x2-2-test", "[X][L]2x2-2-test"]
            path.write_text("!!CLEARED\n" + "".join(f"{name}\tfqqf\t\n" for name in ids), encoding="utf-8")
            self.assertEqual(corpus.load_records(path), [(ids[0], "fqqf", "")])

    def test_all_deductions_are_checked_against_answer(self):
        record = ("[L]2x1-1-test", "fq", "")
        with patch.object(corpus.lsolve, "solve_detailed", return_value=({(1, 0)}, {(0, 0)}, "complete")):
            status, calls, timed_out, detail = corpus.solve_record(record, 6, 64)
        self.assertEqual((status, calls, timed_out), ("unsafe", 1, False))
        self.assertEqual(detail["wrong_mines"], [(1, 0)])
        self.assertEqual(detail["wrong_safes"], [(0, 0)])

    def test_known_or_outside_cells_are_rejected(self):
        record = ("[L]2x1-1-test", "fQ", "")
        for cell in ((1, 0), (8, 8)):
            with self.subTest(cell=cell), patch.object(corpus.lsolve, "solve_detailed", return_value=({cell}, set(), "complete")):
                status, _, _, detail = corpus.solve_record(record, 6, 64)
            self.assertEqual(status, "invalid-actions")
            self.assertEqual(detail["invalid_cells"], [cell])

    def test_simulation_reveals_l_clues_without_answer_leakage(self):
        record = ("[L]3x3-8-test", "fffflffff", "")
        calls = []
        def deductions(grid, w, h, total, **kwargs):
            calls.append([list(row) for row in grid])
            if len(calls) == 1:
                self.assertEqual(grid, [["#"] * 3 for _ in range(3)])
                return set(), {(1, 1)}, "complete"
            self.assertEqual(grid[1][1], "7")
            mines = {(x, y) for y in range(3) for x in range(3) if (x, y) != (1, 1)}
            return mines, set(), "complete"
        with patch.object(corpus.lsolve, "solve_detailed", side_effect=deductions):
            self.assertEqual(corpus.solve_record(record, 6, 64), ("solved", 2, False, None))
        self.assertEqual(len(calls), 2)



if __name__ == "__main__":
    unittest.main()
