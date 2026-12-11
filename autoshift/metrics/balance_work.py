"""OT units and effective-participation YEAR BALANCE input preparation."""

from .credit import monthly_credits

MINUTES = 480
SHIFT_MINUTES = {"1": 45, "2": 30, "3": 30}


def prepare_balance(ctx, roster, start_month):
    if type(start_month) is not int or not 2 <= start_month <= 12:
        raise ValueError(
            "start_month must be 2..12; both history and future are required"
        )
    cut = f"{ctx.start[:4]}-{start_month:02d}"
    past = [m for m in sorted(ctx.months) if m < cut]
    future = [m for m in sorted(ctx.months) if m >= cut]
    if not past or not future:
        raise ValueError("Both history and future months are required")
    ids = sorted(
        {
            i
            for d in ctx.days
            if d[:7] in future
            for i, p in ctx.staff[d].items()
            if p["role"] == "SHIFT"
        }
    )
    if not ids:
        raise ValueError("No SHIFT employees")
    credits = monthly_credits(ctx, roster)
    active_months, shift_months, standard = {}, {}, {}
    for i in ids:
        active_months[i] = [m for m in sorted(ctx.months) if i in credits[m]]
        shift_months[i] = []
        for m in active_months[i]:
            row = credits[m][i]
            if row["excess_work"] is None or len(row["by_role"]) != 1:
                raise ValueError(
                    f"{m}/{i}: YEAR BALANCE requires full active months, a stable role within each month and an explicit quota"
                )
            quota = ctx.standard_work[m][i]
            if type(quota) is not int or quota < 0:
                raise ValueError(
                    f"{m}/{i}: explicit nonnegative monthly quota required"
                )
            if "SHIFT" in row["by_role"]:
                shift_months[i].append(m)
        standard[i] = sum(ctx.standard_work[m][i] for m in active_months[i])
    shift_ot = {
        i: sum(
            SHIFT_MINUTES.get(roster[d].get(i), 0)
            for d in ctx.days
            if d[:7] < cut and ctx.staff[d].get(i, {}).get("role") == "SHIFT"
        )
        for i in ids
    }
    task_ot = dict.fromkeys(ids, 0)
    for row in ctx.overtime_entries:
        i = row["employee_id"]
        v = row["minutes"]
        if (
            i in task_ot
            and row["day"][:7] < cut
            and ctx.staff.get(row["day"], {}).get(i, {}).get("role") == "SHIFT"
            and row.get("status", "CONFIRMED") == "CONFIRMED"
        ):
            if type(v) is not int or v < 0:
                raise ValueError("Invalid confirmed external OT")
            task_ot[i] += v
    return dict(
        ids=ids,
        past=past,
        future=future,
        shift_ot=shift_ot,
        task_ot=task_ot,
        total={i: shift_ot[i] + task_ot[i] for i in ids},
        past_work={
            i: sum(credits[m].get(i, {}).get("basic_work", 0) for m in past)
            for i in ids
        },
        active_months=active_months,
        shift_months=shift_months,
        standard=standard,
    )
