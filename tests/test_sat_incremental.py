import itertools
import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "solvers"))
from sat import SAT


class IncrementalSATTests(unittest.TestCase):
    def test_complementary_literals_make_a_tautology(self):
        solver = SAT()
        x, y = solver.new_var(), solver.new_var()
        self.assertTrue(solver.add_clause([x << 1, y << 1, (x << 1) ^ 1]))
        self.assertEqual(solver.clauses, [])
        self.assertEqual(solver.units, [])
        self.assertIs(solver.solve([(x << 1) ^ 1, (y << 1) ^ 1]), True)

    def test_unit_added_after_first_solve_is_enforced(self):
        solver = SAT()
        x = solver.new_var()
        self.assertIs(solver.solve(), True)
        self.assertTrue(solver.add_clause([(x << 1) ^ 1]))
        self.assertIs(solver.solve(), True)
        self.assertEqual(solver.model[x], -1)
        self.assertIs(solver.solve([x << 1]), False)
        self.assertTrue(solver.ok)

    def test_incremental_root_conflict_is_detected(self):
        solver = SAT()
        x, y = solver.new_var(), solver.new_var()
        solver.add_clause([x << 1])
        solver.add_clause([y << 1])
        self.assertIs(solver.solve(), True)
        solver.add_clause([(x << 1) ^ 1, (y << 1) ^ 1])
        self.assertIs(solver.solve(), False)

    def test_clause_is_reduced_against_existing_root_assignments(self):
        solver = SAT()
        x, y, z = (solver.new_var() for _ in range(3))
        solver.add_clause([x << 1])
        self.assertIs(solver.solve(), True)
        solver.add_clause([(x << 1) ^ 1, y << 1])
        solver.add_clause([(y << 1) ^ 1, z << 1])
        self.assertIs(solver.solve(), True)
        self.assertEqual((solver.model[x], solver.model[y], solver.model[z]), (1, 1, 1))
        self.assertIs(solver.solve([(z << 1) ^ 1]), False)
        self.assertIs(solver.solve(), True)

    def test_added_clause_after_failed_assumption_does_not_keep_assumption(self):
        solver = SAT()
        x, y = solver.new_var(), solver.new_var()
        solver.add_clause([x << 1, y << 1])
        self.assertIs(solver.solve([(x << 1) ^ 1, (y << 1) ^ 1]), False)
        solver.add_clause([(x << 1) ^ 1])
        self.assertIs(solver.solve(), True)
        self.assertEqual((solver.model[x], solver.model[y]), (-1, 1))

    def test_blocking_models_enumerates_each_assignment_once(self):
        solver = SAT()
        variables = [solver.new_var() for _ in range(4)]
        models = set()
        while solver.solve() is True:
            bits = tuple(solver.model[v] == 1 for v in variables)
            self.assertNotIn(bits, models)
            models.add(bits)
            solver.add_clause([(v << 1) ^ int(bit) for v, bit in zip(variables, bits)])
        self.assertEqual(len(models), 16)

    def test_random_incremental_queries_match_brute_force(self):
        rng = random.Random(7612)
        for trial in range(60):
            solver = SAT()
            count = rng.randrange(1, 6)
            variables = [solver.new_var() for _ in range(count)]
            clauses = []
            for step in range(12):
                literals = [(rng.choice(variables) << 1) | rng.randrange(2)
                            for _ in range(rng.randrange(1, 5))]
                clauses.append(literals)
                solver.add_clause(literals)
                for _ in range(3):
                    assumptions = [(v << 1) | rng.randrange(2) for v in variables
                                   if rng.random() < 0.4]
                    def holds(lit, bits):
                        return bits[(lit >> 1) - 1] != bool(lit & 1)
                    expected = any(all(any(holds(lit, bits) for lit in clause)
                                       for clause in clauses)
                                   and all(holds(lit, bits) for lit in assumptions)
                                   for bits in itertools.product((False, True), repeat=count))
                    actual = solver.solve(assumptions)
                    self.assertIs(actual, expected, (trial, step, clauses, assumptions))
                    if actual:
                        bits = tuple(solver.model[v] == 1 for v in variables)
                        self.assertTrue(all(any(holds(lit, bits) for lit in clause)
                                            for clause in clauses))
                        self.assertTrue(all(holds(lit, bits) for lit in assumptions))


if __name__ == "__main__":
    unittest.main()
