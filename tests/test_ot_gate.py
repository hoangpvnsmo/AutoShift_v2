"""Annual OT gate regressions: pure arithmetic and fixed-roster CP constraints.

The controlled fixture isolates the ledger; active ADMIN permissions are tested
separately in test_objectives85. No retired optimizer is imported.
"""

from copy import deepcopy
from datetime import date
import unittest
from ortools.sat.python import cp_model
from autoshift.fixtures import demo_context
from autoshift.metrics.annual_ot_gate import (
    annual_comparison,
    annual_rows,
    task_minutes,
    make_gate,
    audit_gate,
)
from autoshift.solver.annual_ot_gate import compile_gate
from autoshift.solver.constraints import build_model
from autoshift.workflows.year_balance import remaining_context
from autoshift.workflows.replan_inputs import apply_changes
from autoshift.rules import validate


def fixed_roster(day):
    rows = {i: "OFF" for i in range(1, 22)}
    idx = date.fromisoformat(day).toordinal() % 4
    for shift, group in enumerate(((1, 2, 7, 8), (3, 4, 9, 10), (5, 6, 11, 12)), 1):
        rows.update({i: str(shift) for j, i in enumerate(group) if j != idx})
    if date.fromisoformat(day).weekday() < 5:
        rows.update({i: "T" for i in range(17, 22)})
    return rows


def sample():
    ctx = demo_context(holidays=False, shift_count=16)
    ctx.requests = []
    ctx.demands["2027-03-15"][2]["min_staff"] = 3
    for d in ctx.boundary:
        if d < ctx.start:
            ctx.boundary[d] = fixed_roster(d)
    return ctx, {d: fixed_roster(d) for d in ctx.days}


def controlled_year(basic=250):
    """Hard-feasible CT/shift fixture: 80 morning shifts = exactly 5 OT workdays.
    Other basic work is explicit approved CT. Never production data.
    """
    ctx, s = sample()
    morning = [d for k, d in enumerate(ctx.days) if k % 4 == 0][:80]
    for d in morning:
        donor = next(i for i in (9, 10) if s[d][i] == "2")
        s[d][donor] = "OFF"
        s[d][13] = "2"
    for k, d in enumerate([d for d in ctx.days if d not in morning][: basic - 80]):
        s[d][13] = "CT"
        ctx.requests.append(
            {
                "id": 2000 + k,
                "day": d,
                "employee_id": 13,
                "kind": "FIXED",
                "code": "CT",
                "status": "APPROVED",
                "weight": 1,
            }
        )
    assert validate(ctx, s).valid, validate(ctx, s).to_dict()
    return ctx, s


def pinned_case(ctx, base, final, allocation=0, cut="2027-07-01"):
    tasks = task_minutes(ctx, {}, cut)
    ids = sorted(i for i, p in ctx.staff[cut].items() if p["role"] == "SHIFT")
    gate = make_gate(ctx, base, cut, tasks, ids)
    local = remaining_context(ctx, base, cut)
    model, x, p = build_model(
        local, {(d, i): c for d in local.days for i, c in final[d].items()}
    )
    compiled = compile_gate(
        model, x, local, ctx, base, tasks, gate, {"2027-12": {13: allocation}}
    )
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 15
    solver.parameters.num_search_workers = 2
    code = solver.Solve(model)
    return code, solver, compiled, gate, tasks


class AnnualGateArithmeticTests(unittest.TestCase):
    def test_250_plus_5_is_below_261(self):
        r = annual_comparison(250 * 480, 5 * 480, 261 * 480)
        self.assertEqual(r["total_minutes"], 255 * 480)
        self.assertEqual(r["difference_minutes"], -6 * 480)
        self.assertEqual(r["eligible_relief_minutes"], 0)

    def test_equal_standard_has_no_relief(self):
        self.assertEqual(
            annual_comparison(250 * 480, 11 * 480, 261 * 480)[
                "eligible_relief_minutes"
            ],
            0,
        )

    def test_only_surplus_not_all_ot(self):
        self.assertEqual(
            annual_comparison(260 * 480, 5 * 480, 261 * 480)["eligible_relief_minutes"],
            4 * 480,
        )
        self.assertEqual(
            annual_comparison(250 * 480, 15 * 480, 261 * 480)[
                "eligible_relief_minutes"
            ],
            4 * 480,
        )

    def test_personal_quota_and_new_joiner(self):
        ctx, s = sample()
        ctx.standard_work["2027-03"][5] = (
            20  # Explicit personal exception; not a demo default.
        )
        n = apply_changes(
            ctx,
            [
                {
                    "employee_id": 22,
                    "name": "New",
                    "role": "SHIFT",
                    "leader": False,
                    "can_night": True,
                    "can_morning": True,
                    "can_afternoon": True,
                }
            ],
            "2027-07-01",
        )
        for d in s:
            if d >= "2027-07-01":
                s[d][22] = "OFF"
        rows = annual_rows(n, s, task_minutes(n, {}, "2027-07-01"), (5, 22))
        self.assertEqual(rows[5]["standard_minutes"], 258 * 480)
        self.assertEqual(
            rows[22]["standard_minutes"],
            480 * sum(n.standard_work[m][22] for m in n.months if m >= "2027-07"),
        )
        self.assertLess(rows[22]["standard_minutes"], 261 * 480)

    def test_admin_history_counts_basic_but_not_shift_ot(self):
        ctx, s = sample()
        n = apply_changes(ctx, [{"employee_id": 17, "role": "SHIFT"}], "2027-12-01")
        for d in s:
            if d >= "2027-12-01":
                s[d][17] = "OFF"
        r = annual_rows(n, s, task_minutes(n, {}, "2027-12-01"), (17,))[17]
        self.assertEqual(
            r["basic_minutes"],
            480 * sum(s[d][17] == "T" for d in s if d < "2027-12-01"),
        )
        self.assertEqual(r["standard_minutes"], 261 * 480)
        self.assertEqual(r["ot_minutes"], 0)


