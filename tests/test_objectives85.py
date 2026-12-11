"""Business contracts and independent CP/scorer parity for the shared 8.5 goals."""

from copy import deepcopy
from pathlib import Path
import json
import pytest
from ortools.sat.python import cp_model
from autoshift.fixtures import demo_context
from autoshift.rules.demo import example
from autoshift.rules import validate
from autoshift.rules.admin_policy import activate_admin_policy
from autoshift.rules.definitions import can_assign_shift
from autoshift.snapshots import load_snapshot, save_snapshot, add_external_tasks
from autoshift.metrics.holiday import holiday_spec
from autoshift.metrics.annual_ot_gate import annual_comparison, task_minutes
from autoshift.metrics.participation import fair_rows, annual_scores
from autoshift.solver.constraints import build_model
from autoshift.solver.projection import compile_projection
from autoshift.solver.excess import compile_excess
from autoshift.metrics.excess import score_excess
from autoshift.solver.engine import solve_prepared
from autoshift.solver.objective_registry import OBJECTIVES, validate_public_order
from autoshift.workflows.objective_policy import expand_order
from autoshift.workflows.replan_inputs import apply_changes
from autoshift.workflows.fresh import run_fresh
from autoshift.workflows.repair import run_repair, run_tet_repair

FIXTURE = Path(__file__).parent / "fixtures/january_valid.json"


def test_holiday_keep_counts_virtual_off_for_joiners_and_leavers():
    from autoshift.metrics.holiday import holiday_score
    from autoshift.solver.holiday import holiday_expressions

    ctx, roster = load_snapshot(FIXTURE, full_year=False)
    day = ctx.start
    ctx.holidays = {day: "test-event"}
    reference = deepcopy(roster)
    duty_id = next(i for i, c in roster[day].items() if c in ("1", "2", "3"))
    off_id = next(i for i, c in roster[day].items() if c == "OFF")
    reference[day].pop(duty_id)  # New employee's duty is a change.
    reference[day].pop(off_id)  # New employee's OFF is unchanged.
    reference[day][99] = "OFF"  # Removed employee's OFF is unchanged.
    reference[day][100] = "2"  # Removed employee's duty is a change.
    x = {(d, i, c): 1 for d, row in roster.items() for i, c in row.items()}
    model = cp_model.CpModel()
    expr = holiday_expressions(model, x, ctx, reference)
    solver = cp_model.CpSolver()
    assert solver.Solve(model) == cp_model.OPTIMAL
    assert solver.Value(expr["HOLIDAY_KEEP"]) == 2
    assert holiday_score(ctx, roster, reference)["HOLIDAY_KEEP"] == 2


def test_public_catalogue_has_no_old_aliases():
    assert not set(OBJECTIVES) & {
        "E02",
        "O03",
        "E07",
        "O02",
        "S01",
        "FAIR_NIGHT",
        "YEAR_NIGHT_FINE",
        "OT_ANNUAL_EXCESS",
    }
    for n in (
        "NIGHT_YEAR",
        "NIGHT_MONTH",
        "WORK_YEAR",
        "WORK_MONTH",
        "ADMIN_FAIR",
        "STABILITY",
    ):
        assert n in OBJECTIVES


def test_stability_is_an_ordered_vector():
    assert expand_order(("NIGHT_MONTH", "STABILITY", "ADMIN_USE")) == (
        "NIGHT_MONTH",
        "EDIT_COUNT",
        "EDIT_CLUSTER",
        "EDIT_DAILY",
        "ADMIN_USE",
    )
    with pytest.raises(ValueError):
        expand_order(("STABILITY", "STABILITY"))
    with pytest.raises(ValueError):
        validate_public_order(("E02",))


