"""Independent ADMIN fairness metrics shared by ANNUAL and YEAR BALANCE.

Capacity means eligible employee-days, NOT a promise of hard-rule feasibility.
Pairing/continuity/rest remain the responsibility of Solver and Validator.
No OT accounting and no database mutations in this module.
"""

from autoshift.rules.definitions import SHIFTS, can_assign_shift


def support_profile(ctx, locked=None, *, eligible_from=None):
    locked = locked or {}
    periods = {"YEAR": list(ctx.days)}
    periods.update({m: [d for d in ctx.days if d[:7] == m] for m in ctx.months})
    out = {}
    for period, days in periods.items():
        rows = {}
        for d in days:
            if d in ctx.holidays:
                continue
            for i, p in ctx.staff[d].items():
                if p["role"] != "ADMIN":
                    continue
                fixed = locked.get((d, i))
                codes = [
                    c
                    for c in SHIFTS
                    if can_assign_shift(p, c, d, ctx.months[d[:7]]["rules"])
                    and (fixed is None or fixed == c)
                ]
                r = rows.setdefault(i, {"capacity": 0, "night_capacity": 0})
                r["capacity"] += bool(codes)
                r["night_capacity"] += "1" in codes
        if period == "YEAR" and eligible_from is not None:
            for i, row in rows.items():
                remaining = [
                    d
                    for d in ctx.days
                    if d >= eligible_from
                    and d not in ctx.holidays
                    and ctx.staff[d].get(i, {}).get("role") == "ADMIN"
                ]
                if not any(
                    can_assign_shift(ctx.staff[d][i], c, d, ctx.months[d[:7]]["rules"])
                    and (locked.get((d, i)) in (None, c))
                    for d in remaining
                    for c in SHIFTS
                ):
                    row["capacity"] = 0
                if not any(
                    can_assign_shift(
                        ctx.staff[d][i], "1", d, ctx.months[d[:7]]["rules"]
                    )
                    and locked.get((d, i)) in (None, "1")
                    for d in remaining
                ):
                    row["night_capacity"] = 0
        out[period] = rows
    return out


def weighted_deviation(rows, count_key, capacity_key):
    eligible = {i: r for i, r in rows.items() if r[capacity_key] > 0}
    capacity = sum(r[capacity_key] for r in eligible.values())
    total = sum(r[count_key] for r in eligible.values())
    return sum(
        abs(capacity * r[count_key] - r[capacity_key] * total)
        for r in eligible.values()
    )


def score_support(ctx, schedule, *, profile=None, locked=None):
    profile = profile or support_profile(ctx, locked)
    rows = {}
    for period, people in profile.items():
        days = (
            ctx.days if period == "YEAR" else [d for d in ctx.days if d[:7] == period]
        )
        rows[period] = {}
        for i, capacity in people.items():
            counts = {
                c: sum(
                    schedule[d].get(i) == c
                    and ctx.staff[d].get(i, {}).get("role") == "ADMIN"
                    for d in days
                    if d not in ctx.holidays
                )
                for c in SHIFTS
            }
            rows[period][i] = {
                **capacity,
                "support": sum(counts.values()),
                "night": counts["1"],
                "morning": counts["2"],
                "afternoon": counts["3"],
            }
    normalized = 0
    components = {}
    for period, people in rows.items():
        capacity = sum(v["capacity"] for v in people.values() if v["capacity"] > 0)
        if capacity:
            raw = weighted_deviation(people, "support", "capacity")
            components[period] = (1000 * raw + capacity - 1) // capacity
            normalized += components[period]
    return {
        "ADMIN_FAIR": normalized,
        "normalized_components": components,
        "ADMIN_YEAR_NORMALIZED": components.get("YEAR", 0),
        "ADMIN_MONTH_NORMALIZED": sum(v for k, v in components.items() if k != "YEAR"),
        "ADMIN_YEAR_ERROR": weighted_deviation(rows["YEAR"], "support", "capacity"),
        "ADMIN_MONTH_ERROR": sum(
            weighted_deviation(v, "support", "capacity")
            for k, v in rows.items()
            if k != "YEAR"
        ),
        "ADMIN_NIGHT_ERROR": weighted_deviation(
            rows["YEAR"], "night", "night_capacity"
        ),
        "periods": rows,
    }
