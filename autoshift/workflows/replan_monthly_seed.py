"""Whole-horizon monthly-aware warm start; only the hint is returned.

ADMIN cells are temporarily fixed to the structural repair. The main optimizer
reopens them. Original-reference MAX_EDITS remains in the cloned core model.
Unlike chronological transfers, this search can exchange both shifts and OFF
days across all remaining months in one feasible schedule.
"""

from copy import deepcopy
from time import monotonic
from .replan_transfer_state import TransferState
from .replan_warm_start import improve_seed
from .replan_swap_seed import swap_seed

from autoshift.metrics.credit import WORK
from autoshift.metrics.participation_monthly import monthly_scores
from autoshift.metrics.replan_scores import independent_scores
from autoshift.solver.participation_fairness import compile_fairness
from autoshift.solver.engine import solve_prepared
from .objective_policy import REPLAN_SEED_ORDER


def monthly_seed(
    model,
    x,
    local,
    ctx,
    original,
    initial,
    cut,
    tasks,
    rows,
    scale,
    band,
    spec,
    policy,
    profile,
    edit_ref,
    announced,
    window,
    opening,
    locks,
    seconds,
    workers,
    log,
    max_edits=None,
    on_checkpoint=None,
):
    started = monotonic()
    initial_scores = independent_scores(
        ctx,
        original,
        initial,
        cut,
        tasks,
        rows,
        scale,
        profile,
        edit_ref,
        announced,
        window,
        {},
        opening,
    )
    state = TransferState(ctx, initial, tasks, spec, scale, policy, edit_ref, max_edits)
    initial, transfer_stage = improve_seed(
        ctx,
        original,
        initial,
        cut,
        initial_scores,
        scale,
        band,
        locks,
        {},
        announced,
        min(seconds * 0.4, 35),
        log,
        monthly_state=state,
    )
    if on_checkpoint:
        on_checkpoint("MONTH_TRANSFER_SEED", initial)
    initial, swap_stage = swap_seed(
        ctx,
        original,
        initial,
        cut,
        tasks,
        rows,
        scale,
        band,
        spec,
        policy,
        profile,
        edit_ref,
        announced,
        window,
        opening,
        locks,
        min(seconds * 0.25, max(0, seconds - (monotonic() - started))),
        max_edits,
        log,
    )
    if on_checkpoint:
        on_checkpoint("MONTH_TYPE_SWAP_SEED", initial)
    remaining = seconds - (monotonic() - started)
    if remaining <= 0.1:
        return initial, [transfer_stage, swap_stage]
    m = model.Clone()
    m.ClearObjective()
    m.ClearHints()
    for (day, employee), code in locks.items():
        m.Add(x.get((day, employee, code), 0) == 1)
    for (d, i, c), var in x.items():
        if ctx.staff[d][i]["role"] == "ADMIN":
            m.Add(var == int(initial[d].get(i) == c))
    # Preserve neutral basic monthly excess, without applying any OT relief.
    excess = []
    initial_excess = 0
    for month in local.months:
        days = [d for d in local.days if d[:7] == month]
        for i, person in ctx.staff[days[0]].items():
            if person["role"] == "INACTIVE":
                continue
            codes = WORK[person["role"]]
            v = m.NewIntVar(0, 480 * len(days), f"seed_excess_{month}_{i}")
            m.AddMaxEquality(
                v,
                [
                    0,
                    480
                    * (
                        sum(x.get((d, i, c), 0) for d in days for c in codes)
                        - ctx.standard_work[month][i]
                    ),
                ],
            )
            excess.append(v)
            initial_excess += 480 * max(
                0,
                sum(initial[d].get(i) in codes for d in days)
                - ctx.standard_work[month][i],
            )
    m.Add(sum(excess) <= initial_excess)
    expressions = compile_fairness(
        m, x, ctx, ctx, original, cut, tasks, rows, scale, band, spec, policy
    )
    names = REPLAN_SEED_ORDER

    def evaluate(roster):
        full = {**deepcopy(original), **roster}
        result = independent_scores(
            ctx,
            original,
            full,
            cut,
            tasks,
            rows,
            scale,
            profile,
            edit_ref,
            announced,
            window,
            {},
            opening,
        )
        values = {
            "WORK_YEAR": sum(
                max(0, abs(v) - int(band * scale))
                for v in result["work_deviation_scaled"].values()
            )
        }
        values.update(
            monthly_scores(
                ctx, full, tasks, spec, scale, policy, result["night_deviation_scaled"]
            )["scores"]
        )
        return values

    before = evaluate(initial)
    if not any(before[n] for n in names):
        stage = {
            "name": "MONTHLY_SEED",
            "status": "SKIPPED_WITHIN_BANDS",
            "seconds": 0,
            "scope": "SHIFT_ONLY_ALL_REMAINING_MONTHS",
        }
        log(stage)
        return initial, [transfer_stage, swap_stage, stage]

    checked_roster = {d: initial[d] for d in local.days}

    def check(solver, roster):
        nonlocal checked_roster
        values = evaluate(roster)
        for key in names:
            expr = expressions[key]
            actual = expr if isinstance(expr, int) else solver.Value(expr)
            if actual != values[key]:
                raise ValueError(
                    f"Monthly seed parity failed: {key}: {actual} != {values[key]}"
                )
        checked_roster = roster

    def report_stage(row):
        log({**row, "phase": "MONTHLY_SEED"})
        if on_checkpoint:
            on_checkpoint("MONTHLY_SEED:" + row["name"], {**original, **checked_roster})

    result = solve_prepared(
        local,
        m,
        x,
        expressions,
        names,
        scales=dict.fromkeys(names, scale),
        locked_cells=locks,
        initial_schedule={d: initial[d] for d in local.days},
        verify_seed=True,
        tighten=True,
        time_limit=max(0.1, remaining),
        stage_time_limit=max(0.1, remaining / len(names)),
        workers=workers,
        continue_on_feasible=True,
        hint_all_variables=True,
        lower_bounds=dict.fromkeys(names, 0),
        candidate_check=check,
        solver_parameters={"cp_model_presolve": False, "cp_model_probing_level": 0},
        on_stage=report_stage,
    )
    if result.schedule is None or result.status in ("MODEL_ERROR", "VALIDATION_FAILED"):
        raise ValueError(
            "Monthly seed failed: " + result.status + ": " + result.message
        )
    full = {**deepcopy(original), **result.schedule}
    stages = [
        {**r, "phase": "MONTHLY_SEED", "scope": "SHIFT_ONLY_ALL_REMAINING_MONTHS"}
        for r in result.stages
    ]
    stages.append(
        {
            "name": "MONTHLY_SEED",
            "status": result.status,
            "before": {n: before[n] for n in names},
            "after": {n: evaluate(full)[n] for n in names},
            "scope": "SHIFT_ONLY_ALL_REMAINING_MONTHS",
        }
    )
    return full, [transfer_stage, swap_stage, *stages]
