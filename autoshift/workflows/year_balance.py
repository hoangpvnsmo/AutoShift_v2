"""8.5: coupled OT forecast, ADMIN fairness, change density.

An incumbent repair neighborhood is optimized over the whole remaining horizon.
The allocator is a live projection of day variables, not a detached promise.
No blanket early-month penalty, no SQL writes, no automatic OT consumption.
"""

from autoshift.rules.admin_policy import activate_admin_policy
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from math import floor
from time import monotonic

from autoshift.metrics import calculate_metrics, resource_counts
from autoshift.metrics.balance_work import prepare_balance, MINUTES
from autoshift.metrics.admin_support import support_profile, score_support
from autoshift.metrics.change_density import score_density
from autoshift.metrics.year_forecast import forecast
from autoshift.rules import validate
from autoshift.rules.definitions import SHIFTS
from autoshift.solver.constraints import build_model
from autoshift.solver.engine import solve_prepared
from autoshift.solver.admin_objectives import admin_expressions, density_expressions
from autoshift.solver.year_allocation import compile_allocation
from .annual import history_length, offset
from .schedule_utils import fixed_cells
from .schedule_utils import changes
from .balance_seed import live_seed
from .year_balance_warm_start import refine_live_seed
from autoshift.metrics.annual_ot_gate import task_minutes, make_gate, audit_gate
from autoshift.solver.annual_ot_gate import compile_gate
from .structural_baseline import structural_baseline

from autoshift.metrics.participation import fair_rows, annual_scores
from autoshift.metrics.monthly_fairness import MonthlyPolicy
from autoshift.metrics.participation_monthly import monthly_spec, monthly_scores
from autoshift.solver.participation_fairness import compile_fairness
from .objective_policy import YEAR_BALANCE_ORDER, fairness_scales, expand_order
from autoshift.solver.objective_registry import validate_inputs

VERSION = "8.5"


def minutes(value, name):
    v = Fraction(str(value)) * MINUTES
    if v < 0 or v.denominator != 1:
        raise ValueError(f"{name} must be a nonnegative whole number of minutes")
    return int(v)


def remaining_context(ctx, reference, first):
    days = [d for d in ctx.days if d >= first]
    if not days:
        raise ValueError("Empty remaining horizon")
    edge = [offset(first, -j) for j in range(history_length(ctx), 0, -1)]
    boundary = {d: deepcopy(reference[d]) for d in edge if d in reference}
    staff = {d: deepcopy(ctx.staff[d]) for d in boundary}
    sources = {d: "YEAR_BALANCE_LOCKED_HISTORY" for d in boundary}
    for d, row in ctx.boundary.items():
        if d not in ctx.days:
            boundary[d] = deepcopy(row)
            staff[d] = deepcopy(ctx.boundary_staff[d])
            sources[d] = ctx.boundary_sources[d]
    months = {m: deepcopy(v) for m, v in ctx.months.items() if m >= first[:7]}
    configs = {
        **deepcopy(ctx.boundary_months),
        **{m: deepcopy(v) for m, v in ctx.months.items() if m < first[:7]},
    }
    return replace(
        deepcopy(ctx),
        start=days[0],
        end=days[-1],
        days=days,
        staff={d: deepcopy(ctx.staff[d]) for d in days},
        months=months,
        standard_work={m: deepcopy(ctx.standard_work[m]) for m in months},
        demands={d: deepcopy(ctx.demands[d]) for d in days},
        holidays={d: v for d, v in ctx.holidays.items() if d in days},
        requests=[deepcopy(r) for r in ctx.requests if r["day"] in days],
        overtime_entries=[
            deepcopy(r) for r in ctx.overtime_entries if r["day"] in days
        ],
        reference={d: deepcopy(reference[d]) for d in days},
        reference_versions={},
        boundary=boundary,
        boundary_staff=staff,
        boundary_sources=sources,
        boundary_months=configs,
    )


