from copy import deepcopy
import importlib.util
import unittest
from autoshift.rules.demo import example
from autoshift.rules import validate
from autoshift.solver.inputs import prepare
from autoshift.solver import solve
from autoshift.metrics import calculate_metrics


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.ctx, self.roster = example()

    def test_complete(self):
        p = prepare(self.ctx)
        self.assertIn(self.ctx.start, p["people"])
        self.assertEqual(len(p["boundary"]), 5)

    def test_missing_boundary(self):
        self.ctx.boundary_sources["2027-02-28"] = "MISSING"
        with self.assertRaisesRegex(ValueError, "BOUNDARY"):
            prepare(self.ctx)

    def test_missing_hours(self):
        self.ctx.months["2027-03"]["rules"]["shift_hours"] = None
        with self.assertRaisesRegex(ValueError, "shift hours"):
            prepare(self.ctx)

    def test_conflicting_fixed(self):
        self.ctx.requests = [
            {
                "day": self.ctx.start,
                "employee_id": 7,
                "code": "DT",
                "kind": "FIXED",
                "status": "APPROVED",
                "id": 99,
            }
        ]
        with self.assertRaisesRegex(ValueError, "conflicting"):
            prepare(self.ctx, {(self.ctx.start, 7): "CT"})

    def test_future_required(self):
        with self.assertRaisesRegex(ValueError, "BOUNDARY"):
            prepare(self.ctx, require_future=True)


@unittest.skipUnless(importlib.util.find_spec("ortools"), "OR-Tools not installed")
class SolverTests(unittest.TestCase):
    def setUp(self):
        self.ctx, self.roster = example()

    def test_feasible_and_exact(self):
        r = solve(self.ctx, objectives=("ADMIN_USE", "PREFERENCES"))
        self.assertEqual(r.status, "OPTIMAL")
        self.assertTrue(validate(self.ctx, r.schedule).valid)
        self.assertEqual(calculate_metrics(self.ctx, r.schedule)["ADMIN_USE"], 0)
        for rows in r.schedule.values():
            for c in ("1", "2", "3"):
                self.assertEqual(list(rows.values()).count(c), 3)
            self.assertNotIn("CT", rows.values())
            self.assertNotIn("DT", rows.values())
            self.assertNotIn("BKD", rows.values())

    def test_impossible_permission(self):
        r = solve(self.ctx, locked_cells={(self.ctx.start, 20): "1"})
        self.assertEqual(r.status, "INFEASIBLE")
        self.assertIsNone(r.schedule)

    def test_fixed_training(self):
        self.ctx.requests = [
            {
                "day": self.ctx.start,
                "employee_id": 7,
                "code": "DT",
                "kind": "FIXED",
                "status": "APPROVED",
                "id": 99,
            }
        ]
        r = solve(self.ctx)
        self.assertTrue(r.schedule)
        self.assertEqual(r.schedule[self.ctx.start][7], "DT")

    def test_partial_overtime(self):
        with self.assertRaisesRegex(ValueError, "partial month"):
            solve(self.ctx, objectives=("O01",))

    def test_lock_and_reference(self):
        self.ctx.reference = deepcopy(self.roster)
        r = solve(
            self.ctx, objectives=("STABILITY",), locked_cells={(self.ctx.start, 7): "1"}
        )
        self.assertTrue(r.schedule)
        self.assertEqual(r.schedule[self.ctx.start][7], "1")
        self.assertEqual(
            next(s["value"] for s in r.stages if s["name"] == "EDIT_COUNT"),
            sum(
                c != r.schedule[d][i]
                for d, row in self.ctx.reference.items()
                for i, c in row.items()
            ),
        )
