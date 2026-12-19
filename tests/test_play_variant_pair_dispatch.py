"""Offline dispatch boundary; no game process or real bridge is started."""
from contextlib import ExitStack, redirect_stdout
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "solvers"))
import play_variant as pv


class PairDispatchTests(unittest.TestCase):
    def run_board(self, pid, next_pid=None, status="complete", width=5, rows=None, real=False):
        def view(current):
            return "id=" + current + f"\nsize={width}x{width}\n" + ("\n".join(rows or ["#" * width] * width) + "\n") + "legend\n"
        views = iter([view(pid)] + [view(next_pid or pid)] * 4)
        def bridge(cmd):
            if cmd == "view":
                return next(views)
            return {"sets": "count=1", "rules": "[T]"}.get(cmd, "ok")
        with ExitStack() as st:
            st.enter_context(redirect_stdout(io.StringIO()))
            st.enter_context(patch.object(pv, "launch", return_value=(object(), None, True)))
            st.enter_context(patch.object(pv.time, "sleep"))
            link = st.enter_context(patch.object(pv, "bridge_cmd", side_effect=bridge))
            fallback = st.enter_context(patch.object(pv, "deduce", side_effect=AssertionError("fallback")))
            for module in (pv.dsolve, pv.xsolve, pv.qsolve, pv.tsolve):
                st.enter_context(patch.object(module, "solve", side_effect=AssertionError("single solver")))
            pair = st.enter_context(patch.object(pv.pairsolve, "solve_detailed", **(
                {"wraps": pv.pairsolve.solve_detailed} if real else {"return_value":
                 ({(0, 1)}, {(1, 0)}, status) if status == "complete" else (set(), set(), status)})))
            pv.play("offline mock")
        commands = [args.args[0] for args in link.call_args_list]
        fallback.assert_not_called()
        return pair, [cmd for cmd in commands if cmd.startswith(("click ", "flag "))]

    def test_verified_pairs_route_and_apply_proved_actions(self):
        for family in ("[D][X]", "[Q][T]", "[Q][X]", "[T][X]"):
            solver, actions = self.run_board(family + "5x5-8-10000")
            solver.assert_called_once_with([["#"]*5 for _ in range(5)], 5, 5, 8, family)
            self.assertEqual(actions, ["flag 0 1", "click 1 0"])

    @unittest.skipUnless(pv.pairsolve._load_z3() is not None, "optional Z3 not installed")
    def test_new_pairs_use_real_proofs_on_mock_public_view(self):
        # Invented public view shared by both families; no private corpus or game.
        rows = ["QQQQQ", "1#QFQ", "QQQQQ", "QF#FQ", "QQQQQ"]
        for family in ("[Q][X]", "[T][X]"):
            with self.subTest(family=family):
                solver, actions = self.run_board(family + "5x5-4-123", rows=rows, real=True)
                solver.assert_called_once()
                self.assertEqual(actions, ["flag 1 1", "click 2 3"])

    def test_unverified_pairs_never_fall_through_to_t_or_vanilla(self):
        for family in ("[Q][T][@c]", "[T][Q]", "[Q][T']", "[Q][T][B]", "[D][S]", "[Q][T][2X]",
                       "[X][Q]", "[X][T]", "[Q][X']", "[T][X][@c]", "[C][E]"):
            with self.subTest(family=family):
                solver, actions = self.run_board(family + "5x5-8-10000")
                solver.assert_not_called()
                self.assertFalse(actions)

    def test_board_change_and_geometry_mismatch_stop_before_proof(self):
        for next_pid, width in (("[D][X]5x5-8-9999", 5), (None, 6)):
            solver, actions = self.run_board("[Q][T]5x5-8-10000", next_pid, width=width)
            solver.assert_not_called()
            self.assertFalse(actions)

    def test_solver_timeout_or_missing_dependency_does_not_guess(self):
        for status in ("timeout", "no-backend", "inconsistent"):
            solver, actions = self.run_board("[D][X]5x5-8-10000", status=status)
            solver.assert_called_once()
            self.assertFalse(actions)