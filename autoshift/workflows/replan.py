"""REPLAN: protect tolerated night fairness before OT and work refinements."""

from autoshift.rules.admin_policy import activate_admin_policy
from copy import deepcopy
from fractions import Fraction
from time import monotonic
from autoshift.rules import validate
from autoshift.rules.definitions import SHIFTS, can_assign_shift, active_staff
from autoshift.metrics.credit import WORK
from autoshift.metrics.balance_work import SHIFT_MINUTES
from autoshift.metrics.admin_support import support_profile, score_support
from autoshift.solver.admin_objectives import admin_expressions, density_expressions
from autoshift.solver.constraints import build_model
from autoshift.solver.excess import compile_excess
from autoshift.solver.engine import solve_prepared
from .year_balance import remaining_context
from autoshift.metrics.annual_ot_gate import (
    task_minutes,
    make_gate,
    audit_gate,
)
from autoshift.solver.annual_ot_gate import compile_gate
from .structural_baseline import structural_baseline
from .annual_relief_seed import annual_relief_seed
from .replan_monthly_seed import monthly_seed
from autoshift.metrics.night_fairness import night_summary
from .objective_policy import REPLAN_ORDER, fairness_scales, expand_order
from autoshift.solver.objective_registry import validate_inputs
from autoshift.metrics.monthly_fairness import MonthlyPolicy
from autoshift.metrics.participation_monthly import monthly_spec, monthly_scores
from autoshift.solver.participation_fairness import compile_fairness

# Re-export stable public helpers used by callers of REPLAN 1/2.
from .replan_inputs import apply_changes, cell_changes
from autoshift.metrics.replan_scores import independent_scores
from autoshift.metrics.participation import fair_rows