class AnnualGateSolverTests(unittest.TestCase):
    def test_below_standard_records_ot_but_blocks_allocation(self):
        ctx, s = controlled_year(250)
        code, solver, compiled, g, tasks = pinned_case(ctx, s, s, allocation=1)
        self.assertEqual(g["people"][13]["total_minutes"], 255 * 480)
        self.assertEqual(g["people"][13]["ot_minutes"], 5 * 480)
        self.assertEqual(code, cp_model.INFEASIBLE)
        audit = audit_gate(ctx, s, "2027-07-01", tasks, g, {})
        self.assertEqual(audit["people"][13]["eligibility"], "NO_ANNUAL_SURPLUS")

    def test_under_standard_cannot_be_released_to_extra_admin(self):
        ctx, s = controlled_year(250)
        f = deepcopy(s)
        d = next(d for d in ctx.days if d >= "2027-07-01" and s[d][13] == "2")
        f[d][13] = "OFF"
        f[d][17] = "2"
        self.assertTrue(validate(ctx, f).valid)
        code, _, _, g, t = pinned_case(ctx, s, f)
        self.assertEqual(code, cp_model.INFEASIBLE)
        with self.assertRaisesRegex(ValueError, "below protected"):
            audit_gate(ctx, f, "2027-07-01", t, g, {})

    def test_shift_transfer_under_standard_is_still_allowed(self):
        ctx, s = controlled_year(250)
        f = deepcopy(s)
        d = next(d for d in ctx.days if d >= "2027-07-01" and s[d][13] == "2")
        f[d][13] = "OFF"
        f[d][14] = "2"
        self.assertTrue(validate(ctx, f).valid)
        code, _, _, g, t = pinned_case(ctx, s, f)
        self.assertIn(code, (cp_model.OPTIMAL, cp_model.FEASIBLE))
        self.assertEqual(audit_gate(ctx, f, "2027-07-01", t, g, {})["final_admin"], 0)

    def test_260_plus_5_does_not_charge_relief_twice(self):
        ctx, s = controlled_year(260)
        f = deepcopy(s)
        ds = [
            d for d in ctx.days if "2027-07-01" <= d < "2027-11-01" and s[d][13] == "2"
        ][:3]
        for d in ds:
            f[d][13] = "OFF"
            f[d][17] = "2"
        self.assertTrue(validate(ctx, f).valid)
        code, solver, compiled, g, t = pinned_case(ctx, s, f, 3 * 480)
        self.assertIn(code, (cp_model.OPTIMAL, cp_model.FEASIBLE))
        r = audit_gate(ctx, f, "2027-07-01", t, g, {"2027-12": {13: 3 * 480}})[
            "people"
        ][13]
        self.assertEqual(r["eligible_relief_minutes"], 4 * 480)
        self.assertEqual(r["allocated_minutes"], 3 * 480)
        self.assertEqual(r["ot_minutes"], 5 * 480 - 3 * 30)
        self.assertEqual(
            r["difference_minutes"], 390
        )  # 0.8125 workdays, not another allocation ceiling
        self.assertEqual(solver.Value(compiled["annual"][13]), r["total_minutes"])

    def test_live_ot_prevents_four_morning_releases(self):
        ctx, s = controlled_year(260)
        f = deepcopy(s)
        ds = [d for d in ctx.days if d >= "2027-07-01" and s[d][13] == "2"][:4]
        for d in ds:
            f[d][13] = "OFF"
            f[d][17] = "2"
        self.assertTrue(validate(ctx, f).valid)
        code, _, _, _, _ = pinned_case(ctx, s, f, 0)
        self.assertEqual(code, cp_model.INFEASIBLE)  # 265 - 4*1.0625 =260.75 <261

    def test_allocation_requires_real_basic_release(self):
        ctx, s = controlled_year(260)
        code, _, _, _, _ = pinned_case(ctx, s, s, 480)
        self.assertEqual(code, cp_model.INFEASIBLE)

    def test_all_below_standard_forbids_extra_admin(self):
        ctx, s = controlled_year(250)
        for m in ctx.standard_work:
            for i in range(1, 17):
                ctx.standard_work[m][i] += 10
        f = deepcopy(s)
        d = next(d for d in s if d >= "2027-07-01" and s[d][13] == "2")
        f[d][13] = "OFF"
        f[d][17] = "2"
        code, _, _, g, _ = pinned_case(ctx, s, f)
        self.assertEqual(g["additional_admin_limit"], 0)
        self.assertEqual(code, cp_model.INFEASIBLE)
