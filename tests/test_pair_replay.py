"""Offline referee contract tests; no solver dependency or private corpus required."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_pair_corpus as c

DX = ("[D][X]4x2-2-10000", "ffQzZqqq", "private summary")
QT = ("[Q][T]3x2-1-10000", "OoqfqQ", "private summary")


class PairReplayTests(unittest.TestCase):
    def test_independent_render_and_column_major_encoding(self):
        p, w, h, n, truth, grid, reveal = c.prepare(DX)
        self.assertEqual((p, w, h, n), ("[D][X]", 4, 2, 2))
        self.assertEqual(truth, {(0, 0), (0, 1)})
        self.assertEqual(grid, [list("#Q1#"), list("####")])
        self.assertEqual(reveal(1, 1), "1")  # diagonal at (0,0) excluded
        self.assertEqual(reveal(3, 1), "Q")
        p, w, h, n, truth, grid, reveal = c.prepare(QT)
        self.assertEqual(truth, {(1, 1)})
        self.assertEqual(grid, [list("1##"), list("##Q")])
        self.assertEqual(reveal(0, 1), "1")

    def test_cross_families_have_only_their_own_truth_and_cross_display(self):
        cases = [("[Q][X]", {(x, 0) for x in range(4)}),
                 ("[T][X]", {(0, 1), (1, 0)})]
        for pair, mines in cases:
            # The Q case contains a triple; the T case leaves an empty square.
            w, h = 4, 2
            raw = "".join("f" if (x, y) in mines else "Z" if (x, y) == (1, 1) else "z"
                          for x in range(w) for y in range(h))
            record = (f"{pair}{w}x{h}-{len(mines)}-1", raw, "synthetic")
            _, _, _, _, truth, grid, reveal = c.prepare(record)
            self.assertEqual(truth, mines)
            for x in range(w):
                for y in range(h):
                    if (x, y) in mines:
                        continue
                    arms = [(x+d, y) for d in (-2,-1,1,2)] + [(x, y+d) for d in (-2,-1,1,2)]
                    self.assertEqual(reveal(x,y), str(len(set(arms) & mines)))
                    self.assertEqual(grid[y][x], reveal(x,y) if (x,y) == (1,1) else "#")
            unknown = {(x,y) for x in range(w) for y in range(h) if grid[y][x] == "#"}
            for moves, outcome in [((mines, unknown-mines, "complete"), "solved"),
                                   ((set(), unknown, "complete"), "unsafe"),
                                   ((mines, set(), "timeout"), "error")]:
                self.assertEqual(c.replay(record, Mock(return_value=moves), 6)["outcome"], outcome)
        self.assertFalse(c.valid_truth("[Q][X]", set(), 3, 3))
        for dx, dy in [(1,0), (0,1), (1,1), (1,-1)]:
            self.assertFalse(c.valid_truth("[T][X]", {(1+i*dx, 2+i*dy) for i in range(3)}, 5, 5))

    def test_invalid_private_records_never_reach_solver(self):
        for rec in [(DX[0], DX[1][:-1], ""), (DX[0], "ffQzOqqq", ""),
                    ("[D][X]2x2-2-1", "fqzf", ""),  # diagonal only
                    ("[Q][T]2x2-0-1", "oooo", ""),  # empty square
                    ("[Q][T]3x1-3-1", "fff", ""),
                    ("[Q][T]3x2-2-1", QT[1], "")]:
            with self.subTest(id=rec[0]):
                solver = Mock()
                self.assertEqual(c.replay(rec, solver, 6)["reason"], "invalid-record")
                solver.assert_not_called()

    def test_solver_gets_only_public_snapshot_and_certified_batches(self):
        def solver(grid, w, h, total, pair, *, budget):
            self.assertEqual((w, h, total, pair, budget), (3, 2, 1, "[Q][T]", 2.5))
            if grid == [list("1##"), list("##Q")]:
                grid[0][2] = "F"  # must not affect referee or next snapshot
                return {(1, 1)}, {(0, 1)}, "complete"
            self.assertEqual(grid, [list("1##"), list("1FQ")])
            return set(), {(1, 0), (2, 0)}, "complete"
        row = c.replay(QT, solver, 2.5)
        self.assertEqual((row["outcome"], row["calls"], row["flags"], row["reveals"],
                          row["remaining"]), ("solved", 2, 1, 3, 0))
        self.assertEqual(row["solver_statuses"], {"complete": 2})
        self.assertEqual(row["record_sha256"], hashlib.sha256("\t".join(QT).encode()).hexdigest())
        self.assertNotIn(QT[1], json.dumps(row))
        self.assertNotIn(QT[2], json.dumps(row))

    def test_rejects_entire_batch_no_clipping_or_silent_filtering(self):
        for mines, safes, expected in [
            ({(1, 1)}, {(1, 1)}, "invalid-actions"),
            ({(1, 1)}, {(0, 0)}, "invalid-actions"),
            ({(1, 1)}, {(3, 0)}, "invalid-actions"),
            ({(1, 1)}, {(-1, 0)}, "invalid-actions"),
            ({(1, 1)}, {(True, 0)}, "invalid-actions"),
            ({(1, 1)}, {(0, 1.0)}, "invalid-actions"),
            ({(1, 1)}, {(0,)}, "invalid-actions"),
            ([(1, 1)], set(), "invalid-actions"),
            ({(1, 1), (0, 1)}, set(), "unsafe"),
            (set(), {(1, 1), (0, 1)}, "unsafe"),
        ]:
            with self.subTest(mines=mines, safes=safes):
                row = c.replay(QT, Mock(return_value=(mines, safes, "complete")), 6)
                self.assertEqual((row["outcome"], row["calls"], row["remaining"],
                                  row["flags"], row["reveals"]), (expected, 1, 4, 0, 0))

    def test_terminal_statuses_and_fail_closed_protocol(self):
        for status, expected in [("timeout", "timeout"), ("no-forced", "stalled"),
                                 ("malformed", "error"), ("inconsistent", "error"),
                                 ("no-backend", "error"), ("no-unknown", "error"),
                                 ("complete", "error"), ("undocumented", "error")]:
            with self.subTest(status=status):
                self.assertEqual(c.replay(QT, Mock(return_value=(set(), set(), status)),
                                          6)["outcome"], expected)
        row = c.replay(QT, Mock(return_value=({(1, 1)}, set(), "timeout")), 6)
        self.assertEqual(row["reason"], "status-action-mismatch")
        row = c.replay(QT, Mock(side_effect=TimeoutError()), 6)
        self.assertEqual(row["outcome"], "timeout")

    def test_full_inventory_filters_exact_ids_and_rejects_missing_or_duplicate(self):
        names = [f"{pair}{k}x{k}-1-{i}" for pair in c.SUPPORTED
                 for k in range(5, 9) for i in range(200)]
        ignored = ["[X][D]5x5-1-1", "[D][X]5x5-1-0!", "[Q][T][D]5x5-1-0",
                   "[Q][T']5x5-1-0", "[Q]5x5-1-0"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library"
            def write(ids):
                path.write_text("".join(f"{name}\tq\t\n" for name in ids), encoding="utf-8")
            write(names + ignored)
            self.assertEqual([r[0] for r in c.load_records(path, c.SUPPORTED)], names)
            self.assertEqual(len(c.load_records(path, c.PAIRS)), 1600)
            for family in c.SUPPORTED:
                self.assertEqual(len(c.load_records(path, (family,))), 800)
            self.assertEqual(len(c.load_records(path, c.PAIRS[:1])), 800)
            write(names[:-1])
            with self.assertRaisesRegex(ValueError, "expected 200"):
                c.load_records(path, c.SUPPORTED)
            write(names[:-1] + names[:1])
            with self.assertRaisesRegex(ValueError, "duplicate"):
                c.load_records(path, c.SUPPORTED)

    def test_fresh_ledger_continues_after_error_without_printing_private_data(self):
        def fail(*args, **kwargs):
            print(QT[1])
            raise ValueError(QT[2])
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger"
            argv = ["--jsonl", str(ledger)]
            output = io.StringIO()
            with (patch.object(c, "load_records", return_value=[QT, DX]),
                  patch.dict(sys.modules, pairsolve=types.SimpleNamespace(solve_detailed=fail)),
                  patch.object(sys, "path", sys.path[:]), contextlib.redirect_stdout(output)):
                self.assertEqual(c.main(argv), 2)
                first = ledger.read_bytes()
                with self.assertRaises(FileExistsError):
                    c.main(argv)
                self.assertEqual(ledger.read_bytes(), first)
            rows = [json.loads(s) for s in first.splitlines()]
            self.assertEqual([r["puzzle_id"] for r in rows], [QT[0], DX[0]])
            self.assertTrue(all(r["calls"] == 1 and r["outcome"] == "error" for r in rows))
            for private in QT[1:]:
                self.assertNotIn(private, first.decode() + output.getvalue())


if __name__ == "__main__":
    unittest.main()