def run_replan(
    ctx,
    reference,
    *,
    effective_from,
    changes,
    announced_days=(),
    locked_cells=None,
    planned_ot_use=None,
    opening_ot_minutes=None,
    work_band=1,
    month_work_band=1,
    month_night_band=1,
    month_mix_band=1,
    year_night_band=1,
    admin_allowance=0,
    max_edits=None,
    window_days=7,
    stage_seconds=15,
    hard_seconds=None,
    warm_start_seconds=60,
    ot_seed_seconds=45,
    time_limit=300,
    workers=4,
    log=print,
    order=None,
):
    public_order = tuple(REPLAN_ORDER if order is None else order)
    validate_inputs(public_order, reference=True, annual_ot=True)
    started = monotonic()
    cut = effective_from
    if not validate(ctx, reference).valid:
        raise ValueError("Invalid original reference")
    if type(admin_allowance) is not int or admin_allowance < 0:
        raise ValueError("Explicit nonnegative ADMIN allowance required")
    if max_edits is not None and (type(max_edits) is not int or max_edits < 0):
        raise ValueError("Invalid edit budget")
    if (
        not 0 < stage_seconds < float("inf")
        or not 0 < time_limit < float("inf")
        or type(workers) is not int
        or workers < 1
    ):
        raise ValueError("Invalid solve budget")
    hard_seconds = stage_seconds if hard_seconds is None else hard_seconds
    if not 0 < hard_seconds < float("inf"):
        raise ValueError("Invalid HARD budget")
    if type(window_days) is not int or not 1 <= window_days <= 31:
        raise ValueError("Invalid density window")
    if not 0 <= warm_start_seconds < float("inf"):
        raise ValueError("Invalid warm start budget")
    if not 0 <= ot_seed_seconds < float("inf"):
        raise ValueError("Invalid annual OT seed budget")
    band = Fraction(str(work_band)) * 480
    if band < 0:
        raise ValueError("Invalid work tolerance")
    policy = MonthlyPolicy.create(
        month_work_band, month_night_band, month_mix_band, year_night_band
    )
    new = activate_admin_policy(apply_changes(ctx, changes, cut), cut)
    days = [d for d in new.days if d >= cut]
    announced = set(announced_days)
    if announced - set(days):
        raise ValueError("Announced days outside editable horizon")
    plans = planned_ot_use or {}
    opening = opening_ot_minutes or {}
    for m, rs in plans.items():
        if m not in {d[:7] for d in days}:
            raise ValueError("OT use outside remaining months")
        for i, v in rs.items():
            if (
                type(v) is not int
                or v < 0
                or new.staff[m + "-01"].get(i, {}).get("role") != "SHIFT"
            ):
                raise ValueError("Planned OT use requires a SHIFT and integer minutes")
    if any(
        i not in new.employees or type(v) is not int or v < 0
        for i, v in opening.items()
    ):
        raise ValueError("Invalid opening OT balance")
    tasks = task_minutes(new, {}, cut)
    ids, rows, scale = fair_rows(new, reference, cut, tasks)
    if not ids:
        raise ValueError("No remaining SHIFT; check staffing changes")
    # Preserve explicit mandatory requests and special duties. Conflicting role changes must be resolved explicitly.
    locks = {
        (d, i): c
        for d in days
        for i, c in reference[d].items()
        if c in ("CT", "DT", "BKD")
    }
    for key, v in (locked_cells or {}).items():
        if key[0] not in days:
            raise ValueError("Lock outside editable horizon")
        if key in locks and locks[key] != v:
            raise ValueError("Explicit lock conflicts with preserved special duty")
        locks[key] = v
    local = remaining_context(new, reference, cut)
    model, x, p = build_model(
        local, locks
    )  # existing minimum-as-exact policy: never add surplus
    blockers = []
    for d in days:
        for c in SHIFTS:
            candidates = [
                i
                for i, v in p["people"][d].items()
                if can_assign_shift(v, c, d, new.months[d[:7]]["rules"])
                and p["fixed"].get((d, i)) in (None, c)
            ]
            needed = new.demands[d][int(c)]
            if (
                len(candidates) < needed["min_staff"]
                or sum(p["people"][d][i]["leader"] for i in candidates)
                < needed["min_leaders"]
            ):
                blockers.append(
                    {
                        "day": d,
                        "shift": c,
                        "eligible": len(candidates),
                        "required": needed["min_staff"],
                        "eligible_leaders": sum(
                            p["people"][d][i]["leader"] for i in candidates
                        ),
                        "required_leaders": needed["min_leaders"],
                    }
                )
    if blockers:
        return {
            "version": "8.5",
            "status": "NO_SOLUTION",
            "schedule": None,
            "stages": [],
            "blockers": blockers,
            "message": "Insufficient qualified staff/leaders after permissions and fixed cells",
            "database_written": False,
        }
    edit_ref = cell_changes(ctx, new, reference, days)
    # Find a hard-feasible repair before adding the larger fairness auxiliaries.
    # This keeps presolve of fairness from consuming the feasibility budget.
    from ortools.sat.python import cp_model

    def cell(d, i, c):
        return x.get((d, i, c), 0) if d >= cut else int(reference[d].get(i) == c)

    edit_cost = sum(
        1 - x.get((d, i, c), 0) for d, row in edit_ref.items() for i, c in row.items()
    )
    if max_edits is not None:
        model.Add(edit_cost <= max_edits)
    for (d, i, c), v in x.items():
        model.AddHint(v, int(reference[d].get(i, "OFF") == c))
    model.Minimize(edit_cost)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = min(
        hard_seconds, max(0.001, time_limit - (monotonic() - started))
    )
    solver.parameters.num_search_workers = workers
    solver.parameters.random_seed = 42
    code = solver.Solve(model)
    hard_stage = {
        "name": "HARD",
        "status": solver.StatusName(code),
        "seconds": solver.WallTime(),
        "purpose": "find feasible repair; edit cost is only a search aid",
    }
    log(hard_stage)
    if code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {
            "version": "8.5",
            "status": (
                "NO_SOLUTION"
                if code == cp_model.INFEASIBLE
                else "NO_VALIDATED_CANDIDATE"
            ),
            "solver_status": solver.StatusName(code),
            "stages": [hard_stage],
            "schedule": None,
            "database_written": False,
            "message": "No validated candidate. INFEASIBLE is a proof; UNKNOWN means increase HARD budget or review inputs.",
        }
    candidate = {d: {} for d in days}
    for (d, i, c), v in x.items():
        if solver.Value(v):
            candidate[d][i] = c
    best = {**deepcopy(reference), **candidate}
    if not validate(new, best, locked_cells=locks).valid:
        raise ValueError("Independent hard repair validation failed")
    hard_seed = deepcopy(best)
    model.ClearObjective()
    model.ClearHints()
    base_local, base_report = structural_baseline(
        model,
        x,
        local,
        edit_ref,
        {d: best[d] for d in days},
        locked=locks,
        stage_seconds=stage_seconds,
        time_limit=min(
            max(0.1, time_limit - (monotonic() - started)), 5 * stage_seconds + 5
        ),
        workers=workers,
        announced=announced,
        stabilize_edits=True,
        log=log,
        first_goal=public_order[0] if public_order else None,
        full_ctx=new,
        full_reference=reference,
    )
    best = {**deepcopy(reference), **base_local}
    night_checkpoints = []
    seed_candidates = [("HARD_REPAIR", hard_seed)]

    def checkpoint(name, roster):
        seed_candidates.append((name, deepcopy(roster)))
        summary = night_summary(new, roster, rows, scale, policy.year_night_band)
        night_checkpoints.append({"stage": name, **summary})
        log(
            {
                "name": "NIGHT_CHECKPOINT",
                "stage": name,
                "outside": summary["outside"],
                "max_outside": summary["max_outside"],
                "counts": {i: p["actual"] for i, p in summary["people"].items()},
            }
        )

    checkpoint("STRUCTURAL_BASELINE", best)
    profile = support_profile(new, p["fixed"], eligible_from=cut)
    pre_stages = [
        hard_stage,
        *[{**v, "phase": "STRUCTURAL_BASELINE"} for v in base_report["stages"]],
    ]
    month_spec = monthly_spec(new, reference, best, cut, tasks, rows, scale)

    def add_month_scores(result, roster):
        result["scores"]["WORK_YEAR"] = sum(
            max(0, abs(v) - int(band * scale))
            for v in result["work_deviation_scaled"].values()
        )
        result["scores"] = dict(result["scores"])
        monthly = monthly_scores(
            new,
            roster,
            tasks,
            month_spec,
            scale,
            policy,
            result["night_deviation_scaled"],
        )
        result["scores"].update(monthly["scores"])
        result["monthly"] = monthly
        return result

    hint_locks = dict(locks)
    if public_order and public_order[0] == "HOLIDAY_FAIR":
        from autoshift.metrics.holiday import holiday_score

        if holiday_score(new, best)["HOLIDAY_FAIR"] == 0:
            hint_locks.update(
                {
                    (d, i): c
                    for d in days
                    if d in new.holidays
                    for i, c in best[d].items()
                }
            )

    if warm_start_seconds:
        best, warm_stages = monthly_seed(
            model,
            x,
            local,
            new,
            reference,
            best,
            cut,
            tasks,
            rows,
            scale,
            band,
            month_spec,
            policy,
            profile,
            edit_ref,
            announced,
            window_days,
            opening,
            hint_locks,
            min(warm_start_seconds, max(0.1, time_limit - (monotonic() - started))),
            workers,
            log,
            max_edits=max_edits,
            on_checkpoint=checkpoint,
        )
        pre_stages.extend(warm_stages)
    ot_baseline = deepcopy(best)
    gate = make_gate(new, ot_baseline, cut, tasks, ids)
    blocked = [
        {
            "employee_id": i,
            "requested_minutes": sum(v.get(i, 0) for v in plans.values()),
            "eligible_minutes": r["eligible_relief_minutes"],
        }
        for i, r in gate["people"].items()
        if sum(v.get(i, 0) for v in plans.values()) > r["eligible_relief_minutes"]
    ]
    if blocked:
        return {
            "version": "8.5",
            "status": "OT_PLAN_REJECTED",
            "solver_status": "INPUT_POLICY_CONFLICT",
            "schedule": None,
            "stages": pre_stages,
            "blocked_ot_plans": blocked,
            "annual_ot_gate": gate,
            "database_written": False,
            "message": "Declared OT use exceeds annual surplus before relief. No plan applied; adjust declarations.",
        }
    gate_vars = compile_gate(model, x, local, new, reference, tasks, gate, plans)
    # Prospective source constraints: current-month earnings are unavailable until next month.
    for i in new.employees:
        balance = opening.get(
            i,
            sum(
                SHIFT_MINUTES.get(reference[d].get(i), 0) + tasks[d].get(i, 0)
                for d in ctx.days
                if d < cut and new.staff[d].get(i, {}).get("role") == "SHIFT"
            ),
        )
        for m in local.months:
            use = plans.get(m, {}).get(i, 0)
            model.Add(balance >= use)
            balance = (
                balance
                - use
                + sum(
                    sum(SHIFT_MINUTES[c] * cell(d, i, c) for c in SHIFTS)
                    + tasks[d].get(i, 0)
                    for d in days
                    if d[:7] == m and new.staff[d].get(i, {}).get("role") == "SHIFT"
                )
            )

    if any(v for rs in plans.values() for v in rs.values()):
        model.Minimize(edit_cost)
        model.ClearHints()
        for (d, i, c), v in x.items():
            model.AddHint(v, int(best[d].get(i) == c))
        repair = cp_model.CpSolver()
        repair.parameters.num_search_workers = workers
        repair.parameters.max_time_in_seconds = min(
            hard_seconds, max(0.001, time_limit - (monotonic() - started))
        )
        code = repair.Solve(model)
        stage = {
            "name": "OT_PLAN_HARD",
            "status": repair.StatusName(code),
            "seconds": repair.WallTime(),
        }
        pre_stages.append(stage)
        log(stage)
        if code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return {
                "version": "8.5",
                "status": (
                    "NO_SOLUTION"
                    if code == cp_model.INFEASIBLE
                    else "NO_VALIDATED_CANDIDATE"
                ),
                "solver_status": repair.StatusName(code),
                "schedule": None,
                "stages": pre_stages,
                "database_written": False,
                "message": "Declared OT plan cannot be combined with annual eligibility, actual released work and next-month source constraints.",
            }
        candidate = {d: {} for d in days}
        for (d, i, c), v in x.items():
            if repair.Value(v):
                candidate[d][i] = c
        best = {**deepcopy(reference), **candidate}
        if not validate(new, best, locked_cells=locks).valid:
            raise ValueError("OT plan repair Validator failed")
        model.ClearObjective()
        model.ClearHints()

    if ot_seed_seconds:
        current = independent_scores(
            new,
            reference,
            best,
            cut,
            tasks,
            rows,
            scale,
            profile,
            edit_ref,
            announced,
            window_days,
            plans,
            opening,
        )
        best, stage = annual_relief_seed(
            new,
            best,
            cut,
            tasks,
            gate,
            plans,
            current["ot_ledger"],
            edit_ref,
            announced,
            p["fixed"],
            profile,
            seconds=min(ot_seed_seconds, max(0, time_limit - (monotonic() - started))),
            max_edits=max_edits,
            log=log,
        )
        pre_stages.append(stage)
        audit_gate(new, best, cut, tasks, gate, plans)
    expr = {
        **density_expressions(model, x, edit_ref, days, window_days),
        **admin_expressions(
            model,
            x,
            local,
            history={d: reference[d] for d in ctx.days if d < cut},
            full_ctx=new,
            profile=profile,
        ),
    }
    expr["ANNOUNCED_KEEP"] = sum(
        1 - x.get((d, i, c), 0)
        for d, row in edit_ref.items()
        if d in announced
        for i, c in row.items()
    )
    expr["ADMIN_USE"] = sum(
        v
        for (d, i, c), v in x.items()
        if d not in new.holidays and c in SHIFTS and new.staff[d][i]["role"] == "ADMIN"
    )
    if max_edits is not None:
        model.Add(expr["EDIT_COUNT"] <= max_edits)
    bound = 10**13
    expr.update(
        compile_fairness(
            model,
            x,
            ctx,
            new,
            reference,
            cut,
            tasks,
            rows,
            scale,
            band,
            month_spec,
            policy,
            include_mix=bool(set(public_order) & {"MIX_YEAR", "MIX_MONTH"}),
        )
    )
    monthly_inputs = {}
    for m in local.months:
        ds = [d for d in days if d[:7] == m]
        for i, person in active_staff(new.staff[ds[0]]).items():
            role = person["role"]
            if role != "SHIFT":
                continue
            w = sum(cell(d, i, c) for d in ds for c in WORK[role])
            monthly_inputs[m, i] = (
                480 * w + plans.get(m, {}).get(i, 0),
                480 * new.standard_work[m][i],
                bound,
            )
    annual_inputs = {
        i: (q, gate["people"][i]["standard_minutes"], bound)
        for i, q in gate_vars["annual"].items()
    }
    expr.update(compile_excess(model, annual_inputs, monthly_inputs))
    from autoshift.solver.holiday import holiday_expressions

    expr.update(holiday_expressions(model, x, new, {**reference, **edit_ref}))
    order = expand_order(public_order)
    from autoshift.solver.objective_registry import extend_objectives
    from autoshift.metrics import freeze_resources

    extra_scores, extra_scales = extend_objectives(
        model, x, local, p, order, expr, freeze_resources(local, base_local)
    )
    from ortools.sat.python import cp_model

    from .seed_selection import select_seed

    seed_candidates.append(("FINAL_WARM_START", deepcopy(best)))

    def admissible_seed(roster):
        if not validate(new, roster, locked_cells=locks).valid:
            raise ValueError("Seed violates calendar/permissions/fixed cells")
        audit_gate(new, roster, cut, tasks, gate, plans)
        if max_edits is not None:
            edits = sum(
                roster[d].get(i) != c
                for d, row in edit_ref.items()
                for i, c in row.items()
            )
            if edits > max_edits:
                raise ValueError("Seed exceeds edit limit")

    def seed_scores(roster):
        scored = independent_scores(
            new,
            reference,
            roster,
            cut,
            tasks,
            rows,
            scale,
            profile,
            edit_ref,
            announced,
            window_days,
            plans,
            opening,
        )
        add_month_scores(scored, roster)
        scored["scores"].update(extra_scores({d: roster[d] for d in days}))
        return scored["scores"]

    # Resolve the higher-priority holiday target while retaining the verified
    # fair night band on a hint clone. The main model remains unrestricted.
    from .seed_selection import combine_with_night_bands

    combined, priority_seed = combine_with_night_bands(
        model,
        x,
        local,
        best,
        order,
        expr,
        {**fairness_scales(order, scale), **extra_scales},
        evaluate=seed_scores,
        admissible=admissible_seed,
        reference=reference,
        locks=locks,
        seconds=min(
            65,
            max(
                0, time_limit - (monotonic() - started) - len(order) * stage_seconds - 5
            ),
        ),
        workers=workers,
        log=log,
    )
    seed_candidates.append(("PRIORITY_COMBINED", combined))
    best, seed_selection = select_seed(
        seed_candidates, order, admissible=admissible_seed, evaluate=seed_scores
    )
    checkpoint("SELECTED_MAIN_SEED", best)
    log(
        {
            "phase": "MAIN_SEED_SELECTION",
            "selected": seed_selection["selected"],
            "order": seed_selection["order"],
            "vector": seed_selection["selected_vector"],
        }
    )
    stages = pre_stages
    best_admin = None
    actual = independent_scores(
        new,
        reference,
        best,
        cut,
        tasks,
        rows,
        scale,
        profile,
        edit_ref,
        announced,
        window_days,
        plans,
        opening,
    )
    add_month_scores(actual, best)

    def pinned_audit(roster, scores):
        scores.update(extra_scores({d: roster[d] for d in days}))
        audit = model.Clone()
        audit.ClearObjective()
        audit.ClearHints()
        for (d, i, c), v in x.items():
            audit.Add(v == int(roster[d].get(i) == c))
        checker = cp_model.CpSolver()
        checker.parameters.max_time_in_seconds = 15
        checker.parameters.num_search_workers = workers
        checker.parameters.cp_model_presolve = False
        audit_code = checker.Solve(audit)
        if audit_code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise ValueError(
                "Final pinned model audit failed: " + checker.StatusName(audit_code)
            )
        for key, value in scores.items():
            if key not in expr:
                continue
            compiled = (
                expr[key] if isinstance(expr[key], int) else checker.Value(expr[key])
            )
            if compiled != value:
                raise ValueError(
                    f"Independent pinned parity failed: {key}: {compiled} != {value}"
                )
        return [
            checker.Value(model.GetIntVarFromProtoIndex(j))
            for j in range(len(model.Proto().variables))
        ]

    checked_roster = best

    def verify_candidate(solver, candidate):
        nonlocal checked_roster
        full = {**deepcopy(reference), **candidate}
        check = validate(new, full, locked_cells=locks)
        if not check.valid:
            raise ValueError(f"Independent Validator failed: {check.to_dict()}")
        result = independent_scores(
            new,
            reference,
            full,
            cut,
            tasks,
            rows,
            scale,
            profile,
            edit_ref,
            announced,
            window_days,
            plans,
            opening,
        )
        add_month_scores(result, full)
        result["scores"].update(extra_scores(candidate))
        for key, value in result["scores"].items():
            if key not in expr:
                continue
            compiled = (
                expr[key] if isinstance(expr[key], int) else solver.Value(expr[key])
            )
            if compiled != value:
                raise ValueError(
                    f"Independent parity failed: {key}: {compiled} != {value}"
                )
        checked_roster = full

    def report_stage(stage):
        log(stage)
        checkpoint("MAIN:" + stage["name"], checked_roster)

    from autoshift.solver.objective_registry import validate_selection

    validate_selection(order, expr)
    solved = solve_prepared(
        local,
        model,
        x,
        expr,
        order,
        scales={**fairness_scales(order, scale), **extra_scales},
        initial_schedule={d: best[d] for d in days},
        locked_cells=locks,
        verify_seed=True,
        tighten=True,
        hint_all_variables=True,
        time_limit=max(0.1, time_limit - (monotonic() - started)),
        stage_time_limit=stage_seconds,
        workers=workers,
        candidate_check=verify_candidate,
        continue_on_feasible=True,
        lower_bounds={n: 0 for n in order if n != "REST_WEEKEND"},
        stage_model_factory=None,
        objective_allowances=(
            {"ADMIN_USE": admin_allowance}
            if admin_allowance and "ADMIN_USE" in order
            else {}
        ),
        lock_optimal=False,
        solver_parameters={
            "cp_model_presolve": False,
            "cp_model_probing_level": 0,
            "symmetry_level": 0,
        },
        on_stage=report_stage,
    )
    stages.extend(solved.stages)
    if solved.schedule is None or solved.status in (
        "MODEL_ERROR",
        "MODEL_INVALID",
        "VALIDATION_FAILED",
        "INFEASIBLE",
    ):
        raise ValueError(
            f"REPLAN shared stage engine: {solved.status}: {solved.message}"
        )
    best = {**deepcopy(reference), **solved.schedule}
    for stage in solved.stages:
        if stage["name"] == "ADMIN_USE":
            best_admin = stage.get("value", actual["scores"]["ADMIN_USE"])
    if any(best[d] != reference[d] for d in ctx.days if d < cut):
        raise ValueError("Past changed")
    final = independent_scores(
        new,
        reference,
        best,
        cut,
        tasks,
        rows,
        scale,
        profile,
        edit_ref,
        announced,
        window_days,
        plans,
        opening,
    )
    add_month_scores(final, best)
    pinned_audit(best, final["scores"])
    gate_report = audit_gate(new, best, cut, tasks, gate, plans)
    from autoshift.solver.objective_registry import unmet_targets

    residual = unmet_targets(final["scores"], public_order)
    if (
        best_admin is not None
        and final["scores"]["ADMIN_USE"] > best_admin + admin_allowance
    ):
        raise ValueError("ADMIN allowance exceeded")
    return {
        "version": "8.5",
        "release": "8.5",
        "solver_status": "FEASIBLE_VALIDATED_CANDIDATE",
        "status": "RESIDUAL_REMAINS" if residual else "TARGET_MET",
        "residual": residual,
        "model_audit": "PASS",
        "annual_ot_gate": gate_report,
        "ot_baseline_schedule": ot_baseline,
        "structural_baseline": base_report,
        "schedule": best,
        "reference": deepcopy(reference),
        "context": new.to_dict(),
        "changes": deepcopy(changes),
        "effective_from": cut,
        "announced_days": sorted(announced),
        "validation": validate(new, best, locked_cells=locks).to_dict(),
        "result": final,
        "admin_before": score_support(new, reference, profile=profile),
        "night_checkpoints": night_checkpoints,
        "seed_selection": seed_selection,
        "priority_seed": priority_seed,
        "stages": stages,
        "fairness_scale": scale,
        "admin_minimum_incumbent": best_admin,
        "settings": {
            "objective_order": list(public_order),
            "unattempted_stages": [
                n
                for n in order
                if n not in {v["name"] for v in stages if not v.get("phase")}
            ],
            "quality_scope": "hard rules plus cumulative and monthly participation bands, ADMIN_FAIR and original-reference edits; no MIX_BASIC_ERROR-PREFERENCES ceiling",
            "admin_allowance": admin_allowance,
            "ot_seed_seconds": ot_seed_seconds,
            "warm_start_seconds": warm_start_seconds,
            "work_band": work_band,
            "month_work_band": float(policy.work_band),
            "month_night_band": float(policy.night_band),
            "month_mix_band": float(policy.mix_band),
            "year_night_band": float(policy.year_night_band),
            "participation_targets": "daily quota-weighted Q; permission-based nights; normalized morning/afternoon error",
            "share_precision": "exact common denominator up to 100000; otherwise conserving largest-remainder scale 10000",
            "monthly_policy": "all scenarios; live daily resource shares; zero-sum bounded history correction among continuing SHIFT only",
            "edit_reference": "original input roster, including new-person OFF and removed-person non-OFF cells",
            "max_edits": max_edits,
            "ot_use": "explicit plans within annual surplus and actual basic relief only; no automatic approved leave",
            "annual_ot_policy": "annual surplus before relief; next-year settlement deferred",
            "past_ot_default": "unused unless explicit opening balance supplied",
        },
        "database_written": False,
        "elapsed_seconds": monotonic() - started,
    }
