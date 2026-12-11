"""The 8.5 objective catalogue. No historical aliases or workflow-specific meaning.

Projection compilers supply expressions; the registry checks inputs before solve.
STABILITY is an explicit lexicographic composite, never a weighted sum.
"""

from dataclasses import dataclass
from types import MappingProxyType
from autoshift.workflows.objective_policy import expand_order


@dataclass(frozen=True)
class Objective:
    name: str
    description: str


_DESCRIPTIONS = {
    "HOLIDAY_FAIR": "Fair duty per holiday event; remainder goes to SHIFT first",
    "NIGHT_YEAR": "Outside-band cumulative night deviation by effective participation",
    "NIGHT_MONTH": "Outside-band monthly night deviation by effective participation",
    "WORK_YEAR": "Outside-band cumulative Q deviation by effective participation",
    "WORK_MONTH": "Outside-band monthly Q deviation by effective participation",
    "O01": "Positive basic work above personal monthly standard",
    "OT_PLAN_EXCESS": "Positive basic work above explicitly supplied planning targets",
    "EXCESS": "Positive annual Q excess plus future monthly planning excess, minutes",
    "ADMIN_USE": "Ordinary-day ADMIN shift count; holiday duty excluded",
    "ADMIN_FAIR": "Normalized annual and monthly ADMIN support deviation",
    "STABILITY": "Lexicographic EDIT_COUNT, EDIT_CLUSTER, EDIT_DAILY",
    "HOLIDAY_KEEP": "Changed original-reference cells on holidays",
    "ANNOUNCED_KEEP": "Changed original-reference cells on announced days",
    "TET_CORE_FAIR": "Equal duty among eligible SHIFT and ADMIN in selected Tet core",
    "MIX_YEAR": "Cumulative morning/afternoon ratio error",
    "MIX_MONTH": "Monthly morning/afternoon ratio error",
    "REST_ISOLATED": "Isolated OFF penalty",
    "REST_WEEKEND": "Negated count of complete weekends OFF",
    "ROTATION": "Single-type shift window penalty",
    "PREFERENCES": "Unmet PREFER / hit AVOID requests",
    "WEEKEND_FAIR": "Fair nonholiday weekend duties",
}
OBJECTIVES = MappingProxyType({n: Objective(n, d) for n, d in _DESCRIPTIONS.items()})
INTERNAL = frozenset(("EDIT_COUNT", "EDIT_CLUSTER", "EDIT_DAILY"))


def validate_public_order(names):
    expand_order(names)
    for n in names:
        if n not in OBJECTIVES:
            raise ValueError(
                f"Unknown 8.5 objective: {n}; choose from {tuple(OBJECTIVES)}"
            )


def validate_selection(names, expressions):
    if len(set(names)) != len(names):
        raise ValueError("Duplicate objective in ORDER")
    for n in names:
        if n not in OBJECTIVES and n not in INTERNAL:
            raise ValueError(f"Unknown 8.5 objective: {n}")
        if n not in expressions:
            raise ValueError(
                f"{n}: required inputs/scope are missing; no solve was started"
            )


def extend_objectives(model, x, ctx, p, names, expressions, resources=None):
    """Only optional local goals are added here. Shared live fairness is precompiled."""
    from .objectives import expression, SUPPORTED
    from autoshift.metrics import calculate_metrics

    additions = []
    for n in names:
        if n in expressions:
            continue
        if n == "WEEKEND_FAIR":
            from .weekend import weekend_expression
            from autoshift.metrics.participation import share_scale

            expressions[n] = weekend_expression(model, x, ctx, share_scale(ctx))
            additions.append(n)
            continue
        if n not in SUPPORTED:
            raise ValueError(f"{n}: missing year/reference/OT projection")
        expressions[n] = expression(model, x, ctx, p, n)
        additions.append(n)
    validate_selection(names, expressions)

    def independent(roster):
        if not additions:
            return {}
        metrics = calculate_metrics(ctx, roster)
        from autoshift.metrics.weekend import weekend_score

        return {
            n: (weekend_score(ctx, roster) if n == "WEEKEND_FAIR" else metrics[n])
            for n in additions
        }

    from autoshift.metrics.participation import share_scale

    return independent, {
        n: share_scale(ctx) if n == "WEEKEND_FAIR" else 1 for n in additions
    }


def validate_inputs(
    names,
    *,
    reference=False,
    planning=False,
    annual_ot=False,
    tet_core=False,
    year_scope=True,
):
    """Fail before any CP search when a selected goal lacks its declared inputs."""
    validate_public_order(names)
    for n in names:
        if n == "EXCESS" and not annual_ot:
            raise ValueError(
                "EXCESS requires annual OT projections; use YEAR BALANCE/REPLAN"
            )
        if n == "OT_PLAN_EXCESS" and not planning:
            raise ValueError("OT_PLAN_EXCESS requires explicit planning_targets")
        if n in ("STABILITY", "HOLIDAY_KEEP", "ANNOUNCED_KEEP") and not reference:
            raise ValueError(n + ": reference schedule required")
        if n == "TET_CORE_FAIR" and not tet_core:
            raise ValueError("TET_CORE_FAIR requires explicit core holiday dates")
        if n in ("NIGHT_YEAR", "WORK_YEAR", "MIX_YEAR") and not year_scope:
            raise ValueError(
                n + ": cumulative history/year scope required; use the MONTH goal here"
            )


def unmet_targets(scores, order):
    """Only selected zero-target/band goals determine TARGET_MET, not MIX diagnostics."""
    targets = {
        "HOLIDAY_FAIR",
        "TET_CORE_FAIR",
        "NIGHT_YEAR",
        "NIGHT_MONTH",
        "WORK_YEAR",
        "WORK_MONTH",
        "EXCESS",
        "O01",
        "OT_PLAN_EXCESS",
    }
    return {n: scores[n] for n in order if n in targets and scores.get(n, 0) > 0}
