"""OT-neutral resource repair before freezing annual relief eligibility."""

from copy import deepcopy
from autoshift.metrics.credit import WORK
from autoshift.rules.definitions import SHIFTS, active_staff
from autoshift.rules import validate
from autoshift.solver.engine import solve_prepared


def structural_baseline(
    model,
    x,
    local,
    reference,
    initial,
    *,
    locked,
    stage_seconds,
    time_limit,
    workers,
    announced=(),
    stabilize_edits=False,
    log=print,
    first_goal=None,
    full_ctx=None,
    full_reference=None,
):
    m = model.Clone()
    m.ClearObjective()
    m.ClearHints()
    terms = []
    for month in local.months:
        days = [d for d in local.days if d[:7] == month]
        for i, p in active_staff(local.staff[days[0]]).items():
            if p["role"] != "SHIFT":
                continue
            w = sum(x.get((d, i, c), 0) for d in days for c in WORK[p["role"]])
            e = m.NewIntVar(0, 480 * len(days), f"base_excess_{month}_{i}")
            m.AddMaxEquality(e, [0, 480 * w - 480 * local.standard_work[month][i]])
            terms.append(e)
    expr = {
        "BASE_MONTH_EXCESS": sum(terms),
        "BASE_ADMIN": sum(
            v
            for (d, i, c), v in x.items()
            if d not in local.holidays
            and d not in local.holidays
            and c in SHIFTS
            and local.staff[d][i]["role"] == "ADMIN"
        ),
        "BASE_ANNOUNCED": sum(
            1 - x.get((d, i, c), 0)
            for d, row in reference.items()
            if d in announced
            for i, c in row.items()
        ),
        "BASE_EDITS": sum(
            1 - x.get((d, i, c), 0)
            for d, row in reference.items()
            for i, c in row.items()
        ),
    }
    if stabilize_edits:
        # In time-bounded REPLAN, use edits as a search tie-break from the
        # beginning. Otherwise equivalent resource repairs can randomize the
        # whole horizon and leave too much work for the final EDIT_COUNT stage.
        # Each weight exceeds the COMPLETE range of the lower priorities.
        # Default off: existing YEAR BALANCE behavior is unchanged.
        edit_range = sum(len(row) for row in reference.values()) + 1
        admin_range = (
            sum(
                p["role"] == "ADMIN"
                for d in local.days
                for p in local.staff[d].values()
            )
            + 1
        )
        expr = {
            "BASE_RESOURCE_SEED": (
                expr["BASE_MONTH_EXCESS"] * admin_range + expr["BASE_ADMIN"]
            )
            * edit_range
            + expr["BASE_EDITS"],
            **expr,
        }

    # Respect a leading holiday goal before the OT-neutral resource baseline.
    # This affects only this hint clone; no holiday slots are fixed in main.
    if first_goal == "HOLIDAY_FAIR":
        from autoshift.solver.holiday import holiday_expressions

        hctx = full_ctx or local
        href = full_reference or reference
        holiday = holiday_expressions(m, x, hctx, href)["HOLIDAY_FAIR"]
        expr = {"HOLIDAY_FAIR": holiday, **expr}

    def scores(s):
        ex = 0
        for month in local.months:
            days = [d for d in local.days if d[:7] == month]
            for i, p in active_staff(local.staff[days[0]]).items():
                if p["role"] != "SHIFT":
                    continue
                count = sum(s[d][i] in WORK[p["role"]] for d in days)
                ex += max(0, 480 * (count - local.standard_work[month][i]))
        result = {
            "BASE_MONTH_EXCESS": ex,
            "BASE_ADMIN": sum(
                d not in local.holidays
                and c in SHIFTS
                and local.staff[d][i]["role"] == "ADMIN"
                for d in local.days
                for i, c in s[d].items()
            ),
            "BASE_ANNOUNCED": sum(
                s[d].get(i) != c
                for d, row in reference.items()
                if d in announced
                for i, c in row.items()
            ),
            "BASE_EDITS": sum(
                s[d].get(i) != c for d, row in reference.items() for i, c in row.items()
            ),
        }
        if stabilize_edits:
            result["BASE_RESOURCE_SEED"] = (
                result["BASE_MONTH_EXCESS"] * admin_range + result["BASE_ADMIN"]
            ) * edit_range + result["BASE_EDITS"]
        if first_goal == "HOLIDAY_FAIR":
            from autoshift.metrics.holiday import holiday_score

            result["HOLIDAY_FAIR"] = holiday_score(hctx, {**href, **s})["HOLIDAY_FAIR"]
        return result

    def check(solver, s):
        for k, v in scores(s).items():
            compiled = expr[k] if isinstance(expr[k], int) else solver.Value(expr[k])
            if compiled != v:
                raise ValueError("Structural baseline independent parity failed: " + k)

    result = solve_prepared(
        local,
        m,
        x,
        expr,
        tuple(expr),
        scales=dict.fromkeys(expr, 1),
        locked_cells=locked,
        initial_schedule=initial,
        verify_seed=validate(local, initial, locked_cells=locked).valid,
        tighten=True,
        time_limit=max(0.1, time_limit),
        stage_time_limit=stage_seconds,
        workers=workers,
        continue_on_feasible=True,
        hint_all_variables=True,
        lower_bounds=dict.fromkeys(expr, 0),
        solver_parameters={"cp_model_presolve": False},
        candidate_check=check,
        on_stage=log,
    )
    if (
        result.schedule is None
        or not validate(local, result.schedule, locked_cells=locked).valid
    ):
        raise ValueError("No validated structural baseline: " + result.status)
    return deepcopy(result.schedule), {
        "status": result.status,
        "scores": scores(result.schedule),
        "stages": result.stages,
        "policy": "basic monthly excess then ADMIN then published edits and total edits; no OT relief",
    }
