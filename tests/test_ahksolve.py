import pathlib
import random
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import ahksolve


class AHKTests(unittest.TestCase):
    @staticmethod
    def brute_force(grid, w, h, total, variant):
        unknown = [(x, y) for y in range(h) for x in range(w) if grid[y][x] == "#"]
        flags = {(x, y) for y in range(h) for x in range(w) if grid[y][x] == "F"}
        models = []
        for bits in range(1 << len(unknown)):
            mines = flags | {cell for i, cell in enumerate(unknown) if bits & (1 << i)}
            if len(mines) != total:
                continue
            if variant == "H" and any((x, y + 1) in mines for x, y in mines):
                continue
            if variant == "A" and any(sorted((abs(a-c), abs(b-d))) == [1, 2]
                                      for a, b in mines for c, d in mines):
                continue
            valid = True
            for y in range(h):
                for x in range(w):
                    value = grid[y][x]
                    if not str(value).isdigit():
                        continue
                    count = sum((nx, ny) in mines for ny in range(h) for nx in range(w)
                                if ((sorted((abs(nx - x), abs(ny - y))) == [1, 2])
                                    if variant == "K" else
                                    (max(abs(nx - x), abs(ny - y)) == 1)))
                    if count != int(value):
                        valid = False
            if valid:
                models.append(mines)
        if not models:
            return set(), set(), False
        forced_mines = set(unknown).intersection(*models)
        possible_mines = set.union(*models)
        return forced_mines, set(unknown) - possible_mines, True

    def test_all_three_match_exhaustive_small_boards(self):
        rng = random.Random(460713)
        for variant in ("A", "H", "K"):
            for case in range(35):
                w, h = (4, 3) if case % 2 else (3, 3)
                truth = set()
                for y in range(h):
                    for x in range(w):
                        knight_conflict = any(sorted((abs(x-a), abs(y-b))) == [1, 2] for a, b in truth)
                        if (rng.random() < 0.35 and (variant != "H" or (x, y - 1) not in truth)
                                and (variant != "A" or not knight_conflict)):
                            truth.add((x, y))
                grid = [["#"] * w for _ in range(h)]
                for y in range(h):
                    for x in range(w):
                        if (x, y) in truth:
                            if rng.random() < 0.12:
                                grid[y][x] = "F"
                        elif rng.random() < 0.4:
                            count = sum((nx, ny) in truth for ny in range(h) for nx in range(w)
                                        if ((sorted((abs(nx - x), abs(ny - y))) == [1, 2])
                                            if variant == "K" else
                                            (max(abs(nx - x), abs(ny - y)) == 1)))
                            grid[y][x] = str(count) if case % 2 else count
                expected_mines, expected_safes, satisfiable = self.brute_force(grid, w, h, len(truth), variant)
                self.assertTrue(satisfiable)
                mines, safes, status = ahksolve.solve_detailed(grid, w, h, len(truth), variant)
                self.assertEqual(mines, expected_mines, (variant, case, grid, status))
                self.assertEqual(safes, expected_safes, (variant, case, grid, status))

    def test_h_checks_first_and_last_clue_rows(self):
        for grid in ([["1", "#"], ["Q", "Q"]],
                     [["Q", "Q"], ["1", "#"]]):
            self.assertEqual(ahksolve.solve(grid, 2, 2, 1, "H"), ({(1, 0) if grid[0][0] == "1" else (1, 1)}, set()))

    def test_variant_names_accept_brackets(self):
        for tag in ("A", "H", "K"):
            sat, _, _ = ahksolve._build_model([["#"]], 1, 1, 0, f"[{tag}]")
            self.assertTrue(sat.ok, tag)

    def test_a_forbids_knight_pair(self):
        grid = [["#"] * 3 for _ in range(2)]
        sat, variables, _ = ahksolve._build_model(grid, 3, 2, 2, "A")
        first = variables[(0, 0)] << 1
        knight = variables[(1, 1)] << 1
        # (0, 0) to (1, 1) is diagonal, so it is allowed.
        self.assertIsNot(sat.solve([first, knight]), False)
        # Verify an actual knight pair on a 3x3 board.
        sat, variables, _ = ahksolve._build_model([["#"] * 3 for _ in range(3)], 3, 3, 2, "A")
        self.assertIs(sat.solve([variables[(0, 0)] << 1, variables[(1, 2)] << 1]), False)

    def test_h_forbids_adjacent_pair_along_encoded_second_axis(self):
        sat, variables, _ = ahksolve._build_model([["#", "#"], ["#", "#"]], 2, 2, 2, "H")
        self.assertIs(sat.solve([variables[(0, 0)] << 1, variables[(0, 1)] << 1]), False)
        sat, variables, _ = ahksolve._build_model([["#", "#"], ["#", "#"]], 2, 2, 2, "H")
        self.assertIsNot(sat.solve([variables[(0, 0)] << 1, variables[(1, 0)] << 1]), False)

    def test_k_clue_counts_knight_cells_only(self):
        grid = [["Q"] * 3 for _ in range(3)]
        grid[0][0] = "1"
        grid[2][1] = "#"  # knight destination
        grid[1][2] = "#"  # knight destination
        grid[2][2] = "#"  # diagonal, not a knight destination
        sat, variables, _ = ahksolve._build_model(grid, 3, 3, 1, "K")
        self.assertIs(sat.solve([variables[(2, 2)] << 1]), False)
        self.assertIsNot(sat.solve([variables[(2, 1)] << 1]), False)

    def test_a_and_h_keep_ordinary_eight_neighbor_clues(self):
        grid = [["1", "#", "Q"], ["Q", "F", "Q"], ["Q", "Q", "Q"]]
        for variant in ("A", "H"):
            mines, safes, status = ahksolve.solve_detailed(grid, 3, 3, 1, variant)
            self.assertEqual(status, "complete")
            self.assertIn((1, 0), safes)
            self.assertFalse(mines)

    def test_deduction_is_only_over_unknown_cells(self):
        mines, safes = ahksolve.solve([["F", "#"]], 2, 1, 1, "H")
        self.assertEqual(mines, set())
        self.assertEqual(safes, {(1, 0)})

    def test_timeout_never_returns_a_proof(self):
        mines, safes, status = ahksolve.solve_detailed([["#", "#"]], 2, 1, 1, "H", budget=0.0)
        self.assertFalse(mines or safes)
        self.assertEqual(status, "timeout")

    def test_inconsistent_position_never_returns_moves(self):
        for tag in ("A", "H", "K"):
            self.assertEqual(ahksolve.solve_detailed([["2", "#"]], 2, 1, 1, tag),
                             (set(), set(), "inconsistent"))

    def test_corpus_continues_after_exception_and_reuses_verified_success(self):
        import contextlib
        import io
        import json
        import tempfile
        from unittest.mock import patch
        import run_ahksolve_corpus as runner
        corpus = ROOT / "game_data" / "mv1" / "puzzle" / "all_puzzles_dedup.txt"
        if not corpus.is_file():
            self.skipTest("game corpus unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            output = pathlib.Path(tmp) / "a.jsonl"
            args = ["corpus", "--variant", "A", "--limit", "2", "--output", str(output)]
            ok = ("solved", 1, False, None)
            with patch.object(sys, "argv", args), contextlib.redirect_stdout(io.StringIO()):
                with patch.object(runner, "solve_record", side_effect=[RuntimeError("test"), ok]):
                    self.assertEqual(runner.main(), 1)
                first = [json.loads(l) for l in output.read_text().splitlines()]
                self.assertEqual([i["outcome"] for i in first], ["error", "solved"])
                with patch.object(runner, "solve_record", return_value=ok) as solve:
                    self.assertEqual(runner.main(), 0)
                    self.assertEqual(solve.call_count, 1)
                    self.assertEqual(solve.call_args.args[0][0], first[0]["puzzle_id"])
                final = [json.loads(l) for l in output.read_text().splitlines()]
                self.assertEqual([i["outcome"] for i in final], ["solved", "solved"])
                self.assertEqual(final[1], first[1])

    def test_rejects_bad_variant_or_dimensions(self):
        with self.assertRaises(ValueError):
            ahksolve.solve([["#"]], 1, 1, 0, "D")
        with self.assertRaises(ValueError):
            ahksolve.solve([["#"]], 2, 1, 0, "A")


if __name__ == "__main__":
    unittest.main()