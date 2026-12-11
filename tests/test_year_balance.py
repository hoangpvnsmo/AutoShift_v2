"""Effective-month accounting and independent CP/forecast parity for YEAR BALANCE."""

import pytest
from ortools.sat.python import cp_model

from autoshift.fixtures import demo_context
from autoshift.metrics.annual_ot_gate import annual_rows, task_minutes
from autoshift.metrics.balance_work import prepare_balance
from autoshift.metrics.participation import fair_rows
from autoshift.metrics.participation_monthly import monthly_spec
from autoshift.metrics.year_forecast import forecast
from autoshift.rules.definitions import active_staff
from autoshift.solver.year_allocation import compile_allocation
from autoshift.workflows.replan_inputs import apply_changes
from autoshift.workflows.year_balance import remaining_context


def accounting_case():
    """Count fixture only; hard-feasible end-to-end cases use run_year_balance_scenarios."""
    ctx = demo_context(shift_count=13)
    changes = [
        dict(
            employee_id=i,
            name=f"New {i}",
            role="SHIFT",
            leader=False,
            can_night=True,
            can_morning=True,
            can_afternoon=True,
            effective_from=start,
        )
        for i, start in ((22, "2027-07-01"), (23, "2027-10-01"))
    ]
    ctx = apply_changes(ctx, changes, "2027-07-01")
    roster = {d: {i: "OFF" for i in active_staff(ctx.staff[d])} for d in ctx.days}
    for day, code in (
        ("2027-07-02", "CT"),
        ("2027-07-05", "1"),
        ("2027-09-04", "2"),
        ("2027-10-08", "3"),
    ):
        roster[day][22] = code
    roster["2027-10-15"][23] = "1"
    ctx.overtime_entries = [
        dict(employee_id=22, day=d, minutes=v, status=status)
        for d, v, status in (
            ("2027-07-10", 120, "CONFIRMED"),
            ("2027-10-10", 60, "CONFIRMED"),
            ("2027-10-11", 999, "DRAFT"),
        )
    ]
    return ctx, roster


@pytest.mark.parametrize("start", [4, 7, 10, 12])
def test_joiner_history_quota_and_forecast_match_pinned_cp(start):
    ctx, roster = accounting_case()
    plan = prepare_balance(ctx, roster, start)
    assert plan["active_months"][22] == [f"2027-{m:02}" for m in range(7, 13)]
    assert plan["standard"][22] == sum(
        ctx.standard_work[m][22] for m in plan["active_months"][22]
    )
    assert plan["past_work"][22] == {4: 0, 7: 0, 10: 3, 12: 4}[start]
    assert plan["total"][22] == {4: 0, 7: 0, 10: 195, 12: 285}[start]
    local = remaining_context(ctx, roster, f"2027-{start:02}-01")
    model = cp_model.CpModel()
    # Fixed assignments isolate accounting from search quality and hard rules.
    x = {
        (d, i, c): model.NewConstant(1)
        for d in local.days
        for i, c in roster[d].items()
    }
    live = compile_allocation(model, x, local, ctx, plan, 480, 480)
    for v in live["allocation"].values():
        model.Add(v == 0)
    solver = cp_model.CpSolver()
    assert solver.Solve(model) == cp_model.OPTIMAL
    report = forecast(ctx, roster, plan)
    assert report["people"][22]["annual_q_minutes"] == 2205  # 4*480 + 45+30+30 + 120+60
    assert report["people"][23]["annual_q_minutes"] == 525
    independent = annual_rows(
        ctx, roster, task_minutes(ctx, {}, local.start), plan["ids"]
    )
    for i in plan["ids"]:
        assert solver.Value(live["annual_q"][i]) == independent[i]["total_minutes"]
        assert (
            report["people"][i]["annual_standard_minutes"]
            == independent[i]["standard_minutes"]
        )
    for name in ("EXCESS", "YEAR_EXCESS", "MONTH_EXCESS", "OT_CARRY"):
        assert solver.Value(live["expressions"][name]) == report["scores"][name]
    for m in plan["future"]:
        for i in plan["ids"]:
            assert (
                solver.Value(live["earned"][m, i])
                == report["ledger"][m][i]["earned_forecast"]
            )
            assert (
                solver.Value(live["closing"][m, i]) == report["ledger"][m][i]["closing"]
            )
    if start <= 7:
        assert report["ledger"]["2027-07"][22]["opening"] == 0
        assert report["ledger"]["2027-08"][22]["opening"] == 165


def test_joiner_historical_correction_starts_at_actual_join_date():
    ctx, roster = accounting_case()
    for cut, expected_past in (("2027-07-01", 0), ("2027-10-01", 92)):
        tasks = task_minutes(ctx, {}, cut)
        _, rows, scale = fair_rows(ctx, roster, cut, tasks)
        spec = monthly_spec(ctx, roster, roster, cut, tasks, rows, scale)
        assert spec["history"][22]["days"] == expected_past
        if not expected_past:
            assert all(
                v[22] == {"work": 0, "night": 0} for v in spec["corrections"].values()
            )


