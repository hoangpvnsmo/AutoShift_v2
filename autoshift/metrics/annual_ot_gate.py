"""Annual OT relief eligibility, distinct from earning and monthly availability.

A frozen, OT-neutral staffing baseline determines entitlement. Do not cap use
by the surplus of the already-reduced schedule (that charges the relief twice).
No next-year settlement and no automatic publication or approved leave.
"""

from fractions import Fraction
from autoshift.metrics.credit import WORK
from autoshift.metrics.balance_work import SHIFT_MINUTES
from autoshift.rules.definitions import SHIFTS


def annual_comparison(basic, ot, standard):
    if any(type(v) is not int or v < 0 for v in (basic, ot, standard)):
        raise ValueError("Annual comparison requires nonnegative integer minutes")
    return dict(
        basic_minutes=basic,
        ot_minutes=ot,
        total_minutes=basic + ot,
        standard_minutes=standard,
        difference_minutes=basic + ot - standard,
        eligible_relief_minutes=max(0, basic + ot - standard),
    )


def annual_rows(ctx, schedule, tasks, ids):
    result = {}
    for i in ids:
        active = [d for d in ctx.days if ctx.staff[d].get(i, {}).get("role") in WORK]
        months = sorted({d[:7] for d in active})
        for m in months:
            all_days = [d for d in ctx.days if d[:7] == m]
            if any(d not in active for d in all_days):
                raise ValueError(
                    "Annual OT gate requires full active months; explicit quota policy required"
                )
        standard = 480 * sum(ctx.standard_work[m][i] for m in months)
        basic = 480 * sum(
            schedule[d][i] in WORK[ctx.staff[d][i]["role"]] for d in active
        )
        ot = sum(
            SHIFT_MINUTES.get(schedule[d][i], 0) + tasks[d].get(i, 0)
            for d in active
            if ctx.staff[d][i]["role"] == "SHIFT"
        )
        result[i] = {**annual_comparison(basic, ot, standard), "active_months": months}
    return result


def admin_count(ctx, schedule, cut):
    return sum(
        c in SHIFTS and ctx.staff[d][i]["role"] == "ADMIN"
        for d in ctx.days
        if d >= cut and d not in ctx.holidays
        for i, c in schedule[d].items()
    )


def make_gate(ctx, baseline, cut, tasks, ids):
    rows = annual_rows(ctx, baseline, tasks, ids)
    return {
        "policy": "ANNUAL_SURPLUS_BEFORE_OT_RELIEF",
        "people": rows,
        "baseline_admin": admin_count(ctx, baseline, cut),
        "additional_admin_limit": sum(
            r["eligible_relief_minutes"] for r in rows.values()
        )
        // 480,
        "settlement": "next-year carry/deficit settlement deferred to year-end review",
    }


def audit_gate(ctx, schedule, cut, tasks, gate, use):
    rows = annual_rows(ctx, schedule, tasks, gate["people"])
    admin = admin_count(ctx, schedule, cut)
    if admin > gate["baseline_admin"] + gate["additional_admin_limit"]:
        raise ValueError(
            "Annual OT gate: additional ADMIN exceeds annual surplus budget"
        )
    out = {}
    for i, base in gate["people"].items():
        used = sum(v.get(i, 0) for v in use.values())
        released = max(0, base["basic_minutes"] - rows[i]["basic_minutes"])
        if used > base["eligible_relief_minutes"]:
            raise ValueError(
                f"Annual OT gate: planned use exceeds annual surplus for ID {i}"
            )
        if used > released:
            raise ValueError(
                f"Annual OT gate: planning credit without released basic work for ID {i}"
            )
        floor = min(base["total_minutes"], base["standard_minutes"])
        if (admin > gate["baseline_admin"] or used) and rows[i][
            "total_minutes"
        ] < floor:
            raise ValueError(
                f"Annual OT gate: OT relief reduced ID {i} below protected annual work"
            )
        out[i] = {
            **rows[i],
            "baseline_basic_minutes": base["basic_minutes"],
            "baseline_ot_minutes": base["ot_minutes"],
            "baseline_total_minutes": base["total_minutes"],
            "eligible_relief_minutes": base["eligible_relief_minutes"],
            "released_basic_minutes": released,
            "allocated_minutes": used,
            "deferred_minutes": max(0, base["eligible_relief_minutes"] - used),
            "eligibility": (
                "ABOVE_STANDARD"
                if base["eligible_relief_minutes"]
                else "NO_ANNUAL_SURPLUS"
            ),
        }
    return {
        "people": out,
        "baseline_admin": gate["baseline_admin"],
        "final_admin": admin,
        "status": "PASS",
        "settlement": gate["settlement"],
    }


def task_minutes(ctx, extra_past_hours, cut):
    values = {d: {} for d in ctx.days}
    for e in ctx.overtime_entries:
        if e.get("status", "CONFIRMED") != "CONFIRMED":
            continue
        d, i, v = e["day"], e["employee_id"], e["minutes"]
        if type(v) is not int or v < 0:
            raise ValueError("Invalid OT entry")
        if ctx.staff.get(d, {}).get(i, {}).get("role") == "SHIFT":
            values[d][i] = values[d].get(i, 0) + v
    # Explicit demo additions only; place at last eligible historical day.
    for i, h in (extra_past_hours or {}).items():
        v = Fraction(str(h)) * 60
        ds = [
            d
            for d in ctx.days
            if d < cut and ctx.staff[d].get(i, {}).get("role") == "SHIFT"
        ]
        if not ds or v < 0 or v.denominator != 1:
            raise ValueError(
                "Extra past OT requires eligible history and whole minutes"
            )
        d = ds[-1]
        values[d][i] = values[d].get(i, 0) + int(v)
    return values