@pytest.mark.parametrize(
    "order",
    [
        ("NIGHT_MONTH", "WORK_MONTH"),
        ("WORK_MONTH", "NIGHT_MONTH"),
        ("MIX_YEAR", "MIX_MONTH", "NIGHT_YEAR"),
        ("WEEKEND_FAIR", "REST_ISOLATED", "REST_WEEKEND", "ROTATION", "PREFERENCES"),
    ],
)
def test_live_projection_parity_and_reordering_without_baseline(order):
    ctx, roster = example()
    locks = {(d, i): c for d, row in roster.items() for i, c in row.items()}
    model, x, p = build_model(ctx, locks)
    bundle = compile_projection(model, x, ctx, p, order=order)
    out = solve_prepared(
        ctx,
        model,
        x,
        bundle["expressions"],
        bundle["names"],
        scales=bundle["scales"],
        time_limit=10,
        workers=1,
        initial_schedule=roster,
        verify_seed=True,
        tighten=True,
        candidate_check=bundle["check"],
        continue_on_feasible=True,
        locked_cells=locks,
    )
    assert out.schedule is not None, out.message
    assert [s["name"] for s in out.stages if s["name"] != "HARD"] == list(
        expand_order(order)
    )
    assert out.validation["valid"]


@pytest.mark.parametrize(
    "order", [("EXCESS",), ("OT_PLAN_EXCESS",), ("STABILITY",), ("E02",)]
)
def test_missing_inputs_rejected_before_solve(order, monkeypatch):
    ctx, _ = load_snapshot(FIXTURE, full_year=False)

    def forbidden(*a, **kw):
        raise AssertionError("solver must not run")

    monkeypatch.setattr("autoshift.workflows.fresh.solve_prepared", forbidden)
    with pytest.raises(ValueError):
        run_fresh(ctx, order=order, time_limit=10)


def test_common_excess_positive_parts_and_units():
    annual = {1: (1000, 900, 10000), 2: (800, 900, 10000)}
    monthly = {(7, 1): (500, 480, 10000), (7, 2): (400, 480, 10000)}
    model = cp_model.CpModel()
    expr = compile_excess(model, annual, monthly)
    solver = cp_model.CpSolver()
    assert solver.Solve(model) == cp_model.OPTIMAL
    scored = score_excess(
        {i: (a, b) for i, (a, b, c) in annual.items()},
        {i: (a, b) for i, (a, b, c) in monthly.items()},
    )
    assert {n: solver.Value(v) for n, v in expr.items()} == scored
    assert scored["EXCESS"] == 120


@pytest.mark.parametrize(
    "basic,ot,standard,eligible",
    [(250, 5, 261, 0), (250, 15, 261, 4), (261, 5, 261, 5)],
)
def test_ot_relief_only_above_annual_standard(basic, ot, standard, eligible):
    assert (
        annual_comparison(basic * 480, ot * 480, standard * 480)[
            "eligible_relief_minutes"
        ]
        == eligible * 480
    )


def test_holiday_remainder_and_admin_capacity_unchanged():
    ctx = activate_admin_policy(
        demo_context(holidays=True, shift_count=13), "2027-01-01"
    )
    spec = holiday_spec(ctx)
    assert spec["H01"]["admin_target"] == 5  # 27=18*1+9; all 9 remainder go to SHIFT.
    assert spec["H05"]["admin_target"] == 0  # A single 9-slot day fits inside 13 SHIFT.
    assert spec["H02"]["admin_target"] == 15  # 63=18*3+9.
    assert {20, 21}.issubset(spec["H02"]["admins"])
    assert not ctx.staff["2027-02-04"][20]["admin_support"]
    assert ctx.staff["2027-02-04"][20]["admin_holiday_support"]


def test_admin_night_holiday_only_and_weekend_hard_rule():
    ctx = activate_admin_policy(
        demo_context(holidays=True, shift_count=13), "2027-01-01"
    )

    def allowed(day, i, code):
        return can_assign_shift(
            ctx.staff[day][i], code, day, ctx.months[day[:7]]["rules"]
        )

    assert allowed("2027-01-01", 17, "1")
    assert allowed("2027-01-02", 20, "1")
    assert not allowed("2027-01-04", 17, "1")
    assert not allowed("2027-01-09", 17, "2")
    assert allowed("2027-04-05", 20, "2")
    assert not allowed("2027-04-05", 20, "1")


