"""Independent initial-ANNUAL targets. Never replace actual monthly quotas.

Relief is a planning estimate in basic workdays, not earned OT or approved
leave. CT/DT count toward the target; ADMIN quotas are never reduced.
"""

from .credit import WORK, complete_month


def validate_targets(ctx, targets):
    if targets is None:
        raise ValueError("OT_PLAN_EXCESS requires explicit planning targets")
    if set(targets) != set(ctx.months):
        raise ValueError("Planning target months must match the solving scope")
    for month, people in targets.items():
        if not complete_month(ctx, month):
            raise ValueError("Planning targets require complete months")
        days = [d for d in ctx.days if d[:7] == month]
        for i, target in people.items():
            if type(i) is not int or any(
                ctx.staff[d].get(i, {}).get("role") != "SHIFT" for d in days
            ):
                raise ValueError(
                    f"{month}/{i}: planning relief requires a full SHIFT month"
                )
            quota = ctx.standard_work.get(month, {}).get(i)
            if (
                type(target) is not int
                or type(quota) is not int
                or not 0 <= target <= quota
            ):
                raise ValueError(f"{month}/{i}: invalid basic-work planning target")


def annual_targets(ctx, monthly_shift_relief=1):
    if type(monthly_shift_relief) is not int or monthly_shift_relief < 0:
        raise ValueError("monthly_shift_relief must be a nonnegative integer")
    targets = {}
    for month in ctx.months:
        days = [d for d in ctx.days if d[:7] == month]
        ids = {i for d in days for i, p in ctx.staff[d].items() if p["role"] == "SHIFT"}
        targets[month] = {
            i: max(0, ctx.standard_work[month][i] - monthly_shift_relief)
            for i in sorted(ids)
        }
    validate_targets(ctx, targets)
    return targets


def planning_excess(ctx, schedule, targets):
    validate_targets(ctx, targets)
    return sum(
        max(
            0,
            sum(schedule[d][i] in WORK["SHIFT"] for d in ctx.days if d[:7] == month)
            - target,
        )
        for month, people in targets.items()
        for i, target in people.items()
    )
