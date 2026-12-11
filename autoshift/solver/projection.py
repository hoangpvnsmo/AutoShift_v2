"""Shared live projection for FRESH, ANNUAL and monthly REPAIR.

YEAR BALANCE and REPLAN use the same participation compiler and independent
scorers, with their additional OT ledger/gate projections. No frozen resource
counts select fairness targets. Q always includes actual shift OT and confirmed
external tasks; fixed BKD does not reduce entitlement.
"""

from collections import defaultdict
from fractions import Fraction
from autoshift.metrics.participation import fair_rows, annual_scores
from autoshift.metrics.participation_monthly import monthly_scores
from autoshift.metrics.annual_ot_gate import task_minutes
from autoshift.metrics.admin_support import support_profile, score_support
from autoshift.metrics.holiday import holiday_score
from autoshift.metrics.change_density import score_density
from autoshift.metrics import calculate_metrics
from autoshift.metrics.monthly_fairness import MonthlyPolicy
from autoshift.workflows.objective_policy import expand_order, fairness_scales
from .participation_fairness import compile_fairness
from .admin_objectives import admin_expressions, density_expressions
from .holiday import holiday_expressions
from .objectives import expression, SUPPORTED
from .objective_registry import validate_public_order, validate_selection


def compile_projection(
    model,
    x,
    local,
    p,
    *,
    order,
    full_ctx=None,
    history=None,
    reference=None,
    planning_targets=None,
    policy=None,
    year_work_band=1,
    window_days=7,
    announced_days=(),
    tet_core_days=(),
    holiday_ctx=None,
    holiday_reference=None,
):
    validate_public_order(order)
    names = expand_order(order)
    full_ctx = full_ctx or local
    history = history or {}
    holiday_context = holiday_ctx or full_ctx
    holiday_anchor = history if holiday_reference is None else holiday_reference
    holiday_days = local.days if holiday_ctx is not None else None
    reference = reference or {}
    policy = policy or MonthlyPolicy.create()
    tasks = task_minutes(full_ctx, {}, local.start)
    _, rows, scale = fair_rows(full_ctx, history, local.start, tasks)
    groups = defaultdict(dict)
    for i, entries in rows.items():
        for d, pool in entries:
            if d >= local.start:
                groups[d[:7]].setdefault(i, []).append((d, pool))
    spec = {
        "groups": dict(groups),
        "corrections": {
            m: {i: {"work": 0, "night": 0} for i in people}
            for m, people in groups.items()
        },
        "history": {
            i: {
                "days": sum(d < local.start for d, _ in entries),
                "work": Fraction(0),
                "night": Fraction(0),
            }
            for i, entries in rows.items()
        },
    }
    profile = support_profile(full_ctx, p.get("fixed"), eligible_from=local.start)
    band = int(Fraction(str(year_work_band)) * 480)
    expr = compile_fairness(
        model,
        x,
        full_ctx,
        full_ctx,
        history,
        local.start,
        tasks,
        rows,
        scale,
        band,
        spec,
        policy,
        include_mix=bool(set(names) & {"MIX_YEAR", "MIX_MONTH"}),
    )
    expr.update(
        admin_expressions(
            model, x, local, history=history, full_ctx=full_ctx, profile=profile
        )
    )
    expr.update(
        holiday_expressions(
            model,
            x,
            holiday_context,
            holiday_anchor,
            tet_core_days=tet_core_days,
            event_days=holiday_days,
        )
    )
    if reference:
        expr.update(density_expressions(model, x, reference, local.days, window_days))
        expr["HOLIDAY_KEEP"] = sum(
            1 - x.get((d, i, c), 0)
            for d, row in reference.items()
            if d in local.holidays
            for i, c in row.items()
        )
        expr["ANNOUNCED_KEEP"] = sum(
            1 - x.get((d, i, c), 0)
            for d, row in reference.items()
            if d in set(announced_days)
            for i, c in row.items()
        )
    for n in names:
        if n in SUPPORTED and n not in expr:
            expr[n] = expression(
                model, x, local, p, n, planning_targets=planning_targets
            )
    # ADMIN_USE is separate from support fairness.
    if "ADMIN_USE" in names:
        expr["ADMIN_USE"] = expression(model, x, local, p, "ADMIN_USE")
    if "WEEKEND_FAIR" in names:
        from .weekend import weekend_expression

        expr["WEEKEND_FAIR"] = weekend_expression(model, x, full_ctx, scale, history)
    validate_selection(names, expr)
    scales = fairness_scales(names, scale)
    if "WEEKEND_FAIR" in names:
        scales["WEEKEND_FAIR"] = scale

    def evaluate(roster):
        full = {**history, **roster}
        holiday_full = {**holiday_anchor, **roster}
        annual = annual_scores(full_ctx, full, tasks, rows, scale, band)
        monthly = monthly_scores(
            full_ctx, full, tasks, spec, scale, policy, annual["night_deviation_scaled"]
        )
        basic = calculate_metrics(local, roster, planning_targets=planning_targets)
        scores = {
            **annual["scores"],
            **monthly["scores"],
            **score_support(full_ctx, full, profile=profile),
            **holiday_score(
                holiday_context,
                holiday_full,
                holiday_anchor,
                tet_core_days=tet_core_days,
                event_days=holiday_days,
            ),
            **{n: basic[n] for n in names if n in basic},
        }
        # BASIC metrics have local holiday targets; restore the full event score.
        scores.update(
            holiday_score(
                holiday_context,
                holiday_full,
                holiday_anchor,
                tet_core_days=tet_core_days,
                event_days=holiday_days,
            )
        )
        if reference:
            scores.update(score_density(reference, roster, local.days, window_days))
            scores["HOLIDAY_KEEP"] = sum(
                roster[d].get(i) != c
                for d, row in reference.items()
                if d in local.holidays
                for i, c in row.items()
            )
            scores["ANNOUNCED_KEEP"] = sum(
                roster[d].get(i) != c
                for d, row in reference.items()
                if d in set(announced_days)
                for i, c in row.items()
            )
        # ADMIN_FAIR must use full history, not the local basic metrics view.
        scores["ADMIN_FAIR"] = score_support(full_ctx, full, profile=profile)[
            "ADMIN_FAIR"
        ]
        if "WEEKEND_FAIR" in names:
            from autoshift.metrics.weekend import weekend_score

            scores["WEEKEND_FAIR"] = weekend_score(full_ctx, full, scale)
        return {
            "scores": scores,
            "annual": annual,
            "monthly": monthly,
            "scale": scale,
            "policy": policy,
            "tasks": tasks,
        }

    def check(solver, roster):
        scores = evaluate(roster)["scores"]
        for n in names:
            value = expr[n] if isinstance(expr[n], int) else solver.Value(expr[n])
            if value != scores[n]:
                raise ValueError(f"8.5 independent parity {n}: {value} != {scores[n]}")

    return dict(
        expressions=expr,
        names=names,
        scales=scales,
        evaluate=evaluate,
        check=check,
        scale=scale,
        spec=spec,
        profile=profile,
    )