def score_candidate(
    ctx,
    reference,
    schedule,
    plan,
    allocation,
    *,
    annual_band,
    work_band,
    window_days,
    profile,
    use_limits=None,
    fairness=None,
):
    f = forecast(ctx, schedule, plan, allocation, use_limits)
    a = score_support(ctx, schedule, profile=profile)
    days = [d for d in ctx.days if d[:7] in plan["future"]]
    density = score_density(reference, schedule, days, window_days)
    s = {
        **f["scores"],
        **{
            k: a[k]
            for k in (
                "ADMIN_FAIR",
                "ADMIN_YEAR_ERROR",
                "ADMIN_MONTH_ERROR",
                "ADMIN_NIGHT_ERROR",
            )
        },
        **{k: density[k] for k in ("EDIT_COUNT", "EDIT_CLUSTER", "EDIT_DAILY")},
    }
    s["ADMIN_USE"] = sum(
        ctx.staff[d][i]["role"] == "ADMIN" and c in SHIFTS
        for d in days
        if d not in ctx.holidays
        for i, c in schedule[d].items()
    )
    from autoshift.metrics.holiday import holiday_score

    s.update(holiday_score(ctx, schedule, {d: reference[d] for d in days}))
    fair_report = None
    if fairness is not None:
        tasks, rows, scale, spec, policy = fairness
        fair_report = annual_scores(ctx, schedule, tasks, rows, scale, annual_band)
        monthly = monthly_scores(
            ctx,
            schedule,
            tasks,
            spec,
            scale,
            policy,
            fair_report["night_deviation_scaled"],
        )
        s.update(fair_report["scores"])
        s.update(monthly["scores"])
        fair_report["monthly"] = monthly
    return {
        "scores": s,
        "forecast": f,
        "fairness": fair_report,
        "admin": a,
        "density": density,
    }