def test_tet_core_separate_from_normal_holidays():
    ctx = activate_admin_policy(
        demo_context(holidays=True, shift_count=13), "2027-01-01"
    )
    core = ["2027-02-04", "2027-02-05", "2027-02-06", "2027-02-07"]
    ordinary = holiday_spec(ctx, tet_core_days=core)
    special = holiday_spec(ctx, tet_core_days=core, core=True)["TET_CORE"]
    assert special["total_slots"] == 36 and set(special["base_by_id"].values()) == {2}
    assert ordinary["H02"]["total_slots"] == 27 and ordinary["H02"]["admin_target"] == 5
    assert ordinary["H01"] == holiday_spec(ctx)["H01"]
    with pytest.raises(ValueError):
        holiday_spec(ctx, tet_core_days=["2027-02-11"])


def test_new_person_has_no_historical_night_debt():
    ctx = demo_context(holidays=True, shift_count=13)
    new = apply_changes(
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
    # Counts fixture for target arithmetic only; not a candidate roster.
    roster = {
        d: {i: "OFF" for i, p in new.staff[d].items() if p["role"] != "INACTIVE"}
        for d in new.days
    }
    for d in new.days:
        for i in (1, 7, 8):
            roster[d][i] = "1"
    tasks = task_minutes(new, {}, "2027-07-01")
    _, rows, scale = fair_rows(new, roster, "2027-07-01", tasks)
    fair = annual_scores(new, roster, tasks, rows, scale)
    assert len(rows[22]) == 184
    assert all(d >= "2027-07-01" for d, p in rows[22])
    assert fair["night_deviation"][22] == pytest.approx(-184 * 3 / 14, abs=0.001)
    assert len(rows[7]) == 365
    # Removing an actual available day from a new joiner's history is never needed.
    assert all(22 not in pool for d, pool in rows[7] if d < "2027-07-01")


def test_bkd_does_not_reduce_live_entitlement():
    ctx, roster = load_snapshot(FIXTURE, full_year=False)
    changed = deepcopy(roster)
    day = next(d for d in ctx.days if roster[d][7] in ("1", "2", "3"))
    tasks = task_minutes(ctx, {}, ctx.start)
    _, rows, scale = fair_rows(ctx, roster, ctx.start, tasks)
    from autoshift.metrics.participation import person_observations

    before = person_observations(ctx, roster, tasks, 7, rows[7], scale)
    changed[day][7] = "BKD"
    after = person_observations(ctx, changed, tasks, 7, rows[7], scale)
    # The person's share stays 1/13. The shared total follows actual duty, and
    # it never becomes a placement-availability share excluding the BKD worker.
    assert after[0] < before[0]
    assert (before[1] - after[1]) * 13 == before[0] - after[0]
    assert ctx.standard_work["2027-01"][7] == 20


def test_external_ot_is_persisted_and_idempotent(tmp_path):
    ctx, roster = load_snapshot(FIXTURE, full_year=False)
    task = {"key": "test-001", "employee_id": 7, "day": "2027-01-04", "hours": 5}
    once = add_external_tasks(ctx, [task])
    twice = add_external_tasks(once, [task])
    assert len(twice.overtime_entries) == len(ctx.overtime_entries) + 1
    assert task_minutes(twice, {}, ctx.start)["2027-01-04"][7] == 300
    with pytest.raises(ValueError):
        add_external_tasks(once, [dict(task, hours=6)])
    result = {
        "context": twice.to_dict(),
        "schedule": roster,
        "validation": validate(twice, roster).to_dict(),
        "status": "FEASIBLE",
        "version": "8.5",
    }
    path = save_snapshot(result, tmp_path / "sample.json")
    loaded, _ = load_snapshot(path, full_year=False)
    assert loaded.overtime_entries[-1]["external_key"] == "test-001"


def test_snapshot_loader_rechecks_forged_validation(tmp_path):
    raw = json.loads(FIXTURE.read_text())
    raw["schedule"]["2027-01-01"]["1"] = "T"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError):
        load_snapshot(path, full_year=False)


def test_repair_no_change_preserves_all_cells():
    ctx, roster = load_snapshot(FIXTURE, full_year=False)
    out = run_repair(
        ctx,
        roster,
        month="2027-01",
        changes=[],
        as_of="2026-12-20T09:00:00+07:00",
        log=lambda r: None,
    )
    assert out["status"] == "NO_CHANGE" and out["schedule"] == roster
    assert out["changes_summary"]["changed_cells"] == 0


