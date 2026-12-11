"""Select among verified hints using the SAME ordered policy as the main solve."""

from copy import deepcopy


def select_seed(candidates, names, *, admissible, evaluate):
    """A lower resource score cannot silently replace a better higher-priority seed.

    Calendar validation alone is insufficient: admissible also checks the live
    annual OT gate, declared use and edit limits. Rejected intermediate hints are
    recorded. The scorer is independent of CP; these comparisons add no bounds.
    """
    best = None
    key = None
    report = {"order": list(names), "candidates": []}
    for label, roster in candidates:
        try:
            admissible(roster)
        except ValueError as exc:
            report["candidates"].append(
                {"name": label, "admissible": False, "reason": str(exc)}
            )
            continue
        scores = evaluate(roster)
        vector = tuple(scores[n] for n in names)
        report["candidates"].append(
            {"name": label, "admissible": True, "vector": vector}
        )
        if key is None or vector < key:
            best = deepcopy(roster)
            key = vector
            report["selected"] = label
    if best is None:
        raise ValueError("No hint passed calendar, OT and edit-budget validation")
    report["selected_vector"] = key
    return best, report


def combine_with_night_bands(
    model,
    x,
    local,
    roster,
    names,
    expressions,
    scales,
    *,
    evaluate,
    admissible,
    reference,
    locks,
    seconds,
    workers,
    log,
):
    """Try combining higher priorities with an already attained night bands and EXCESS.

    Constraints apply only to a CLONE used for a hint. If the combination is
    not found, main retains its full feasible set and the original public ORDER.
    This prevents a short holiday search from needlessly throwing away a good
    newcomer night distribution. It is not a new hard business rule.
    """
    from autoshift.solver.engine import solve_prepared

    before = evaluate(roster)
    protected = [n for n in ("NIGHT_YEAR", "NIGHT_MONTH", "EXCESS") if n in names]
    report = {
        "protected_zero_goals": [n for n in protected if before[n] == 0],
        "protected_hint_bounds": {n: before[n] for n in protected},
        "stages": [],
    }
    if not set(protected) & {"NIGHT_YEAR", "NIGHT_MONTH"} or not seconds > 0:
        return roster, {**report, "status": "SKIPPED_NO_NIGHT_GOAL"}
    last = max(names.index(n) for n in protected if n in ("NIGHT_YEAR", "NIGHT_MONTH"))
    prefix = tuple(names[: last + 1])
    if all(before[n] == 0 for n in prefix):
        return roster, {**report, "status": "SKIPPED_PREFIX_ALREADY_ZERO"}
    trial = model.Clone()
    trial.ClearHints()
    trial.ClearObjective()
    for n in protected:
        trial.Add(expressions[n] <= before[n])

    def check(solver, partial):
        full = {**reference, **partial}
        admissible(full)
        actual = evaluate(full)
        for n in set(prefix) | set(protected):
            value = (
                expressions[n]
                if isinstance(expressions[n], int)
                else solver.Value(expressions[n])
            )
            if value != actual[n]:
                raise ValueError("Priority seed independent parity failed: " + n)

    solved = solve_prepared(
        local,
        trial,
        x,
        expressions,
        prefix,
        scales={n: scales[n] for n in prefix},
        initial_schedule={d: roster[d] for d in local.days},
        locked_cells=locks,
        verify_seed=True,
        tighten=True,
        hint_all_variables=True,
        continue_on_feasible=True,
        keep_best_vector=True,
        lock_optimal=False,
        candidate_check=check,
        lower_bounds={n: 0 for n in prefix if n != "REST_WEEKEND"},
        time_limit=seconds,
        stage_time_limit=max(0.1, seconds - 2),
        workers=workers,
        solver_parameters={
            "cp_model_presolve": False,
            "cp_model_probing_level": 0,
            "symmetry_level": 0,
        },
        on_stage=lambda row: log({"phase": "PRIORITY_SEED", **row}),
    )
    report.update(status=solved.status, stages=solved.stages)
    if solved.status in (
        "MODEL_ERROR",
        "MODEL_INVALID",
        "VALIDATION_FAILED",
        "INFEASIBLE",
    ):
        raise ValueError(
            "Priority seed rejected: " + solved.status + ": " + solved.message
        )
    if solved.schedule is None:
        return roster, report
    combined = {**reference, **solved.schedule}
    after = evaluate(combined)
    report.update(
        before=[before[n] for n in prefix],
        after=[after[n] for n in prefix],
        order=list(prefix),
    )
    if tuple(after[n] for n in names) < tuple(before[n] for n in names):
        return combined, report
    return roster, report
