"""Compile shared ADMIN fairness metrics. Every objective is a minimization."""

from autoshift.rules.definitions import SHIFTS
from autoshift.metrics.admin_support import support_profile


def admin_expressions(model, x, ctx, *, history=None, full_ctx=None, profile=None):
    full_ctx = full_ctx or ctx
    profile = profile or support_profile(full_ctx)
    history = history or {}
    values = {}
    for period, people in profile.items():
        days = (
            full_ctx.days
            if period == "YEAR"
            else [d for d in full_ctx.days if d[:7] == period]
        )
        rows = {}
        for i, capacity in people.items():
            counts = {}
            for tag, codes in [("support", SHIFTS), ("night", ("1",))]:
                counts[tag] = sum(
                    x.get((d, i, c), 0)
                    for d in days
                    for c in codes
                    if d not in full_ctx.holidays
                    and d in ctx.staff
                    and ctx.staff[d].get(i, {}).get("role") == "ADMIN"
                )
                counts[tag] += sum(
                    history[d].get(i) in codes
                    for d in days
                    if d not in full_ctx.holidays
                    and d in history
                    and full_ctx.staff[d].get(i, {}).get("role") == "ADMIN"
                )
            rows[i] = {**capacity, **counts}
        values[period] = {}
        for tag, cap_key in [("support", "capacity"), ("night", "night_capacity")]:
            eligible = {i: r for i, r in rows.items() if r[cap_key] > 0}
            cap = sum(r[cap_key] for r in eligible.values())
            total = sum(r[tag] for r in eligible.values())
            terms = []
            for i, r in eligible.items():
                v = model.NewIntVar(
                    0,
                    2 * max(1, cap) * max(1, len(days)) * max(1, len(eligible)),
                    f"admin_{period}_{tag}_{i}",
                )
                model.AddAbsEquality(v, cap * r[tag] - r[cap_key] * total)
                terms.append(v)
            values[period][tag] = sum(terms)
    normalized = []
    for period, people in profile.items():
        capacity = sum(v["capacity"] for v in people.values() if v["capacity"] > 0)
        if capacity:
            raw = values[period]["support"]
            bound = (
                2 * max(1, capacity) * max(1, len(full_ctx.days)) * max(1, len(people))
            )
            term = model.NewIntVar(0, 1000 * bound, "admin_normalized_" + period)
            model.AddDivisionEquality(term, raw * 1000 + capacity - 1, capacity)
            normalized.append(term)
    return {
        "ADMIN_FAIR": sum(normalized),
        "ADMIN_YEAR_ERROR": values["YEAR"]["support"],
        "ADMIN_MONTH_ERROR": sum(
            v["support"] for k, v in values.items() if k != "YEAR"
        ),
        "ADMIN_NIGHT_ERROR": values["YEAR"]["night"],
    }


def density_expressions(model, x, reference, days, width=7):
    daily = {}
    squares = []
    for d in days:
        n = len(reference[d])
        v = model.NewIntVar(0, n, f"changed_count_{d}")
        model.Add(v == sum(1 - x.get((d, i, c), 0) for i, c in reference[d].items()))
        sq = model.NewIntVar(0, n * n, f"changed_square_{d}")
        model.AddMultiplicationEquality(sq, [v, v])
        daily[d] = v
        squares.append(sq)
    width = min(width, len(days))
    peak = model.NewIntVar(
        0, sum(len(reference[d]) for d in days), "changed_window_peak"
    )
    model.AddMaxEquality(
        peak,
        [
            sum(daily[d] for d in days[j : j + width])
            for j in range(len(days) - width + 1)
        ],
    )
    return {
        "EDIT_COUNT": sum(daily.values()),
        "EDIT_CLUSTER": peak,
        "EDIT_DAILY": sum(squares),
    }