def test_repair_elapsed_request_is_rejected():
    ctx, roster = load_snapshot(FIXTURE, full_year=False)
    day = next(d for d in ctx.days if roster[d][7] in ("1", "2", "3"))
    out = run_repair(
        ctx,
        roster,
        month="2027-01",
        changes=[{"day": day, "employee_id": 7, "code": "BKD"}],
        as_of="2027-02-01T09:00:00+07:00",
        log=lambda r: None,
    )
    assert out["status"] == "INPUT_CONFLICT" and out["schedule"] is None


def test_tet_month_and_core_must_be_explicit():
    ctx, roster = load_snapshot(FIXTURE, full_year=False)
    with pytest.raises(ValueError):
        run_tet_repair(
            ctx,
            roster,
            month="2027-01",
            core_days=[],
            as_of="2026-12-20T09:00:00+07:00",
        )
    with pytest.raises(ValueError):
        run_tet_repair(
            ctx,
            roster,
            month="2027-01",
            core_days=["2027-02-04"],
            as_of="2026-12-20T09:00:00+07:00",
        )


def test_repair_bkd_is_legal_and_edit_budget_is_respected():
    ctx, roster = load_snapshot(FIXTURE, full_year=False)
    day = next(
        d for d in ctx.days if d > "2027-01-05" and roster[d][7] in ("1", "2", "3")
    )
    out = run_repair(
        ctx,
        roster,
        month="2027-01",
        changes=[{"day": day, "employee_id": 7, "code": "BKD"}],
        as_of="2026-12-20T09:00:00+07:00",
        time_limit=35,
        stage_seconds=4,
        hard_seconds=10,
        workers=2,
        log=lambda r: None,
    )
    assert out["schedule"] is not None, out
    assert out["schedule"][day][7] == "BKD"
    assert out["validation"]["valid"]
    assert out["changes_summary"]["changed_cells"] <= out["settings"]["base_edits"] + 2
    assert (
        out["context"]["standard_work"]["2027-01"][7] == ctx.standard_work["2027-01"][7]
    )


def test_tet_repair_uses_core_goal_and_keeps_hard_permissions():
    ctx, roster = load_snapshot(FIXTURE, full_year=False)
    out = run_tet_repair(
        ctx,
        roster,
        month="2027-01",
        core_days=["2027-01-01", "2027-01-02"],
        as_of="2026-12-20T09:00:00+07:00",
        time_limit=35,
        stage_seconds=5,
        workers=2,
        log=lambda r: None,
    )
    assert out["schedule"] is not None and out["validation"]["valid"]
    assert out["order"][0] == "TET_CORE_FAIR"
    assert out["settings"]["shift_basic_after"] <= out["settings"]["shift_basic_budget"]
    assert (
        out["result"]["scores"]["TET_CORE_FAIR"]
        <= out["before"]["scores"]["TET_CORE_FAIR"]
    )
    for d, row in out["schedule"].items():
        for i, c in row.items():
            if c in ("1", "2", "3"):
                assert can_assign_shift(
                    ctx.staff[d][i], c, d, ctx.months[d[:7]]["rules"]
                )


@pytest.mark.parametrize(
    "names,kwargs",
    [
        (("EXCESS",), {}),
        (("OT_PLAN_EXCESS",), {}),
        (("TET_CORE_FAIR",), {"reference": True, "annual_ot": True}),
        (("WORK_YEAR",), {"year_scope": False}),
        (("HOLIDAY_KEEP",), {}),
    ],
)
def test_goal_inputs_are_explicit(names, kwargs):
    from autoshift.solver.objective_registry import validate_inputs

    with pytest.raises(ValueError):
        validate_inputs(names, **kwargs)


