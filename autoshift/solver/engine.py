"""Feasibility and lexicographic minimization. Strict mode remains default.
Optional bounded stages protect incumbents even without an optimality proof.
"""

from dataclasses import dataclass, field
from time import monotonic
from .constraints import build_model
from autoshift.rules import validate


@dataclass
class SolveResult:
    status: str
    schedule: dict | None = None
    stages: list = field(default_factory=list)
    message: str = ""
    validation: dict | None = None


def solve(
    ctx,
    *,
    objectives=(),
    locked_cells=None,
    require_future=False,
    time_limit=30.0,
    workers=1,
    initial_schedule=None,
    stage_time_limit=None,
    continue_on_feasible=False,
    on_stage=None,
    planning_targets=None,
):
    """Convenience entry point using the same 8.5 catalogue and live projection.

    Workflow adapters add history, annual OT gates and operational input checks.
    This function never freezes a resource-stage roster or invents OT inputs.
    """
    if (
        not isinstance(time_limit, (int, float))
        or not 0 < time_limit < float("inf")
        or type(workers) is not int
        or workers < 1
    ):
        raise ValueError("Positive finite time_limit and workers required")
    if stage_time_limit is not None and not 0 < stage_time_limit < float("inf"):
        raise ValueError("Positive finite stage_time_limit required")
    from .projection import compile_projection

    started = monotonic()
    model, x, p = build_model(ctx, locked_cells, require_future)
    bundle = compile_projection(
        model,
        x,
        ctx,
        p,
        order=tuple(objectives),
        reference=ctx.reference or None,
        planning_targets=planning_targets,
    )
    if (
        initial_schedule is not None
        and not validate(
            ctx,
            initial_schedule,
            locked_cells=locked_cells,
            require_future=require_future,
        ).valid
    ):
        raise ValueError("Initial schedule failed independent validation")
    return solve_prepared(
        ctx,
        model,
        x,
        bundle["expressions"],
        bundle["names"],
        scales=bundle["scales"],
        locked_cells=locked_cells,
        require_future=require_future,
        initial_schedule=initial_schedule,
        time_limit=time_limit,
        workers=workers,
        stage_time_limit=stage_time_limit,
        continue_on_feasible=continue_on_feasible,
        on_stage=on_stage,
        started=started,
        candidate_check=bundle["check"],
        verify_seed=initial_schedule is not None,
        tighten=True,
        hint_all_variables=True,
    )