def run_balance(
    ctx,
    reference,
    *,
    start_month=7,
    annual_band=1,
    work_band=1,
    workers=4,
    stage_seconds=12,
    time_limit=300,
    window_days=7,
    max_change_fraction=None,
    planning_use_limits=None,
    opening_ot_minutes=None,
    allow_shift_reassignment=False,
    seed_seconds=25,
    log=print,
    order=None,
    month_night_band=1,
    year_night_band=1,
):
    public_order = tuple(YEAR_BALANCE_ORDER if order is None else order)
    validate_inputs(public_order, reference=True, annual_ot=True)
    ORDER = expand_order(public_order)
    started = monotonic()
    if type(workers) is not int or workers < 1:
        raise ValueError("Positive integer workers required")
    if not 0 < stage_seconds < float("inf") or not 0 < time_limit < float("inf"):
        raise ValueError("Positive finite solver budgets required")
    if type(window_days) is not int or not 1 <= window_days <= 31:
        raise ValueError("window_days must be 1..31")
    if max_change_fraction is not None and not 0 <= max_change_fraction <= 1:
        raise ValueError("Invalid monthly change fraction")
    if type(allow_shift_reassignment) is not bool:
        raise ValueError("allow_shift_reassignment must be boolean")
    if not 0 <= seed_seconds < float("inf"):
        raise ValueError("Nonnegative finite seed budget required")
    year_band, month_band = (
        minutes(annual_band, "annual_band"),
        minutes(work_band, "work_band"),
    )
    if not validate(ctx, reference).valid:
        raise ValueError(
            "YEAR BALANCE requires a validated current annual or replanned schedule"
        )
    plan = prepare_balance(ctx, reference, start_month)
    if opening_ot_minutes is not None:
        if set(opening_ot_minutes) != set(plan["ids"]) or any(
            type(v) is not int or v < 0 for v in opening_ot_minutes.values()
        ):
            raise ValueError(
                "Opening OT balance requires nonnegative integer minutes for every SHIFT"
            )
        plan["opening_ot_minutes"] = dict(opening_ot_minutes)
    else:
        plan["opening_ot_minutes"] = dict(plan["total"])
    if any(
        ctx.months[m].get("v1_approved_at")
        or ctx.months[m].get("v1_id") is not None
        or ctx.months[m].get("v2_id") is not None
        for m in plan["future"]
    ):
        raise ValueError("Published month cannot be adjusted")
    for m, rows in (planning_use_limits or {}).items():
        if (
            m not in plan["future"]
            or set(rows) - set(plan["ids"])
            or any(m not in plan["shift_months"][i] for i in rows)
        ):
            raise ValueError("Planning use limit outside remaining SHIFT scope")
        if any(type(v) is not int or v < 0 for v in rows.values()):
            raise ValueError("Invalid planning use limit")
    ctx = activate_admin_policy(ctx, plan["future"][0] + "-01")
    local = remaining_context(ctx, reference, plan["future"][0] + "-01")
    old = {d: deepcopy(reference[d]) for d in local.days}
    locked = fixed_cells(local, old)
    profile = support_profile(
        ctx, fixed_cells(ctx, reference), eligible_from=local.start
    )
    model, x, p = build_model(local, locked, minimum_as_exact=False)
    for d in local.days:
        for c in SHIFTS:
            # A valid legacy incumbent may exceed a minimum. Allow removing
            # that surplus, never manufacture new excess staffing to look fair.
            model.Add(
                sum(x.get((d, i, c), 0) for i in local.staff[d])
                <= sum(v == c for v in old[d].values())
            )
    # Migrate a legacy future roster to the newly requested hard ADMIN policy.
    # Reassignment is opened only for this necessary minimal-edit repair. Its
    # changed SHIFT types become additional options in the normal neighborhood.
    policy_seed = old
    policy_repair = None
    if not validate(local, old, locked_cells=locked).valid:
        migration = model.Clone()
        migration_edits = sum(
            1 - x.get((d, i, c), 0) for d, row in old.items() for i, c in row.items()
        )
        migration.Minimize(migration_edits)
        migrated = solve_prepared(
            local,
            migration,
            x,
            {"POLICY_EDITS": migration_edits},
            ("POLICY_EDITS",),
            scales={"POLICY_EDITS": 1},
            locked_cells=locked,
            initial_schedule=old,
            time_limit=min(
                max(0.1, time_limit - (monotonic() - started)),
                max(30, 3 * stage_seconds),
            ),
            stage_time_limit=max(15, stage_seconds),
            workers=workers,
            tighten=True,
            continue_on_feasible=True,
            on_stage=log,
        )
        if migrated.schedule is None or migrated.status in (
            "MODEL_ERROR",
            "MODEL_INVALID",
            "VALIDATION_FAILED",
            "INFEASIBLE",
        ):
            raise ValueError(
                f"ADMIN hard-policy repair: {migrated.status}: {migrated.message}"
            )
        policy_seed = migrated.schedule
        policy_repair = {
            "stages": migrated.stages,
            "changed_cells": sum(
                policy_seed[d][i] != c for d, row in old.items() for i, c in row.items()
            ),
            "reason": "legacy future ADMIN policy conflicts; original reference still anchors all edit scores",
        }
    # Default neighborhood keeps original SHIFT type or releases that cell.
    # ADMIN may substitute anywhere eligible. It is not a fresh-year rebuild.
    if not allow_shift_reassignment:
        for (d, i, c), v in x.items():
            if local.staff[d][i]["role"] == "SHIFT" and c not in (
                old[d][i],
                policy_seed[d][i],
                "OFF",
            ):
                model.Add(v == 0)
    if max_change_fraction is not None:
        for m in plan["future"]:
            ds = [d for d in local.days if d[:7] == m]
            cap = floor(max_change_fraction * sum(len(old[d]) for d in ds))
            model.Add(
                sum(1 - x.get((d, i, c), 0) for d in ds for i, c in old[d].items())
                <= cap
            )
    # Neutral entitlement repair should not randomize the published night
    # pattern while trying to reduce ADMIN. These locks belong only to this
    # baseline clone; the actual balance model remains free to rebalance nights.
    neutral_model = model.Clone()
    for (day, employee, code), variable in x.items():
        if code == "1":
            neutral_model.Add(variable == int(policy_seed[day][employee] == "1"))
    base_local, base_report = structural_baseline(
        neutral_model,
        x,
        local,
        old,
        policy_seed,
        locked=locked,
        stage_seconds=stage_seconds,
        time_limit=min(
            max(0.1, time_limit - (monotonic() - started)), 4 * stage_seconds + 5
        ),
        workers=workers,
        stabilize_edits=True,
        log=log,
        first_goal=public_order[0] if public_order else None,
        full_ctx=ctx,
        full_reference=reference,
    )
    base_report["night_positions"] = "preserved in neutral baseline only"
    base_full = {**deepcopy(reference), **base_local}
    tasks = task_minutes(ctx, {}, local.start)
    gate = make_gate(ctx, base_full, local.start, tasks, plan["ids"])
    plan["annual_ot_gate"] = gate
    plan["allocation"] = {m: dict.fromkeys(plan["ids"], 0) for m in plan["future"]}
    # A neutral baseline must not manufacture surplus staffing for OT relief.
    for d in local.days:
        for c in SHIFTS:
            model.Add(
                sum(x.get((d, i, c), 0) for i in local.staff[d])
                <= sum(v == c for v in base_local[d].values())
            )
    warm, seed_report = live_seed(
        ctx,
        base_full,
        plan,
        profile,
        annual_band=year_band,
        width=window_days,
        seconds=min(seed_seconds, max(0, time_limit - (monotonic() - started))),
        max_change_fraction=max_change_fraction,
        change_reference=reference,
        log=log,
    )
    seed = {d: warm[d] for d in local.days}
    _, fair_entries, fair_scale = fair_rows(ctx, reference, local.start, tasks)
    fair_policy = MonthlyPolicy.create(work_band, month_night_band, 1, year_night_band)
    fair_spec = monthly_spec(
        ctx, reference, base_full, local.start, tasks, fair_entries, fair_scale
    )
    fairness = (tasks, fair_entries, fair_scale, fair_spec, fair_policy)
    live = compile_allocation(
        model, x, local, ctx, plan, year_band, month_band, planning_use_limits
    )
    compile_gate(
        model,
        x,
        local,
        ctx,
        reference,
        tasks,
        gate,
        {m: {i: live["allocation"][m, i] for i in plan["ids"]} for m in plan["future"]},
    )
    # Keep the warm-start model small: it needs the same hard rules, live OT
    # allocator and annual gate, without later fairness/density auxiliaries.
    warm_model = model.Clone()
    warm_expr = {
        **live["expressions"],
        "HOLIDAY_KEEP": sum(
            1 - x.get((d, i, c), 0)
            for d, row in old.items()
            if d in ctx.holidays
            for i, c in row.items()
        ),
        "EDIT_COUNT": sum(
            1 - x.get((d, i, c), 0) for d, row in old.items() for i, c in row.items()
        ),
    }
    history = {d: reference[d] for d in ctx.days if d not in local.days}
    expr = {
        **live["expressions"],
        **admin_expressions(
            model, x, local, history=history, full_ctx=ctx, profile=profile
        ),
        **density_expressions(model, x, old, local.days, window_days),
        **compile_fairness(
            model,
            x,
            ctx,
            ctx,
            reference,
            local.start,
            tasks,
            fair_entries,
            fair_scale,
            year_band,
            fair_spec,
            fair_policy,
            include_mix=bool(set(public_order) & {"MIX_YEAR", "MIX_MONTH"}),
        ),
    }
    from autoshift.solver.holiday import holiday_expressions

    expr.update(holiday_expressions(model, x, ctx, reference))
    from autoshift.solver.objective_registry import extend_objectives

    extra_scores, extra_scales = extend_objectives(
        model, x, local, p, ORDER, expr, resource_counts(local, base_local)
    )

    def allocations(solver):
        return {
            m: {i: solver.Value(live["allocation"][m, i]) for i in plan["ids"]}
            for m in plan["future"]
        }

    def check(solver, roster, checked_expressions=None):
        full = {**reference, **roster}
        if not validate(ctx, full, locked_cells=fixed_cells(ctx, reference)).valid:
            raise ValueError("Full-year Validator rejected live repair")
        audit_gate(ctx, full, local.start, tasks, gate, allocations(solver))
        actual = score_candidate(
            ctx,
            reference,
            full,
            plan,
            allocations(solver),
            annual_band=year_band,
            work_band=month_band,
            window_days=window_days,
            profile=profile,
            use_limits=planning_use_limits,
            fairness=fairness,
        )
        actual["scores"].update(extra_scores(roster))
        for n, e in (
            expr if checked_expressions is None else checked_expressions
        ).items():
            compiled = e if isinstance(e, int) else solver.Value(e)
            if compiled != actual["scores"][n]:
                raise ValueError(
                    f"Independent metric parity: {n}: {compiled} != {actual['scores'][n]}"
                )
        for m in plan["future"]:
            for i in plan["ids"]:
                ledger = actual["forecast"]["ledger"][m][i]
                if solver.Value(live["earned"][m, i]) != ledger["earned_forecast"]:
                    raise ValueError("Earned OT differs from live roster")
                if solver.Value(live["closing"][m, i]) != ledger["closing"]:
                    raise ValueError("OT balance conservation failed")

    # The structural baseline above freezes OT entitlement, not the final
    # resource objective. Improve a separate hint on the full live model so
    # SHIFT redistribution and ADMIN quota compensation can be solved jointly.
    seed_forecast = forecast(ctx, {**reference, **seed}, plan)
    seed, cp_seed_report = refine_live_seed(
        warm_model,
        x,
        local,
        seed,
        warm_expr,
        locked=locked,
        seconds=min(
            max(0, seed_seconds - seed_report["seconds"]),
            max(0, time_limit - (monotonic() - started)),
        ),
        workers=workers,
        candidate_check=lambda solver, roster: check(solver, roster, warm_expr),
        seed_excess=seed_forecast["scores"]["EXCESS"],
        log=log,
    )
    seed_report["live_refinement"] = cp_seed_report
    seed_report["total_seconds"] = seed_report["seconds"] + cp_seed_report.get(
        "seconds", 0
    )
    # A warm-start objective is a search aid, not a replacement for public ORDER.
    # In particular, a zero-holiday-error reference must not be discarded for
    # an OT-relief hint with worse holiday fairness when HOLIDAY_FAIR is first.
    from .seed_selection import select_seed

    zero_allocation = {m: dict.fromkeys(plan["ids"], 0) for m in plan["future"]}

    def admissible_seed(roster):
        full = {**reference, **roster}
        if not validate(ctx, full, locked_cells=fixed_cells(ctx, reference)).valid:
            raise ValueError("Seed violates calendar/permissions/fixed cells")
        audit_gate(ctx, full, local.start, tasks, gate, zero_allocation)
        if max_change_fraction is not None:
            for m in plan["future"]:
                ds = [d for d in local.days if d[:7] == m]
                count = sum(roster[d][i] != c for d in ds for i, c in old[d].items())
                if count > floor(max_change_fraction * sum(len(old[d]) for d in ds)):
                    raise ValueError("Seed exceeds monthly edit limit")

    def seed_scores(roster):
        scored = score_candidate(
            ctx,
            reference,
            {**reference, **roster},
            plan,
            zero_allocation,
            annual_band=year_band,
            work_band=month_band,
            window_days=window_days,
            profile=profile,
            use_limits=planning_use_limits,
            fairness=fairness,
        )["scores"]
        scored.update(extra_scores(roster))
        return scored

    seed, selection = select_seed(
        [
            ("ORIGINAL_REFERENCE", old),
            ("POLICY_REPAIR", policy_seed),
            ("STRUCTURAL_BASELINE", base_local),
            ("OT_WARM_START", seed),
        ],
        ORDER,
        admissible=admissible_seed,
        evaluate=seed_scores,
    )
    seed_report["selection"] = selection
    log(
        {
            "phase": "MAIN_SEED_SELECTION",
            "selected": selection["selected"],
            "order": selection["order"],
            "vector": selection["selected_vector"],
        }
    )
    # During pinned HARD only, choose consistent low planning credit. No roster
    # priority is changed; the first public objective replaces this objective.
    model.Minimize(expr["EXCESS"])
    if ORDER and ORDER[0] == "EXCESS":
        # Re-verifying the roster leaves planning-credit variables free.
        # Preserve its independently feasible zero-allocation EXCESS as well,
        # so an arbitrary HARD allocation cannot worsen the primary incumbent.
        seed_ceiling = forecast(ctx, {**reference, **seed}, plan)["scores"]["EXCESS"]
        model.Add(expr["EXCESS"] <= seed_ceiling)
        seed_report["main_excess_ceiling_minutes"] = seed_ceiling

    # Resource tiers may improve at the expense of edits. Once EDIT_COUNT is reached,
    # lower tiers cannot increase it, ADMIN count, excess or annual-band error.
    from autoshift.solver.objective_registry import validate_selection

    validate_selection(ORDER, expr)
    solved = solve_prepared(
        local,
        model,
        x,
        expr,
        ORDER,
        scales={**fairness_scales(ORDER, fair_scale), **extra_scales},
        time_limit=max(0.1, time_limit - (monotonic() - started)),
        workers=workers,
        locked_cells=locked,
        initial_schedule=seed,
        stage_time_limit=stage_seconds,
        verify_seed=True,
        tighten=True,
        continue_on_feasible=True,
        candidate_check=check,
        lower_bounds={n: 0 for n in ORDER if n != "REST_WEEKEND"},
        on_stage=log,
        solver_parameters={"cp_model_presolve": False},
        hint_all_variables=True,
    )
    if solved.schedule is None or solved.status in (
        "MODEL_ERROR",
        "MODEL_INVALID",
        "VALIDATION_FAILED",
        "INFEASIBLE",
    ):
        raise ValueError(f"8.5: {solved.status}: {solved.message}")
    # solve_prepared does not expose the last auxiliary variables. Re-solve the
    # final fixed roster for a bounded, consistent monthly planning allocation.
    from ortools.sat.python import cp_model

    for (d, i, c), v in x.items():
        model.Add(v == int(solved.schedule[d][i] == c))
    solver = None
    reconciliation = []
    for name in ("OT_CARRY",):
        model.Minimize(expr[name])
        trial = cp_model.CpSolver()
        trial.parameters.max_time_in_seconds = max(2, stage_seconds)
        trial.parameters.num_search_workers = workers
        trial.parameters.cp_model_presolve = False
        code = trial.Solve(model)
        row = {
            "name": name,
            "status": trial.StatusName(code),
            "seconds": trial.WallTime(),
        }
        if code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            solver = trial
            row["value"] = trial.Value(expr[name])
            model.Add(expr[name] <= row["value"])
        reconciliation.append(row)
    if solver is None:
        raise ValueError(
            "Final fixed-roster OT reconciliation timed out; no successful result exported"
        )
    check(solver, solved.schedule)
    allocation = allocations(solver)
    schedule = {**deepcopy(reference), **solved.schedule}
    if any(schedule[d] != reference[d] for d in history):
        raise ValueError("Past changed")
    scored = score_candidate(
        ctx,
        reference,
        schedule,
        plan,
        allocation,
        annual_band=year_band,
        work_band=month_band,
        window_days=window_days,
        profile=profile,
        use_limits=planning_use_limits,
        fairness=fairness,
    )
    scored["scores"].update(extra_scores(solved.schedule))
    zeros = {m: dict.fromkeys(plan["ids"], 0) for m in plan["future"]}
    baseline = score_candidate(
        ctx,
        reference,
        reference,
        plan,
        zeros,
        annual_band=year_band,
        work_band=month_band,
        window_days=window_days,
        profile=profile,
        fairness=fairness,
    )
    baseline["scores"].update(extra_scores(old))
    # Reference work and exact final projections, not detached allocation targets.
    plan.update(
        allocation_mode="LIVE_OT_FORECAST",
        allocation=allocation,
        targets={
            m: {i: solver.Value(live["work"][m, i]) for i in plan["ids"]}
            for m in plan["future"]
        },
        shift_targets={
            m: {
                i: {c: solver.Value(live["counts"][m, i, c]) for c in SHIFTS}
                for i in plan["ids"]
            }
            for m in plan["future"]
        },
        admin_targets={
            m: sum(
                ctx.staff[d][i]["role"] == "ADMIN" and c in SHIFTS
                for d in local.days
                if d[:7] == m
                for i, c in schedule[d].items()
            )
            for m in plan["future"]
        },
    )
    from autoshift.solver.objective_registry import unmet_targets

    residual = unmet_targets(scored["scores"], public_order)
    validation = validate(
        ctx, schedule, locked_cells=fixed_cells(ctx, reference)
    ).to_dict()
    return {
        "context": ctx.to_dict(),
        "version": VERSION,
        "order": list(public_order),
        "status": "RESIDUAL_REMAINS" if residual else "TARGET_MET",
        "solver_status": solved.status,
        "message": solved.message,
        "plan": plan,
        "reference": deepcopy(reference),
        "schedule": schedule,
        "baseline": baseline,
        "result": scored,
        "validation": validation,
        "changes": changes(ctx, reference, schedule),
        "stages": solved.stages,
        "reconciliation_stages": reconciliation,
        "seed_report": seed_report,
        "structural_baseline": base_report,
        "admin_policy_repair": policy_repair,
        "ot_baseline_schedule": base_full,
        "annual_ot_gate": audit_gate(
            ctx, schedule, local.start, tasks, gate, allocation
        ),
        "residual": residual,
        "metrics": calculate_metrics(
            ctx, schedule, resources=resource_counts(ctx, schedule)
        ),
        "settings": {
            "annual_band": annual_band,
            "work_band": work_band,
            "window_days": window_days,
            "max_change_fraction": max_change_fraction,
            "planning_use_limits": planning_use_limits,
            "participation_scale": fair_scale,
            "fairness_policy": "quota-weighted active-day Q; permission-based nights; normalized day-shift mix; personal bands",
            "annual_ot_policy": "annual surplus before OT relief; no next-year settlement",
            "opening_balance_source": (
                "explicit"
                if opening_ot_minutes is not None
                else "demo assumes all past OT is unused"
            ),
            "allow_shift_reassignment": allow_shift_reassignment,
            "scope": "all remaining months jointly; neighborhood optimality only",
            "fairness_capacity": "eligible employee-days, not guaranteed schedulable capacity",
        },
        "database_written": False,
        "elapsed_seconds": monotonic() - started,
    }