def test_warm_seed_selection_honors_the_selected_public_priority():
    from autoshift.workflows.seed_selection import select_seed

    candidates = [
        ("reference", {"HOLIDAY_FAIR": 0, "EXCESS": 100}),
        ("ot_hint", {"HOLIDAY_FAIR": 2, "EXCESS": 0}),
    ]
    original, report = select_seed(
        candidates,
        ("HOLIDAY_FAIR", "EXCESS"),
        admissible=lambda row: None,
        evaluate=lambda row: row,
    )
    assert report["selected"] == "reference"
    relief, report = select_seed(
        candidates,
        ("EXCESS", "HOLIDAY_FAIR"),
        admissible=lambda row: None,
        evaluate=lambda row: row,
    )
    assert report["selected"] == "ot_hint"


def test_invalid_warm_seed_cannot_win_on_objective_score():
    from autoshift.workflows.seed_selection import select_seed

    def check(row):
        if row["bad"]:
            raise ValueError("OT plan exceeds actual released work")

    selected, report = select_seed(
        [("bad", {"bad": True, "EXCESS": 0}), ("valid", {"bad": False, "EXCESS": 100})],
        ("EXCESS",),
        admissible=check,
        evaluate=lambda row: row,
    )
    assert report["selected"] == "valid"
    assert report["candidates"][0]["admissible"] is False


def test_priority_hint_combines_preference_with_zero_night_bands_without_locking_main():
    from autoshift.metrics.monthly_fairness import MonthlyPolicy
    from autoshift.workflows.seed_selection import combine_with_night_bands

    ctx, roster = example()
    for day in ctx.days:
        for i, person in ctx.staff[day].items():
            if person["role"] == "ADMIN":
                roster[day][i] = "T"
    ctx.requests.append(
        {
            "id": 999,
            "day": ctx.start,
            "employee_id": 7,
            "kind": "AVOID",
            "code": "1",
            "status": "APPROVED",
            "weight": 1,
        }
    )
    model, x, p = build_model(ctx)
    names = ("PREFERENCES", "NIGHT_YEAR", "NIGHT_MONTH")
    bundle = compile_projection(
        model, x, ctx, p, order=names, policy=MonthlyPolicy.create(1, 5, 1, 5)
    )

    def evaluate(full):
        return bundle["evaluate"](full)["scores"]

    def admissible(full):
        if not validate(ctx, full).valid:
            raise ValueError("invalid calendar")

    before = evaluate(roster)
    assert (
        before["PREFERENCES"] == 1
        and before["NIGHT_YEAR"] == before["NIGHT_MONTH"] == 0
    )
    constraints = len(model.Proto().constraints)
    improved, report = combine_with_night_bands(
        model,
        x,
        ctx,
        roster,
        names,
        bundle["expressions"],
        bundle["scales"],
        evaluate=evaluate,
        admissible=admissible,
        reference={},
        locks={},
        seconds=8,
        workers=1,
        log=lambda r: None,
    )
    assert evaluate(improved)["PREFERENCES"] == 0
    assert evaluate(improved)["NIGHT_YEAR"] == evaluate(improved)["NIGHT_MONTH"] == 0
    assert len(model.Proto().constraints) == constraints
    assert report["protected_zero_goals"] == ["NIGHT_YEAR", "NIGHT_MONTH"]


def test_priority_hint_keeps_attained_nonzero_night_bounds_on_clone():
    from autoshift.metrics.monthly_fairness import MonthlyPolicy
    from autoshift.workflows.seed_selection import combine_with_night_bands

    ctx, roster = example()
    for day in ctx.days:
        for i, person in ctx.staff[day].items():
            if person["role"] == "ADMIN":
                roster[day][i] = "T"
    ctx.requests.append(
        {
            "id": 999,
            "day": ctx.start,
            "employee_id": 7,
            "kind": "AVOID",
            "code": "1",
            "status": "APPROVED",
            "weight": 1,
        }
    )
    model, x, p = build_model(ctx)
    names = ("PREFERENCES", "NIGHT_YEAR", "NIGHT_MONTH")
    bundle = compile_projection(
        model, x, ctx, p, order=names, policy=MonthlyPolicy.create(1, 0, 1, 0)
    )

    def evaluate(full):
        return bundle["evaluate"](full)["scores"]

    before = evaluate(roster)
    assert before["NIGHT_YEAR"] > 0 and before["NIGHT_MONTH"] > 0
    improved, report = combine_with_night_bands(
        model,
        x,
        ctx,
        roster,
        names,
        bundle["expressions"],
        bundle["scales"],
        evaluate=evaluate,
        admissible=lambda r: None,
        reference={},
        locks={},
        seconds=8,
        workers=1,
        log=lambda r: None,
    )
    after = evaluate(improved)
    assert after["PREFERENCES"] == 0
    for name in ("NIGHT_YEAR", "NIGHT_MONTH"):
        assert after[name] <= before[name]
        assert report["protected_hint_bounds"][name] == before[name]