def solve_prepared(
    ctx,
    model,
    x,
    exprs,
    names,
    *,
    scales,
    time_limit,
    workers,
    locked_cells=None,
    require_future=False,
    initial_schedule=None,
    stage_time_limit=None,
    continue_on_feasible=False,
    on_stage=None,
    started=None,
    stage_time_limits=None,
    verify_seed=False,
    candidate_check=None,
    lower_bounds=None,
    tighten=False,
    on_stage_start=None,
    solver_parameters=None,
    hint_all_variables=False,
    keep_best_vector=False,
    stage_model_factory=None,
    objective_allowances=None,
    lock_optimal=True,
):
    """Shared stage runner. Annual mode can prove seed parity, then preserve
    incumbents across timeouts. Default FRESH semantics remain unchanged.
    candidate_check(solver, roster) verifies all compiled metric expressions.
    keep_best_vector preserves a verified prior schedule on objective ties when
    a solve improves no earlier priority but worsens a later one. Default off
    keeps existing workflows unchanged. REPAIR enables it for bounded refinement.
    """
    from ortools.sat.python import cp_model

    started = monotonic() if started is None else started
    stages = []
    best = None
    all_optimal = True
    proven = []
    values = {}
    hint = initial_schedule
    full_hint = None
    lower_bounds = lower_bounds or {}
    stage_time_limits = stage_time_limits or {}
    allowances = dict(objective_allowances or {})
    if any(
        n not in names or type(v) is not int or v < 0 for n, v in allowances.items()
    ):
        raise ValueError("Invalid objective allowance")
    protected_caps = {}

    def finish(status, message=""):
        if best is None:
            return SolveResult(status, stages=stages, message=message)
        check = validate(
            ctx, best, locked_cells=locked_cells, require_future=require_future
        )
        if not check.valid:
            return SolveResult(
                "VALIDATION_FAILED",
                stages=stages,
                message="Independent validation rejected candidate.",
                validation=check.to_dict(),
            )
        return SolveResult(status, best, stages, message, check.to_dict())

    for name in (None, *names):
        remaining = time_limit - (monotonic() - started)
        if remaining <= 0:
            return finish(
                "FEASIBLE" if best else "UNKNOWN",
                "Time budget exhausted before next stage.",
            )
        label = name or "HARD"
        if name is not None and tighten and best is not None:
            if name not in allowances:
                model.Add(exprs[name] <= values[name])
            if name in lower_bounds and values[name] == lower_bounds[name]:
                record = {
                    "name": name,
                    "status": "OPTIMAL",
                    "seconds": 0.0,
                    "value": values[name],
                    "bound": values[name],
                    "scale": scales[name],
                    "proof": "INTEGER_LOWER_BOUND",
                }
                protected_caps[name] = values[name] + allowances.get(name, 0)
                model.Add(exprs[name] <= protected_caps[name])
                stages.append(record)
                proven.append(name)
                if on_stage:
                    on_stage(record.copy())
                continue
        if on_stage_start is not None:
            on_stage_start(label)
        if name is not None:
            model.Minimize(exprs[name])
        model.ClearHints()
        if hint_all_variables and full_hint is not None:
            for j, value in enumerate(full_hint):
                model.AddHint(model.GetIntVarFromProtoIndex(j), value)
        if best is not None or hint is not None:
            h = best if best is not None else hint
            if full_hint is None or not hint_all_variables:
                for (d, i, c), var in x.items():
                    model.AddHint(var, int(h.get(d, {}).get(i) == c))
        solver = cp_model.CpSolver()
        cap = stage_time_limits.get(label, stage_time_limit)
        solver.parameters.max_time_in_seconds = (
            min(remaining, cap) if cap else remaining
        )
        if verify_seed and name is None:
            solver.parameters.fix_variables_to_their_hinted_value = True
        solver.parameters.num_search_workers = workers
        solver.parameters.random_seed = 42
        for key, value in (solver_parameters or {}).items():
            setattr(solver.parameters, key, value)
        trial_model = model
        stage_metadata = {}
        if name is not None and stage_model_factory is not None:
            trial_model, parameters, stage_metadata = stage_model_factory(
                name, model, best
            )
            for key, value in parameters.items():
                setattr(solver.parameters, key, value)
        status = solver.Solve(trial_model)
        record = {
            "name": name or "HARD",
            "status": solver.StatusName(status),
            "seconds": solver.WallTime(),
            **stage_metadata,
        }
        stages.append(record)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            if (
                status == cp_model.UNKNOWN
                and tighten
                and best is not None
                and name is not None
            ):
                record.update(
                    value=values[name],
                    scale=scales[name],
                    value_source="VERIFIED_INCUMBENT",
                    bound=solver.BestObjectiveBound(),
                )
            if on_stage is not None:
                on_stage(record.copy())
            if status in (cp_model.MODEL_INVALID, cp_model.INFEASIBLE) and (
                best is not None or verify_seed
            ):
                return SolveResult(
                    "MODEL_ERROR",
                    stages=stages,
                    message="A protected prior solution should still be feasible.",
                )
            if tighten and best is not None and status == cp_model.UNKNOWN:
                all_optimal = False
                # Current tier already bounded by the verified incumbent.
                protected_caps[name] = values[name] + allowances.get(name, 0)
                model.Add(exprs[name] <= protected_caps[name])
                proven.append(name)
                continue
            return finish(
                "FEASIBLE" if best else solver.StatusName(status),
                "No new incumbent at this stage.",
            )
        prior_best, prior_values, prior_hint = best, values, full_hint
        best = {d: {} for d in ctx.days}
        for (d, i, c), v in x.items():
            if solver.Value(v):
                best[d][i] = c
        if hint_all_variables:
            full_hint = [
                solver.Value(model.GetIntVarFromProtoIndex(j))
                for j in range(len(model.Proto().variables))
            ]
        if candidate_check is not None:
            try:
                candidate_check(solver, best)
                values = {
                    n: solver.Value(exprs[n])
                    if not isinstance(exprs[n], int)
                    else exprs[n]
                    for n in names
                }
            except ValueError as exc:
                return SolveResult("VALIDATION_FAILED", stages=stages, message=str(exc))
        else:
            values = {
                n: solver.Value(exprs[n]) if not isinstance(exprs[n], int) else exprs[n]
                for n in names
            }
        if (
            keep_best_vector
            and prior_best is not None
            and tuple(prior_values[n] for n in names) <= tuple(values[n] for n in names)
        ):
            best, values, full_hint = prior_best, prior_values, prior_hint
        if tighten and name is not None:
            for n in proven:
                if n not in allowances:
                    protected_caps[n] = values[n]
                model.Add(exprs[n] <= protected_caps[n])
        if name is not None:
            value = (
                values[name]
                if keep_best_vector
                else (
                    solver.Value(exprs[name])
                    if not isinstance(exprs[name], int)
                    else exprs[name]
                )
            )
            record.update(
                value=value, bound=solver.BestObjectiveBound(), scale=scales[name]
            )
            if on_stage is not None:
                on_stage(record.copy())
            protected_caps[name] = value + allowances.get(name, 0)
            if status != cp_model.OPTIMAL:
                all_optimal = False
                if not continue_on_feasible:
                    return finish(
                        "FEASIBLE", f"{name} not proven optimal; lower tiers not run."
                    )
                model.Add(exprs[name] <= protected_caps[name])
            elif lock_optimal and name not in allowances and trial_model is model:
                model.Add(exprs[name] == value)
            else:
                model.Add(exprs[name] <= protected_caps[name])
            proven.append(name)
        elif on_stage is not None:
            on_stage(record.copy())
    return finish(
        "OPTIMAL" if names and all_optimal else "FEASIBLE",
        "All requested tiers completed.",
    )
