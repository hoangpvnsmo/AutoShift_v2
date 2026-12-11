"""8.5 FRESH: one live model and one ORDER; no resource/quality freeze."""

from time import monotonic
from autoshift.rules import validate
from autoshift.rules.admin_policy import activate_admin_policy
from autoshift.metrics import freeze_resources, calculate_metrics
from autoshift.metrics.credit import complete_month
from autoshift.metrics.monthly_fairness import MonthlyPolicy
from autoshift.solver.constraints import build_model
from autoshift.solver.projection import compile_projection
from autoshift.solver.engine import solve_prepared
from .objective_policy import FRESH_ORDER


def run_fresh(
    ctx,
    *,
    time_limit=240,
    stage_time_limit=20,
    workers=4,
    order=None,
    planning_targets=None,
    full_ctx=None,
    history=None,
    allow_event_block=False,
    work_band=1,
    night_band=0,
    year_work_band=1,
    year_night_band=1,
    on_stage=None,
):
    started = monotonic()
    if (len(ctx.months) != 1 and not allow_event_block) or not all(
        complete_month(ctx, m) for m in ctx.months
    ):
        raise ValueError(
            "FRESH requires complete months; ANNUAL may supply a holiday event block"
        )
    if (
        ctx.reference
        or ctx.reference_versions
        or any(
            c.get("v1_approved_at")
            or any(c.get(k) is not None for k in ("v0_id", "v1_id", "v2_id"))
            for c in ctx.months.values()
        )
    ):
        raise ValueError("FRESH cannot overwrite existing/approved schedules")
    if (
        not 0 < time_limit < float("inf")
        or not 0 < stage_time_limit < float("inf")
        or type(workers) is not int
        or workers < 1
    ):
        raise ValueError("Positive finite time budgets and workers required")
    ctx = activate_admin_policy(ctx, ctx.start)
    if full_ctx is not None:
        full_ctx = activate_admin_policy(full_ctx, full_ctx.start)
    selected = tuple(FRESH_ORDER if order is None else order)
    from autoshift.solver.objective_registry import validate_inputs

    validate_inputs(
        selected, planning=planning_targets is not None, year_scope=full_ctx is not None
    )
    model, x, p = build_model(ctx)
    feasibility = model.Clone()
    # Guide feasibility with the first cheap selected goal. No extra policy,
    # resource freeze or warm-start bound is added to the main model.
    from autoshift.solver.objectives import expression, SUPPORTED

    if selected and selected[0] in SUPPORTED:
        feasibility.Minimize(
            expression(
                feasibility, x, ctx, p, selected[0], planning_targets=planning_targets
            )
        )
    feasible = solve_prepared(
        ctx,
        feasibility,
        x,
        {},
        (),
        scales={},
        workers=workers,
        time_limit=min(max(30, 3 * stage_time_limit), time_limit),
        continue_on_feasible=True,
        on_stage=(lambda row: on_stage({**row, "phase": "FEASIBILITY"}))
        if on_stage
        else None,
    )
    if feasible.schedule is None:
        return {
            "version": "8.5",
            "status": feasible.status,
            "message": feasible.message,
            "schedule": None,
            "stages": feasible.stages,
            "order": list(selected),
            "elapsed_seconds": monotonic() - started,
            "database_written": False,
        }
    bundle = compile_projection(
        model,
        x,
        ctx,
        p,
        order=selected,
        full_ctx=full_ctx,
        history=history,
        planning_targets=planning_targets,
        policy=MonthlyPolicy.create(work_band, night_band, 1, year_night_band),
        year_work_band=year_work_band,
    )

    def check(solver, roster):
        bundle["check"](solver, roster)
        if full_ctx is not None:
            checked = validate(full_ctx, {**(history or {}), **roster})
            if not checked.valid:
                raise ValueError(
                    "ANNUAL prefix/neighbor validation failed: "
                    + str(checked.to_dict())
                )

    solved = solve_prepared(
        ctx,
        model,
        x,
        bundle["expressions"],
        bundle["names"],
        scales=bundle["scales"],
        time_limit=max(0.1, time_limit - (monotonic() - started)),
        workers=workers,
        stage_time_limit=stage_time_limit,
        stage_time_limits={"HARD": max(20, stage_time_limit)},
        initial_schedule=feasible.schedule,
        verify_seed=True,
        continue_on_feasible=True,
        candidate_check=check,
        on_stage=on_stage,
        tighten=True,
        hint_all_variables=True,
        lower_bounds={n: 0 for n in bundle["names"] if n != "REST_WEEKEND"},
        lock_optimal=False,
        solver_parameters={
            "cp_model_presolve": False,
            "cp_model_probing_level": 0,
            "symmetry_level": 0,
        },
    )
    result = {
        "version": "8.5",
        "context": ctx.to_dict(),
        "status": solved.status,
        "message": solved.message,
        "schedule": solved.schedule,
        "order": list(selected),
        "stages": [{**row, "phase": "FEASIBILITY"} for row in feasible.stages]
        + solved.stages,
        "validation": solved.validation,
        "elapsed_seconds": monotonic() - started,
        "planning_targets": planning_targets,
        "database_written": False,
    }
    if solved.schedule is not None:
        result.update(
            metrics=calculate_metrics(
                ctx, solved.schedule, planning_targets=planning_targets
            ),
            resources=freeze_resources(ctx, solved.schedule),
            fairness=bundle["evaluate"](solved.schedule),
            completed_stages=[s["name"] for s in solved.stages if "value" in s],
        )
    return result