def test_new_off_cells_are_not_counted_as_schedule_changes():
    from autoshift.reporting.audit import audit_schedule

    ctx, before = load_snapshot(FIXTURE, full_year=False)
    new = apply_changes(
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
        "2027-01-01",
    )
    after = {d: {**row, 22: "OFF"} for d, row in before.items()}
    audit = audit_schedule(new, after, before=before)
    assert audit["validation"]["valid"]
    assert audit["changed_cells"] == 0 and audit["affected_people"] == 0
    assert audit["compared_cells"] == 31 * 19


def test_holiday_event_across_months_keeps_immutable_neighbor_days_in_score():
    from autoshift.solver.holiday import holiday_expressions

    ctx = activate_admin_policy(
        demo_context(holidays=True, shift_count=13), "2027-01-01"
    )
    reference = {
        d: {i: "OFF" for i, p in ctx.staff[d].items() if p["role"] != "INACTIVE"}
        for d in ctx.days
    }
    for d in ctx.days:
        for code, ids in [("1", (1, 7, 8)), ("2", (2, 9, 10)), ("3", (3, 11, 12))]:
            for i in ids:
                reference[d][i] = code
    selected = ["2027-04-30"]
    spec = holiday_spec(ctx, event_days=selected)
    assert set(spec) == {"H04"} and spec["H04"]["total_slots"] == 36
    assert spec["H04"]["admin_target"] == 10
    model = cp_model.CpModel()
    x = {
        (selected[0], i, code): model.NewConstant(1)
        for i, code in reference[selected[0]].items()
    }
    expr = holiday_expressions(model, x, ctx, reference, event_days=selected)
    solver = cp_model.CpSolver()
    assert solver.Solve(model) == cp_model.OPTIMAL
    from autoshift.metrics.holiday import holiday_score

    score = holiday_score(ctx, reference, reference, event_days=selected)
    assert solver.Value(expr["HOLIDAY_FAIR"]) == score["HOLIDAY_FAIR"]
    assert score["HOLIDAY_FAIR"] >= 730


def test_structural_hint_respects_a_leading_holiday_goal_without_locking_main():
    from autoshift.workflows.structural_baseline import structural_baseline
    from autoshift.metrics.holiday import holiday_score

    ctx, roster = load_snapshot(FIXTURE, full_year=False)
    model, x, p = build_model(ctx)
    original_size = len(model.Proto().constraints)
    selected, report = structural_baseline(
        model,
        x,
        ctx,
        roster,
        roster,
        locked={},
        first_goal="HOLIDAY_FAIR",
        full_ctx=ctx,
        full_reference=roster,
        stage_seconds=5,
        time_limit=30,
        workers=2,
        stabilize_edits=True,
        log=lambda r: None,
    )
    assert holiday_score(ctx, selected)["HOLIDAY_FAIR"] == 0
    assert report["stages"][1]["name"] == "HOLIDAY_FAIR"
    assert len(model.Proto().constraints) == original_size


def test_only_selected_band_goals_determine_target_status():
    from autoshift.solver.objective_registry import unmet_targets

    scores = {
        "EXCESS": 0,
        "WORK_MONTH": 0,
        "NIGHT_YEAR": 0,
        "MIX_MONTH": 100,
        "MONTH_BAND_TOTAL": 100,
    }
    assert unmet_targets(scores, ("EXCESS", "WORK_MONTH", "NIGHT_YEAR")) == {}
    assert unmet_targets({**scores, "NIGHT_YEAR": 2}, ("NIGHT_YEAR",)) == {
        "NIGHT_YEAR": 2
    }
