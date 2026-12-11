"""Small shared schedule helpers; no solver policy or legacy workflow."""

from datetime import date

SPECIAL = {"CT", "DT", "BKD"}


def ordinary(ctx, d, i):
    if ctx.staff[d][i]["role"] == "SHIFT":
        return "OFF"
    return (
        "T"
        if date.fromisoformat(d).weekday() < 5
        and (d not in ctx.holidays or ctx.months[d[:7]]["rules"]["admin_holiday_work"])
        else "OFF"
    )


def fixed_cells(ctx, reference):
    out = {
        (d, i): c for d, r in reference.items() for i, c in r.items() if c in SPECIAL
    }
    for r in ctx.requests:
        if r["kind"] in ("FIXED", "LOCK") and r["status"] in ("APPROVED", "APPLIED"):
            out[r["day"], r["employee_id"]] = r["code"]
    return out


def changes(ctx, before, after):
    months = {m: 0 for m in ctx.months}
    people = set()
    for d in ctx.days:
        for i, c in before[d].items():
            if after[d][i] != c:
                months[d[:7]] += 1
                people.add(i)
    return {
        "EDIT_COUNT": sum(months.values()),
        "affected_people": len(people),
        "monthly": months,
        "affected_ids": sorted(people),
    }
