"""8.5 monthly repair with shared live goals and physical-time protection.

Normal repair first finds a small legal edit set on a CLONE, then optimizes
within N+extra_changes cells. Its minimum-edit bound never leaks into the main
model. Tet repair explicitly opens the chosen month, not any neighboring month.
"""

from copy import deepcopy
from time import monotonic
from autoshift.rules import validate
from autoshift.rules.definitions import SHIFTS
from autoshift.rules.admin_policy import activate_admin_policy
from autoshift.metrics.monthly_fairness import MonthlyPolicy
from autoshift.metrics.change_density import score_density
from autoshift.solver.constraints import build_model
from autoshift.solver.engine import solve_prepared
from autoshift.solver.projection import compile_projection
from .repair_inputs import (
    prepare_repair,
    parse_as_of,
    code_start,
    RequestConflict,
    SPECIAL,
)
from .objective_policy import REPAIR_ORDER, TET_REPAIR_ORDER


def run_repair(
    ctx,
    reference,
    *,
    month,
    changes,
    as_of,
    locked_cells=None,
    allowed_from=None,
    allowed_until=None,
    announced_days=(),
    extra_changes=2,
    max_edits=None,
    work_band=1,
    night_band=1,
    mix_band=1,
    time_limit=180,
    stage_seconds=15,
    hard_seconds=40,
    workers=4,
    log=print,
    order=None,
    tet_core_days=(),
    preserve_work_budget=True,
):
    started = monotonic()
    if type(preserve_work_budget) is not bool:
        raise ValueError("preserve_work_budget must be boolean")
    core = tuple(tet_core_days)
    if core and (
        len(set(core)) != len(core)
        or any(d[:7] != month or d not in ctx.holidays for d in core)
    ):
        raise ValueError(
            "Tet core dates must be unique configured holidays inside the selected month"
        )
    if not core and (type(extra_changes) is not int or not 0 <= extra_changes <= 2):
        raise ValueError("Normal REPAIR extra_changes must be 0, 1 or 2")
    if max_edits is not None and (type(max_edits) is not int or max_edits < 0):
        raise ValueError("max_edits must be a nonnegative integer")
    if (
        type(workers) is not int
        or workers < 1
        or any(
            not 0 < v < float("inf") for v in (time_limit, stage_seconds, hard_seconds)
        )
    ):
        raise ValueError("Positive finite solver budgets and workers required")
    if not validate(ctx, reference).valid:
        raise ValueError("Invalid source snapshot")
    stamp = parse_as_of(as_of)
    selected = tuple(
        (TET_REPAIR_ORDER if core else REPAIR_ORDER) if order is None else order
    )
    from autoshift.solver.objective_registry import validate_inputs

    validate_inputs(selected, reference=True, tet_core=bool(core), year_scope=False)
    result = {
        "version": "8.5",
        "workflow": "TET_REPAIR" if core else "REPAIR",
        "month": month,
        "as_of": stamp.isoformat(),
        "order": list(selected),
        "changes": deepcopy(changes),
        "tet_core_days": list(core),
        "database_written": False,
        "schedule": None,
        "stages": [],
    }
    try:
        new, local, locks, events, announced, allowed = prepare_repair(
            ctx,
            reference,
            month,
            changes,
            stamp,
            locked_cells,
            allowed_from,
            allowed_until,
            announced_days,
        )
    except RequestConflict as exc:
        return {
            **result,
            "status": "INPUT_CONFLICT",
            "conflicts": exc.conflicts,
            "message": "Requested cells conflict with elapsed, locked or protected scope",
        }
    new = activate_admin_policy(new, month, month, effective_at=stamp.isoformat())
    local = activate_admin_policy(local, month, month, effective_at=stamp.isoformat())
    old = {d: deepcopy(reference[d]) for d in local.days}
    model, x, p = build_model(local, locks, minimum_as_exact=False)
    for d in local.days:
        for c in SHIFTS:
            demand = local.demands[d][int(c)]
            target = (
                demand["exact_staff"]
                if demand["exact_staff"] is not None
                else demand["min_staff"]
            )
            model.Add(
                sum(x.get((d, i, c), 0) for i in p["people"][d])
                <= max(target, sum(v == c for v in old[d].values()))
            )
        for i in p["people"][d]:
            for c in SHIFTS:
                if (
                    old[d][i] != c
                    and code_start(d, c, local.months[month]["rules"]) <= stamp
                ):
                    model.Add(x.get((d, i, c), 0) == 0)
    # Feasibility is solved on the core model before adding fairness/density
    # auxiliaries. A request overlay must not wait for those large projections.
    count_expr = sum(
        1 - x.get((d, i, c), 0) for d, row in old.items() for i, c in row.items()
    )
    holiday_expr = sum(
        1 - x.get((d, i, c), 0)
        for d, row in old.items()
        if d in local.holidays
        for i, c in row.items()
    )
    base_expr = {"HOLIDAY_KEEP": holiday_expr, "EDIT_COUNT": count_expr}
    if max_edits is not None:
        model.Add(count_expr <= max_edits)

    def ensure(roster):
        full = {**deepcopy(reference), **roster}
        check = validate(new, full, locked_cells=locks)
        if not check.valid:
            raise ValueError(
                "Full snapshot/neighbor validation failed: " + str(check.to_dict())
            )
        for (d, i), code in events.items():
            if code is None and reference[d][i] in SPECIAL and roster[d][i] in SPECIAL:
                raise ValueError("Cancelled duty was retained or recreated")
        for d, row in roster.items():
            for i, c in row.items():
                if (
                    c != old[d][i]
                    and c in SHIFTS
                    and code_start(d, c, local.months[month]["rules"]) <= stamp
                ):
                    raise ValueError("Repair added elapsed work")
        return full

    stages = []
    legal = validate(local, old, locked_cells=locks).valid and not any(
        code is None and old[d][i] in SPECIAL for (d, i), code in events.items()
    )
    stable = deepcopy(old) if legal else None
    if not legal:
        a = model.Clone()
        a.Minimize(count_expr)
        base_names = ("HOLIDAY_KEEP", "EDIT_COUNT")
        repaired = solve_prepared(
            local,
            a,
            x,
            base_expr,
            base_names,
            scales=dict.fromkeys(base_names, 1),
            time_limit=min(time_limit, hard_seconds + 2 * stage_seconds),
            stage_time_limits={"HARD": hard_seconds},
            stage_time_limit=stage_seconds,
            workers=workers,
            initial_schedule=old,
            locked_cells=locks,
            candidate_check=lambda solver, roster: ensure(roster),
            continue_on_feasible=True,
            tighten=True,
            hint_all_variables=True,
            on_stage=lambda row: (
                stages.append({**row, "phase": "FEASIBILITY"}),
                log({**row, "phase": "FEASIBILITY"}),
            ),
            lower_bounds=dict.fromkeys(base_names, 0),
            lock_optimal=False,
        )
        if repaired.schedule is None or repaired.status in (
            "MODEL_ERROR",
            "MODEL_INVALID",
            "VALIDATION_FAILED",
            "INFEASIBLE",
        ):
            return {
                **result,
                "context": new.to_dict(),
                "status": "NO_VALIDATED_CANDIDATE",
                "solver_status": repaired.status,
                "message": repaired.message,
                "stages": stages,
            }
        stable = repaired.schedule
    bundle = compile_projection(
        model,
        x,
        local,
        p,
        order=selected,
        reference=old,
        policy=MonthlyPolicy.create(work_band, night_band, mix_band),
        announced_days=announced,
        tet_core_days=core,
        holiday_ctx=new,
        holiday_reference=reference,
    )
    expr = bundle["expressions"]
    if max_edits is not None:
        model.Add(expr["EDIT_COUNT"] <= max_edits)

    def check(solver, roster):
        ensure(roster)
        bundle["check"](solver, roster)

    ensure(stable)
    from autoshift.metrics.credit import WORK

    work_budget = sum(
        stable[d][i] in WORK["SHIFT"]
        for d in local.days
        for i, person in local.staff[d].items()
        if person["role"] == "SHIFT"
    )
    group_work = sum(
        x.get((d, i, c), 0)
        for d in local.days
        for i, person in local.staff[d].items()
        if person["role"] == "SHIFT"
        for c in WORK["SHIFT"]
    )
    if preserve_work_budget:
        model.Add(group_work <= work_budget)
    n = sum(stable[d][i] != c for d, row in old.items() for i, c in row.items())
    edit_limit = (
        max_edits
        if core
        else min(
            n + extra_changes, max_edits if max_edits is not None else n + extra_changes
        )
    )
    if edit_limit is not None:
        model.Add(expr["EDIT_COUNT"] <= edit_limit)
    final = stable
    solver_status = "NO_CHANGE"
    if n or core:
        solved = solve_prepared(
            local,
            model,
            x,
            expr,
            bundle["names"],
            scales=bundle["scales"],
            initial_schedule=stable,
            locked_cells=locks,
            verify_seed=True,
            tighten=True,
            hint_all_variables=True,
            candidate_check=check,
            continue_on_feasible=True,
            keep_best_vector=True,
            lock_optimal=False,
            lower_bounds={v: 0 for v in bundle["names"] if v != "REST_WEEKEND"},
            time_limit=max(0.1, time_limit - (monotonic() - started)),
            stage_time_limit=stage_seconds,
            workers=workers,
            solver_parameters={"cp_model_presolve": False},
            on_stage=lambda row: (
                stages.append({**row, "phase": "IMPROVE"}),
                log({**row, "phase": "IMPROVE"}),
            ),
        )
        if solved.schedule is None or solved.status in (
            "MODEL_ERROR",
            "MODEL_INVALID",
            "VALIDATION_FAILED",
            "INFEASIBLE",
        ):
            raise ValueError(
                "Repair refinement rejected: " + solved.status + ": " + solved.message
            )
        final = solved.schedule
        solver_status = solved.status
    full = ensure(final)
    scored = bundle["evaluate"](final)
    density = score_density(old, final, local.days, 7)
    event_keys = set(events)
    bkd_keys = {k for k, v in events.items() if v == "BKD"}
    without_events = sum(
        final[d][i] != c
        for d, row in old.items()
        for i, c in row.items()
        if (d, i) not in event_keys
    )
    changed = [
        (d, i) for d, row in old.items() for i, c in row.items() if final[d][i] != c
    ]
    people = {i for d, i in changed}
    outside = bool(
        scored["scores"]["NIGHT_MONTH"]
        or scored["scores"]["WORK_MONTH"]
        or (
            core
            and (scored["scores"]["TET_CORE_FAIR"] or scored["scores"]["HOLIDAY_FAIR"])
        )
    )
    result.update(
        context=new.to_dict(),
        reference=deepcopy(reference),
        schedule=full,
        status="RESIDUAL_REMAINS"
        if outside
        else ("NO_CHANGE" if not changed else "TARGET_MET"),
        solver_status=solver_status,
        validation=validate(new, full, locked_cells=locks).to_dict(),
        model_audit="PASS",
        stages=stages,
        result=scored,
        before=bundle["evaluate"](old),
        stable=bundle["evaluate"](stable),
        changes_summary={
            "changed_cells": len(changed),
            "affected_people": len(people),
            "affected_ids": sorted(people),
            "fraction": len(changed) / sum(map(len, old.values())),
            "changed_excluding_bkd_cells": sum(
                final[d][i] != c
                for d, row in old.items()
                for i, c in row.items()
                if (d, i) not in bkd_keys
            ),
            "fraction_excluding_bkd_cells": sum(
                final[d][i] != c
                for d, row in old.items()
                for i, c in row.items()
                if (d, i) not in bkd_keys
            )
            / (sum(map(len, old.values())) - len(bkd_keys)),
            "changed_excluding_request_cells": without_events,
            "fraction_excluding_request_cells": without_events
            / (sum(map(len, old.values())) - len(event_keys))
            if sum(map(len, old.values())) > len(event_keys)
            else 0,
        },
        density=density,
        settings={
            "base_edits": n,
            "preserve_work_budget": preserve_work_budget,
            "shift_basic_budget": work_budget,
            "shift_basic_after": sum(
                final[d][i] in WORK["SHIFT"]
                for d in local.days
                for i, person in local.staff[d].items()
                if person["role"] == "SHIFT"
            ),
            "extra_changes": None if core else extra_changes,
            "edit_limit": edit_limit,
            "work_band": work_band,
            "night_band": night_band,
            "scope": "selected month only; outside dates and physical-time locks unchanged",
            "tet_core_policy": "equal eligible-person exposure; normal holidays outside core"
            if core
            else None,
        },
        monthly_targets_met=not outside,
        database_written=False,
        elapsed_seconds=monotonic() - started,
    )
    return result


def run_tet_repair(ctx, reference, *, month, core_days, as_of, changes=(), **kwargs):
    """Explicit exception for chosen Tet core dates; normal holiday rules elsewhere.

    All dates must already be holidays in the selected month. Eligibility and
    hard shift permissions are never bypassed. Use max_edits to bound disruption.
    """
    if not core_days:
        raise ValueError("Declare at least one Tet core date")
    return run_repair(
        ctx,
        reference,
        month=month,
        changes=list(changes),
        as_of=as_of,
        tet_core_days=core_days,
        **kwargs,
    )
