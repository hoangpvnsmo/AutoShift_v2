"""Refine a YEAR BALANCE hint without changing the frozen OT entitlement.

Use the already compiled live model and its independent candidate checker.
All temporary objective bounds stay on a clone. They must never freeze ADMIN
counts, monthly counts or edit positions in the subsequent main optimization.
"""

from copy import deepcopy
from time import monotonic

from autoshift.solver.engine import solve_prepared


WARM_ORDER = ("EXCESS", "HOLIDAY_KEEP", "ADMIN_USE", "EDIT_COUNT")


def refine_live_seed(
    model,
    x,
    local,
    seed,
    expressions,
    *,
    locked,
    seconds,
    workers,
    candidate_check,
    seed_excess,
    log=print,
):
    """Spend a bounded seed budget on annual + monthly live EXCESS first.

    ``seed_excess`` is independently scored with zero planning allocation.
    HARD minimizes the same EXCESS while fixing the hinted roster, so a free
    planning allocation cannot make its initial monthly score arbitrarily bad.
    A timeout without a checked candidate retains the supplied valid seed.
    """
    started = monotonic()
    report = {
        "policy": list(WARM_ORDER),
        "stages": [],
        "accepted": False,
        "before_excess_minutes": seed_excess,
    }
    if seconds <= 0:
        report["status"] = "SKIPPED"
        return deepcopy(seed), report
    trial = model.Clone()
    trial.ClearHints()
    # This is a daytime-relief neighborhood, not a fresh roster rebuild.
    # Without this temporary guard, short EXCESS searches can randomize night
    # duties before the main fairness tiers get their turn. The main model is
    # untouched and retains all its original SHIFT reassignment permissions.
    for (day, employee, code), variable in x.items():
        if code == "1":
            trial.Add(variable == int(seed[day][employee] == "1"))
    report["night_positions"] = "preserved in warm refinement only"
    trial.Minimize(expressions["EXCESS"])
    trial.Add(expressions["EXCESS"] <= seed_excess)
    # Reserve most of this phase for EXCESS. Lower priorities use only the
    # remaining budget and cannot worsen an attained EXCESS value.
    hard_budget = min(3.0, max(0.1, seconds * 0.10))
    stage_budgets = {"HARD": hard_budget, "EXCESS": seconds * 0.70}
    stage_budgets.update({name: max(0.1, seconds * 0.07) for name in WARM_ORDER[1:]})
    checked = []

    def check(solver, roster):
        candidate_check(solver, roster)
        checked.append((roster, solver.Value(expressions["EXCESS"])))

    def emit(row):
        log({"phase": "LIVE_CP_SEED", **row})

    result = solve_prepared(
        local,
        trial,
        x,
        expressions,
        WARM_ORDER,
        scales={name: 480 if name == "EXCESS" else 1 for name in WARM_ORDER},
        locked_cells=locked,
        initial_schedule=seed,
        verify_seed=True,
        time_limit=seconds,
        stage_time_limits=stage_budgets,
        workers=workers,
        tighten=True,
        continue_on_feasible=True,
        hint_all_variables=True,
        keep_best_vector=True,
        candidate_check=check,
        lower_bounds=dict.fromkeys(WARM_ORDER, 0),
        solver_parameters={"cp_model_presolve": False},
        on_stage=emit,
    )
    report.update(
        status=result.status,
        stages=result.stages,
        seconds=round(monotonic() - started, 3),
    )
    if result.status in (
        "MODEL_ERROR",
        "MODEL_INVALID",
        "VALIDATION_FAILED",
        "INFEASIBLE",
    ):
        # A checked incumbent should remain feasible. Do not hide an accounting
        # mismatch behind an apparently successful fallback.
        raise ValueError(
            "YEAR BALANCE live warm start: " + result.status + ": " + result.message
        )
    if result.schedule is None:
        report["fallback"] = "validated greedy seed; no checked CP candidate"
        return deepcopy(seed), report
    excess = min(value for roster, value in checked if roster == result.schedule)
    report.update(accepted=result.schedule != seed, after_excess_minutes=excess)
    return result.schedule, report
