import unittest
from copy import deepcopy
from autoshift.rules import validate
from autoshift.rules.demo import example
from autoshift.rules.definitions import shift_interval


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.ctx, self.s = example()
        self.d = "2027-03-02"

    def rules(self, **kwargs):
        r = validate(self.ctx, self.s, **kwargs)
        return {x.rule for x in r.errors}, {x.rule for x in r.blockers}

    def test_valid(self):
        self.assertTrue(validate(self.ctx, self.s).valid)

    def test_missing_person(self):
        del self.s[self.d][16]
        self.assertIn("R10", self.rules()[0])

    def test_multiple_codes_invalid(self):
        self.s[self.d][16] = ["1", "3"]
        self.assertIn("R0/R7", self.rules()[0])

    def test_staff_minimum(self):
        self.s[self.d][7] = "OFF"
        self.assertIn("R1", self.rules()[0])

    def test_exact_staff(self):
        self.ctx.demands[self.d][1]["exact_staff"] = 3
        self.s[self.d][13] = "1"
        self.assertIn("R1", self.rules()[0])

    def test_leader(self):
        self.s[self.d][1], self.s[self.d][13] = "OFF", "1"
        self.assertIn("R1", self.rules()[0])

    def test_continuity(self):
        for i in (1, 7, 8):
            self.s[self.d][i] = "OFF"
        for i in (4, 13, 14):
            self.s[self.d][i] = "1"
        self.assertIn("R2", self.rules()[0])

    def test_night_boundary(self):
        self.ctx.boundary["2027-02-27"][1] = "1"
        self.assertIn("R3", self.rules()[0])

    def test_afternoon_night(self):
        self.s[self.d][11] = "1"
        self.assertIn("R4", self.rules()[0])

    def test_six_shift_days(self):
        for day in ("2027-02-25", "2027-02-26", "2027-02-27"):
            self.ctx.boundary[day][2] = "2"
        self.assertIn("R6", self.rules()[0])
        self.ctx.boundary["2027-02-27"][2] = "DT"
        self.assertNotIn("R6", self.rules()[0])

    def test_rest_threshold(self):
        self.s[self.d][11] = "2"  # 16:00-00:00 then 08:00 -> 8h
        self.assertNotIn("R6", self.rules()[0])
        self.ctx.months["2027-03"]["rules"]["min_rest_hours"] = 9
        self.assertIn("R6", self.rules()[0])

    def test_actual_shift_interval(self):
        rules = {
            "shift_hours": {
                "1": {
                    "start": "22:00",
                    "end": "07:00",
                    "start_day_offset": -1,
                    "end_day_offset": 0,
                }
            }
        }
        a, b = shift_interval("2027-03-01", "1", rules)
        self.assertEqual(a.isoformat(), "2027-02-28T22:00:00")
        self.assertEqual((b - a).total_seconds() / 3600, 9)

    def test_no_hours(self):
        self.ctx.months["2027-03"]["rules"]["shift_hours"] = None
        report = validate(self.ctx, self.s)
        self.assertEqual(report.status, "INCOMPLETE")
        self.assertIn("R6", self.rules()[1])

    def test_admin_denied(self):
        self.s[self.d][20] = "1"
        self.assertIn("R8", self.rules()[0])

    def test_admin_permitted(self):
        self.s[self.d][17] = "2"
        self.assertNotIn("R8", self.rules()[0])

    def test_shift_T(self):
        self.s[self.d][16] = "T"
        self.assertIn("R8", self.rules()[0])

    def test_holiday_T(self):
        self.ctx.holidays[self.d] = "Demo holiday"
        self.s[self.d][17] = "T"
        self.assertIn("R8", self.rules()[0])

    def test_fixed_vs_soft(self):
        r = {
            "id": 1,
            "day": self.d,
            "employee_id": 16,
            "kind": "FIXED",
            "code": "DT",
            "status": "APPROVED",
        }
        self.ctx.requests = [r]
        self.assertIn("R9", self.rules()[0])
        r["kind"] = "PREFER"
        self.assertNotIn("R9", self.rules()[0])

    def test_lock(self):
        self.assertIn("R10", self.rules(locked_cells={(self.d, 16): "DT"})[0])

    def test_outside_scope(self):
        self.s["2027-03-03"] = {}
        self.assertIn("R10", self.rules()[0])

    def test_missing_history(self):
        self.ctx.boundary["2027-02-28"] = {}
        self.ctx.boundary_sources["2027-02-28"] = "MISSING"
        self.assertEqual(validate(self.ctx, self.s).status, "INCOMPLETE")

    def test_required_future(self):
        self.assertIn("BOUNDARY", self.rules(require_future=True)[1])

    def test_future_chain(self):
        self.ctx.boundary["2027-03-03"] = self.s[self.d].copy()
        self.ctx.boundary_sources["2027-03-03"] = "SEED"
        self.assertIn("R3", self.rules()[0])

    def test_future_transition(self):
        self.ctx.boundary["2027-03-03"] = self.s[self.d].copy()
        self.ctx.boundary["2027-03-03"][11] = "1"
        self.ctx.boundary_sources["2027-03-03"] = "SEED"
        self.assertIn("R4", self.rules()[0])

    def test_non_mutating(self):
        ctx, s = deepcopy(self.ctx), deepcopy(self.s)
        validate(self.ctx, self.s)
        self.assertEqual(self.ctx, ctx)
        self.assertEqual(self.s, s)
