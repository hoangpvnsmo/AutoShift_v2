"""Independent basic/optional scores; shared live fairness lives in participation."""

from .credit import monthly_credits, annual_credits
from .entitlement import freeze_resources, resource_counts
from .quality import quality


def calculate_metrics(
    ctx,
    schedule,
    *,
    resources=None,
    confirmed_mixed_quotas=(),
    day_weights=None,
    planning_targets=None,
):
    credits = monthly_credits(
        ctx, schedule, confirmed_mixed_quotas=confirmed_mixed_quotas
    )
    totals = annual_credits(credits)
    from .holiday import holiday_score
    from .admin_support import score_support
    from .planning import planning_excess

    optional = quality(ctx, schedule)
    result = {
        "credits": credits,
        "period_totals": totals,
        "O01_known": sum(p["known_excess_work"] for p in totals.values()),
        "O01": sum(p["excess_work"] for p in totals.values())
        if all(p["excess_complete"] for p in totals.values())
        else None,
        "ADMIN_USE": sum(
            c in ("1", "2", "3") and ctx.staff[d][i]["role"] == "ADMIN"
            for d, row in schedule.items()
            if d not in ctx.holidays
            for i, c in row.items()
        ),
        "ADMIN_FAIR": score_support(ctx, schedule)["ADMIN_FAIR"],
        **holiday_score(ctx, schedule),
        "quality": optional,
        "resource_mismatch_days": (
            [d for d, v in resource_counts(ctx, schedule).items() if v != resources[d]]
            if resources is not None
            else None
        ),
    }
    for n in ("REST_ISOLATED", "REST_WEEKEND", "ROTATION", "PREFERENCES"):
        result[n] = sum(v[n] for v in optional.values()) * (
            -1 if n == "REST_WEEKEND" else 1
        )
    if planning_targets is not None:
        result["OT_PLAN_EXCESS"] = planning_excess(ctx, schedule, planning_targets)
    return result


__all__ = ["calculate_metrics", "freeze_resources", "resource_counts"]