def test_active_missing_quota_and_partial_join_month_are_rejected():
    ctx, roster = accounting_case()
    del ctx.standard_work["2027-10"][22]
    with pytest.raises(ValueError, match="explicit quota"):
        prepare_balance(ctx, roster, 7)
    ctx, roster = accounting_case()
    for d in ctx.days:
        if "2027-07-01" <= d < "2027-07-15":
            del ctx.staff[d][22]
            del roster[d][22]
    with pytest.raises(ValueError, match="full active months"):
        prepare_balance(ctx, roster, 7)


def test_ot_cannot_be_used_before_joining_or_in_earning_month():
    ctx, roster = accounting_case()
    plan = prepare_balance(ctx, roster, 4)
    allocation = {m: dict.fromkeys(plan["ids"], 0) for m in plan["future"]}
    allocation["2027-07"][22] = 1
    with pytest.raises(ValueError, match="next-month availability"):
        forecast(ctx, roster, plan, allocation)
    plan["opening_ot_minutes"] = dict.fromkeys(plan["ids"], 480)
    allocation["2027-07"][22] = 0
    allocation["2027-06"][22] = 1
    with pytest.raises(ValueError, match="outside SHIFT participation"):
        forecast(ctx, roster, plan, allocation)


def test_planning_credit_conserves_ot_and_is_not_added_to_annual_q():
    ctx, roster = accounting_case()
    plan = prepare_balance(ctx, roster, 10)
    local = remaining_context(ctx, roster, "2027-10-01")
    model = cp_model.CpModel()
    x = {
        (d, i, c): model.NewConstant(1)
        for d in local.days
        for i, c in roster[d].items()
    }
    live = compile_allocation(model, x, local, ctx, plan, 480, 480)
    allocation = {m: dict.fromkeys(plan["ids"], 0) for m in plan["future"]}
    allocation["2027-10"][22] = 60
    for (m, i), v in live["allocation"].items():
        model.Add(v == allocation[m][i])
    solver = cp_model.CpSolver()
    assert solver.Solve(model) == cp_model.OPTIMAL
    report = forecast(ctx, roster, plan, allocation)
    assert report["people"][22]["annual_q_minutes"] == 2205
    assert solver.Value(live["annual_q"][22]) == 2205
    assert report["ledger"]["2027-10"][22] == dict(
        opening=195, earned_forecast=90, allocated_plan=60, closing=225
    )
    assert solver.Value(live["closing"]["2027-10", 22]) == 225


@pytest.mark.parametrize("month,opening", [("2027-06", 480), ("2027-07", 0)])
def test_cp_rejects_credit_before_joining_and_before_ot_is_available(month, opening):
    ctx, roster = accounting_case()
    plan = prepare_balance(ctx, roster, 4)
    plan["opening_ot_minutes"] = dict.fromkeys(plan["ids"], opening)
    local = remaining_context(ctx, roster, "2027-04-01")
    model = cp_model.CpModel()
    x = {
        (d, i, c): model.NewConstant(1)
        for d in local.days
        for i, c in roster[d].items()
    }
    live = compile_allocation(model, x, local, ctx, plan, 480, 480)
    model.Add(live["allocation"][month, 22] == 1)
    assert cp_model.CpSolver().Solve(model) == cp_model.INFEASIBLE


def test_admin_history_is_basic_work_without_shift_ot():
    ctx, roster = accounting_case()
    # An existing ADMIN later becomes SHIFT. ADMIN support never earns SHIFT OT.
    roster["2027-01-04"][17] = "2"
    ctx = apply_changes(ctx, [dict(employee_id=17, role="SHIFT")], "2027-10-01")
    plan = prepare_balance(ctx, roster, 10)
    assert plan["past_work"][17] == 1
    assert plan["shift_ot"][17] == 0
    report = forecast(ctx, roster, plan)
    assert report["people"][17]["annual_q_minutes"] == 480
    assert plan["active_months"][17] == sorted(ctx.months)


def test_future_role_change_and_leaving_have_no_ot_credit_outside_shift_months():
    ctx, roster = accounting_case()
    ctx = apply_changes(
        ctx,
        [dict(employee_id=22, role="ADMIN"), dict(employee_id=23, role="INACTIVE")],
        "2027-12-01",
    )
    for d in ctx.days:
        if d >= "2027-12-01":
            del roster[d][23]
    plan = prepare_balance(ctx, roster, 7)
    assert "2027-12" not in plan["shift_months"][22]
    assert "2027-12" not in plan["active_months"][23]
    report = forecast(ctx, roster, plan)
    assert 22 not in report["monthly_q"]["2027-12"]
    assert 23 not in report["monthly_q"]["2027-12"]
    allocation = {m: dict.fromkeys(plan["ids"], 0) for m in plan["future"]}
    allocation["2027-12"][22] = 1
    with pytest.raises(ValueError, match="outside SHIFT participation"):
        forecast(ctx, roster, plan, allocation)
