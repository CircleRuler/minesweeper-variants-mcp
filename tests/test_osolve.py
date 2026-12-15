"""Focused soundness regressions for the [O] solver."""
import itertools
import pathlib
import sys
import time
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solvers"))
import osolve


class OSourceTests(unittest.TestCase):
    def test_unknown_first_cell_is_not_assumed_safe_root(self):
        # Either cell may be the sole mine; both assignments satisfy [O].
        mines, safe = osolve.solve([["#", "#"]], 2, 1, 1,
                                   budget=1, total_budget=1, per_cell=0.2)
        self.assertEqual(mines, set())
        self.assertEqual(safe, set())

    def test_known_safe_root_still_supports_forced_mine(self):
        mines, safe = osolve.solve([["O", "#"]], 2, 1, 1,
                                   budget=1, total_budget=1, per_cell=0.2)
        self.assertEqual(mines, {(1, 0)})
        self.assertEqual(safe, set())

    def test_distance_fallback_runs_only_for_stalled_6x6_and_7x7(self):
        for size in (6, 7):
            with self.subTest(size=size):
                grid = [["#"] * size for _ in range(size)]
                with patch.object(osolve, "solve_cegar",
                                  side_effect=[(set(), set()), (set(), set())]) as primary, \
                     patch.object(osolve, "solve_distance",
                                  return_value=({(0, 0)}, set())) as fallback:
                    result = osolve.solve(grid, size, size, 5, budget=3,
                                          total_budget=8, per_cell=0.5)
                self.assertEqual(result, ({(0, 0)}, set()))
                self.assertEqual(primary.call_count, 2)
                self.assertFalse(primary.call_args_list[0].kwargs["use_model_separator"])
                self.assertTrue(primary.call_args_list[1].kwargs["use_model_separator"])
                self.assertLessEqual(
                    primary.call_args_list[0].kwargs["total_budget"], 30)
                self.assertLessEqual(
                    primary.call_args_list[1].kwargs["total_budget"], 20)
                fallback.assert_called_once()
                fallback_budget = fallback.call_args.kwargs["total_budget"]
                self.assertGreater(fallback_budget, 0)
                self.assertLessEqual(fallback_budget, 8)

    def test_distance_fallback_is_skipped_after_primary_progress(self):
        grid = [["#"] * 6 for _ in range(6)]
        with patch.object(osolve, "solve_cegar",
                          return_value=({(1, 2)}, set())) as primary, \
             patch.object(osolve, "solve_distance") as fallback:
            result = osolve.solve(grid, 6, 6, 5, budget=3, total_budget=8)
        self.assertEqual(result, ({(1, 2)}, set()))
        primary.assert_called_once()
        fallback.assert_not_called()
        self.assertFalse(primary.call_args.kwargs["use_model_separator"])

    def test_model_separator_runs_after_old_cegar_stalls(self):
        grid = [["#"] * 7 for _ in range(7)]
        with patch.object(osolve, "solve_cegar",
                          side_effect=[(set(), set()), (set(), {(3, 4)})]) as cegar, \
             patch.object(osolve, "solve_distance") as fallback:
            result = osolve.solve(grid, 7, 7, 10, budget=60,
                                  total_budget=90, per_cell=1)
        self.assertEqual(result, (set(), {(3, 4)}))
        self.assertEqual(cegar.call_count, 2)
        self.assertFalse(cegar.call_args_list[0].kwargs["use_model_separator"])
        self.assertTrue(cegar.call_args_list[1].kwargs["use_model_separator"])
        fallback.assert_not_called()

    def test_distance_fallback_is_skipped_for_other_sizes(self):
        for size in (5, 8):
            with self.subTest(size=size):
                grid = [["#"] * size for _ in range(size)]
                with patch.object(osolve, "solve_cegar",
                                  return_value=(set(), set())) as primary, \
                     patch.object(osolve, "solve_distance") as fallback:
                    result = osolve.solve(grid, size, size, 5, budget=3,
                                          total_budget=8)
                self.assertEqual(result, (set(), set()))
                primary.assert_called_once()
                self.assertEqual(primary.call_args.kwargs["total_budget"], 8)
                fallback.assert_not_called()


    def test_cegar_checks_fixed_flags_when_validating_connectivity(self):
        # The center flag must connect to the outside through the only unknown.
        # If validation omits fixed F cells, the empty unknown-mine set appears
        # legal and CEGAR incorrectly accepts the one-mine case immediately.
        grid = [["O", "O", "O"], ["O", "F", "#"], ["O", "O", "O"]]
        flags = {(1, 1)}
        impossible, _, _ = osolve._cegar_find(grid, 3, 3, 1, time.time() + 1)
        self.assertIsNone(impossible)

        candidate, _, _ = osolve._cegar_find(grid, 3, 3, 2, time.time() + 1)
        self.assertEqual(candidate, {(2, 1)})
        self.assertIsNone(osolve.violates(candidate | flags, 3, 3))

    def test_connectivity_cuts_preserve_every_legal_small_board(self):
        w = h = 3
        cells = [(x, y) for y in range(h) for x in range(w)]
        root = (0, 0)
        grid = [["#"] * w for _ in range(h)]
        grid[0][0] = "O"
        unk = [c for c in cells if c != root]
        idx = {c: i for i, c in enumerate(unk)}
        vs = list(range(1, len(unk) + 1))
        layouts = [{c for i, c in enumerate(unk) if bits & (1 << i)}
                   for bits in range(1 << len(unk))]
        legal = [m for m in layouts if osolve.violates(m, w, h) is None]

        def holds(clause, mines):
            return any(((unk[(lit >> 1) - 1] in mines) != bool(lit & 1))
                       for lit in clause)

        for mines in layouts:
            cuts = osolve._cegar_connectivity_cuts(mines, grid, w, h, unk, vs, idx)
            for clause in cuts:
                self.assertFalse(holds(clause, mines))
                for valid in legal:
                    self.assertTrue(holds(clause, valid), (mines, valid, clause))

    def test_member_cuts_handle_fixed_roots_flags_and_deactivatable_components(self):
        def check_all_candidate_cuts(grid, candidates):
            h, w = len(grid), len(grid[0])
            unk = [(x, y) for y in range(h) for x in range(w)
                   if grid[y][x] == "#"]
            idx = {cell: i for i, cell in enumerate(unk)}
            vs = list(range(1, len(unk) + 1))
            flags = {(x, y) for y in range(h) for x in range(w)
                     if grid[y][x] == "F"}
            legal = []
            for bits in range(1 << len(unk)):
                mines = flags | {cell for i, cell in enumerate(unk)
                                 if bits & (1 << i)}
                if osolve.violates(mines, w, h) is None:
                    legal.append(mines)
            self.assertTrue(legal)

            def holds(clause, mines):
                return any(((unk[(lit >> 1) - 1] in mines) != bool(lit & 1))
                           for lit in clause)

            for candidate_unknown_mines in candidates:
                candidate = flags | candidate_unknown_mines
                cuts = osolve._cegar_connectivity_cuts(
                    candidate_unknown_mines, grid, w, h, unk, vs, idx)
                for clause in cuts:
                    self.assertFalse(holds(clause, candidate),
                                     (grid, candidate, clause))
                    for valid in legal:
                        self.assertTrue(holds(clause, valid),
                                        (grid, candidate, valid, clause))

        # Without a fixed safe root, safe connectivity must remain conservative.
        no_root = [["#"] * 3 for _ in range(3)]
        no_root_cells = [(x, y) for y in range(3) for x in range(3)]
        check_all_candidate_cuts(no_root, [
            {cell for i, cell in enumerate(no_root_cells) if bits & (1 << i)}
            for bits in range(1 << len(no_root_cells))])

        # Two disconnected fixed-safe regions and an interior flag exercise
        # fixed active members in both kinds of cut.
        fixed_regions = [["O", "#", "#"], ["#", "F", "#"],
                         ["#", "#", "O"]]
        unknown = [(x, y) for y in range(3) for x in range(3)
                   if fixed_regions[y][x] == "#"]
        check_all_candidate_cuts(fixed_regions, [
            {cell for i, cell in enumerate(unknown) if bits & (1 << i)}
            for bits in range(1 << len(unknown))])

        # The isolated center mine has no fixed active member. A legal target
        # can deactivate it while its fixed-safe boundary stays safe.
        center = [["O"] * 3 for _ in range(3)]
        center[1][1] = "#"
        check_all_candidate_cuts(center, [{(1, 1)}])

        # An interior flag cannot be deactivated: its detached component must
        # connect through the one unknown boundary cell that can reach the edge.
        flag_path = [["O"] * 4 for _ in range(4)]
        flag_path[1][1] = "F"
        flag_path[2][1] = "#"
        flag_path[3][1] = "#"
        check_all_candidate_cuts(flag_path, [{(1, 2)}])

    def test_local_connectivity_cuts_preserve_all_legal_small_models(self):
        boards = [
            [["#"] * 3 for _ in range(3)],
            [["O", "#", "#"], ["#", "F", "#"],
             ["#", "#", "#"]],
        ]
        for grid in boards:
            h, w = len(grid), len(grid[0])
            unknown = [(x, y) for y in range(h) for x in range(w)
                       if grid[y][x] == "#"]
            idx = {cell: i for i, cell in enumerate(unknown)}
            vs = list(range(1, len(unknown) + 1))
            flags = {(x, y) for y in range(h) for x in range(w)
                     if grid[y][x] == "F"}
            clauses = osolve._cegar_local_connectivity_cuts(
                grid, w, h, unknown, vs, idx)
            self.assertTrue(clauses)

            for bits in range(1 << len(unknown)):
                mines = flags | {cell for i, cell in enumerate(unknown)
                                 if bits & (1 << i)}
                if osolve.violates(mines, w, h) is not None:
                    continue
                for clause in clauses:
                    self.assertTrue(any(
                        ((unknown[(lit >> 1) - 1] in mines) ==
                         ((lit & 1) == 0))
                        for lit in clause), (grid, mines, clause))

    def test_vertex_separator_cuts_preserve_all_legal_small_models(self):
        def check(grid):
            h, w = len(grid), len(grid[0])
            unk = [(x, y) for y in range(h) for x in range(w)
                   if grid[y][x] == "#"]
            idx = {cell: i for i, cell in enumerate(unk)}
            vs = list(range(1, len(unk) + 1))
            flags = {(x, y) for y in range(h) for x in range(w)
                     if grid[y][x] == "F"}
            clauses = osolve._cegar_separator_cuts(grid, w, h, unk, vs, idx)
            self.assertTrue(clauses)

            def clause_holds(clause, mines):
                return any((unk[(lit >> 1) - 1] in mines) != bool(lit & 1)
                           for lit in clause)

            legal = 0
            for bits in range(1 << len(unk)):
                mines = flags | {cell for i, cell in enumerate(unk)
                                 if bits & (1 << i)}
                if osolve.violates(mines, w, h) is not None:
                    continue
                legal += 1
                for clause in clauses:
                    self.assertTrue(clause_holds(clause, mines),
                                    (grid, mines, clause))
            self.assertGreater(legal, 0)

        # No fixed-safe root: only mine-to-edge separators may be seeded.
        check([["#"] * 3 for _ in range(3)])

        # Fixed safe roots and an interior flag exercise both connectivity rules.
        check([["O", "#", "#"], ["#", "F", "#"],
               ["#", "#", "O"]])

        # The center cannot reach the exterior through any potential mine cell.
        check([["O", "O", "O"], ["O", "#", "O"],
               ["O", "O", "O"]])

    def test_model_guided_separator_cuts_preserve_all_legal_small_models(self):
        boards = [
            # No fixed safe root: mine-to-outside cuts still apply.
            [["#"] * 3 for _ in range(3)],
            # A full mine row can split fixed-safe regions.
            [["O", "#", "O"], ["#", "#", "#"], ["O", "#", "O"]],
            # An interior fixed flag must connect through unknown cells.
            [["O", "O", "O", "O"], ["O", "F", "O", "O"],
             ["O", "#", "O", "O"], ["O", "#", "O", "O"]],
        ]
        saw_safe_cut = saw_mine_cut = False
        for grid in boards:
            h, w = len(grid), len(grid[0])
            unknown = [(x, y) for y in range(h) for x in range(w)
                       if grid[y][x] == "#"]
            idx = {cell: i for i, cell in enumerate(unknown)}
            vs = list(range(1, len(unknown) + 1))
            flags = {(x, y) for y in range(h) for x in range(w)
                     if grid[y][x] == "F"}

            def holds(clause, mines):
                return any(
                    ((unknown[(lit >> 1) - 1] in mines) != bool(lit & 1))
                    for lit in clause)

            legal = []
            candidates = []
            for bits in range(1 << len(unknown)):
                mine_unknown = {cell for i, cell in enumerate(unknown)
                                if bits & (1 << i)}
                mines = flags | mine_unknown
                candidates.append((mine_unknown, mines))
                if osolve.violates(mines, w, h) is None:
                    legal.append(mines)
            self.assertTrue(legal)

            for mine_unknown, candidate in candidates:
                cuts = osolve._cegar_model_separator_cuts(
                    mine_unknown, grid, w, h, unknown, vs, idx)
                for clause in cuts:
                    self.assertFalse(holds(clause, candidate),
                                     (grid, candidate, clause))
                    for valid in legal:
                        self.assertTrue(holds(clause, valid),
                                        (grid, candidate, valid, clause))
                violation = osolve.violates(candidate, w, h)
                if violation == "safe-disconnected" and cuts:
                    saw_safe_cut = True
                if violation == "mine-not-outside" and cuts:
                    saw_mine_cut = True

        self.assertTrue(saw_safe_cut)
        self.assertTrue(saw_mine_cut)

    def test_cegar_path_matches_all_small_partial_boards(self):
        # Enumerate complete legal models first, independently of SAT/cuts.
        # Every observation mask then contributes its model to the matching
        # partial board, so each group is the exact legal-model oracle.
        w, h = 3, 2
        cells = [(x, y) for y in range(h) for x in range(w)]
        cases = {}
        for bits in range(1 << len(cells)):
            truth = frozenset(c for i, c in enumerate(cells) if bits & (1 << i))
            if osolve.violates(truth, w, h) is not None:
                continue
            for observed in range(1 << len(cells)):
                flat = [("F" if c in truth else "O")
                        if observed & (1 << i) else "#"
                        for i, c in enumerate(cells)]
                cases.setdefault(("".join(flat), len(truth)), []).append(truth)
                if "O" in flat:
                    # Also cover numerical clues, including zero clues and
                    # clues next to fixed flags, without using numeric_cons.
                    first_safe = flat.index("O")
                    x, y = cells[first_safe]
                    flat[first_safe] = str(sum(
                        c in truth for c in cells if c != (x, y)
                        and abs(c[0] - x) <= 1 and abs(c[1] - y) <= 1))
                    cases.setdefault(("".join(flat), len(truth)), []).append(truth)

        self.assertEqual(len(cases), 3349)
        categories = set()
        productive = 0
        for (flat, total), models in cases.items():
            unknown = {c for c, value in zip(cells, flat) if value == "#"}
            guaranteed_mines = set.intersection(*(set(m) for m in models)) & unknown
            guaranteed_safe = unknown - set.union(*(set(m) for m in models))
            grid = [list(flat[y * w:(y + 1) * w]) for y in range(h)]
            with self.subTest(board=flat, total=total):
                mines, safe = osolve.solve_cegar(
                    grid, w, h, total, budget=1, total_budget=2, per_cell=0.2)
                self.assertFalse(mines & safe)
                self.assertLessEqual(mines | safe, unknown)
                # This asserts soundness against every compatible legal model,
                # and completeness on these tiny, fully exhaustible problems.
                self.assertEqual(mines, guaranteed_mines)
                self.assertEqual(safe, guaranteed_safe)
                productive += bool(mines or safe)
            if "F" in flat:
                categories.add("flags")
            if "O" in flat or any(value.isdigit() for value in flat):
                categories.add("known-safe")
            else:
                categories.add("no-known-safe")
            if any(value.isdigit() for value in flat):
                categories.add("numeric")
        self.assertEqual(categories, {"flags", "known-safe", "no-known-safe", "numeric"})
        self.assertGreater(productive, 0)

    def test_cegar_path_uses_internal_flag_connectivity_without_safe_root(self):
        # With only two mines total, an interior flag must connect directly to
        # an edge. No corner can be the other mine, even with no revealed cell.
        grid = [["#"] * 3 for _ in range(3)]
        grid[1][1] = "F"
        mines, safe = osolve.solve_cegar(
            grid, 3, 3, 2, budget=1, total_budget=2, per_cell=0.2)
        self.assertEqual(mines, set())
        self.assertEqual(safe, {(0, 0), (2, 0), (0, 2), (2, 2)})

    def test_cegar_query_deadline_and_iteration_limit_stay_unknown(self):
        grid = [["O", "O", "O"], ["O", "F", "#"], ["O", "O", "O"]]
        unk, flags = [(2, 1)], {(1, 1)}
        idx = {unk[0]: 0}
        sat = osolve.SAT()
        vs = [sat.new_var()]
        self.assertIsNotNone(osolve._base_local(sat, grid, 3, 3, 1, unk, idx, vs))

        # A deadline expires before any SAT call; this is not an UNSAT proof.
        with patch.object(sat, "solve", wraps=sat.solve) as query:
            self.assertEqual(osolve._cegar_query(
                sat, grid, 3, 3, unk, vs, idx, flags, (),
                time.time() - 1, set()), (None, None))
            query.assert_not_called()

        # The first local model leaves the fixed interior flag isolated.
        # Even after rejecting that model, consuming the iteration allowance
        # must report unknown rather than silently treating exhaustion as UNSAT.
        self.assertEqual(osolve._cegar_query(
            sat, grid, 3, 3, unk, vs, idx, flags, (),
            time.time() + 1, set(), max_iter=1), (None, None))

    def test_cegar_query_sat_timeout_stays_unknown(self):
        sat = osolve.SAT()
        variable = sat.new_var()
        with patch.object(sat, "solve", return_value=None):
            self.assertEqual(osolve._cegar_query(
                sat, [["#"]], 1, 1, [(0, 0)], [variable], {(0, 0): 0},
                set(), (), time.time() + 1, set()), (None, None))

    def test_cegar_path_never_infers_from_unknown_queries(self):
        grid = [["#", "#"]]
        # No valid baseline found means no conclusions.
        with patch.object(osolve, "_cegar_query", return_value=(None, None)):
            self.assertEqual(osolve.solve_cegar(grid, 2, 1, 1, max_rounds=1),
                             (set(), set()))

        # A valid baseline plus timed-out/exhausted opposite queries also says
        # nothing is forced, even though the baseline assigns both cells.
        responses = [(True, {(0, 0)}), (None, None), (None, None)]
        with patch.object(osolve, "_cegar_query", side_effect=responses):
            self.assertEqual(osolve.solve_cegar(grid, 2, 1, 1, max_rounds=1),
                             (set(), set()))

    def test_cegar_path_retries_unknown_with_shared_solver_and_cuts(self):
        grid = [["O", "#"]]
        responses = [(True, {(1, 0)}), (None, None), (False, None)]
        with patch.object(osolve, "_cegar_query", side_effect=responses) as query:
            self.assertEqual(osolve.solve_cegar(
                grid, 2, 1, 1, max_rounds=2, per_cell=0.1), ({(1, 0)}, set()))
        self.assertEqual(query.call_count, 3)
        first, retry = query.call_args_list[1].args, query.call_args_list[2].args
        self.assertIs(first[0], retry[0])  # SAT and its learned clauses survive.
        self.assertIs(first[10], retry[10])  # Connectivity cuts survive too.
        self.assertEqual(first[8], retry[8])  # The same opposite assumption.

    def test_cegar_path_stops_unknown_retries_at_pass_limit(self):
        responses = [(True, {(1, 0)})] + [(None, None)] * 3
        with patch.object(osolve, "_cegar_query", side_effect=responses) as query:
            self.assertEqual(osolve.solve_cegar(
                [["O", "#"]], 2, 1, 1, max_rounds=3), (set(), set()))
        self.assertEqual(query.call_count, 4)

    def test_cegar_path_returns_progress_without_retrying_unknown_cells(self):
        # In this line the last cell is the sole mine, but the earlier safe
        # cell's mock query times out. Return proved progress immediately.
        responses = [(True, {(2, 0)}), (None, None), (False, None)]
        with patch.object(osolve, "_cegar_query", side_effect=responses) as query:
            self.assertEqual(osolve.solve_cegar(
                [["O", "#", "#"]], 3, 1, 1, max_rounds=5), ({(2, 0)}, set()))
        self.assertEqual(query.call_count, 3)

    def test_cegar_path_keeps_counterexample_exclusions_across_retry_passes(self):
        grid = [["O", "#", "#"], ["#", "F", "#"], ["#", "#", "#"]]
        base_mines = {(1, 0)}
        counts = {}

        def answer(*args, **kwargs):
            if not args[8]:
                return True, base_mines
            literal = args[8][-1]
            cell = args[4][args[5].index(literal >> 1)]
            counts[cell] = counts.get(cell, 0) + 1
            if cell in {(1, 0), (0, 1), (2, 1), (1, 2)}:
                if cell == (1, 0):
                    return None, None
                # An alternate edge mine is a legal counterexample that also
                # excludes the first, previously timed-out edge from retries.
                return True, {cell}
            if cell == (2, 0) and counts[cell] == 2:
                return False, None
            return None, None

        with patch.object(osolve, "_cegar_query", side_effect=answer):
            self.assertEqual(osolve.solve_cegar(
                grid, 3, 3, 2, max_rounds=3), (set(), {(2, 0)}))
        self.assertEqual(counts[(1, 0)], 1)
        self.assertEqual(counts[(2, 0)], 2)

    def test_small_exact_encodings_match_connectivity_validator(self):
        w, h = 3, 2
        cells = [(x, y) for y in range(h) for x in range(w)]
        # Each known-safe root and one fixed flag pattern exercise filtered nodes.
        for root in cells:
            for flag in (None, next(c for c in cells if c != root)):
                grid = [["#"] * w for _ in range(h)]
                grid[root[1]][root[0]] = "O"
                if flag is not None:
                    grid[flag[1]][flag[0]] = "F"
                unknown = [c for c in cells if c != root and c != flag]
                for bits in itertools.product((0, 1), repeat=len(unknown)):
                    mines = {c for c, bit in zip(unknown, bits) if bit}
                    if flag is not None:
                        mines.add(flag)
                    built = osolve._build(grid, w, h, len(mines))
                    self.assertIsNotNone(built)
                    solver, unk, vs, _ = built
                    assumptions = [(v << 1) | (0 if c in mines else 1)
                                   for c, v in zip(unk, vs)]
                    self.assertEqual(solver.solve(assumptions),
                                     osolve.violates(mines, w, h) is None,
                                     (root, flag, mines))


if __name__ == "__main__":
    unittest.main()
