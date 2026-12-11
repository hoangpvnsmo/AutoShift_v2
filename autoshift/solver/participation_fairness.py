"""Exact CP projections for shared cumulative and monthly participation fairness.

Each monthly statistic is a sum of the daily assignment variables. There are
no independent monthly quotas and no frozen quotas derived from an incumbent.
Historical corrections alone are constants, computed before this compilation.
"""

from autoshift.rules.definitions import SHIFTS, can_work_shift
from autoshift.metrics.credit import WORK
from autoshift.metrics.balance_work import SHIFT_MINUTES
from autoshift.metrics.participation import coefficients
from .monthly_fairness import monthly_band_expressions, mix_expression


def compile_fairness(
    model,
    x,
    ctx,
    new,
    reference,
    cut,
    tasks,
    rows,
    scale,
    band,
    spec,
    policy,
    *,
    include_mix=False,
):
    def cell(d, i, c):
        return x.get((d, i, c), 0) if d >= cut else int(reference[d].get(i) == c)

    bound = 10**13

    def absvar(value, name):
        v = model.NewIntVar(0, bound, name)
        model.AddAbsEquality(v, value)
        return v

    expr = {}
    work_parts = []
    night_parts = []
    mix_parts = []
    bands = []
    # Shared daily totals keep participation targets sparse. Expanding the
    # entire pool inside every employee's annual equation creates dense rows.
    day_units = {}
    day_counts = {}
    for d in ctx.days:
        pool = [j for j, v in new.staff[d].items() if v["role"] == "SHIFT"]
        if not pool:
            continue
        for j in pool:
            day_units[d, j] = (
                480 * sum(cell(d, j, c) for c in WORK["SHIFT"])
                + sum(SHIFT_MINUTES[c] * cell(d, j, c) for c in SHIFTS)
                + tasks[d].get(j, 0)
            )
        total = sum(day_units[d, j] for j in pool)
        if d >= cut:
            v = model.NewIntVar(
                0,
                525 * len(pool) + sum(tasks[d].get(j, 0) for j in pool),
                f"pool_minutes_{d}",
            )
            model.Add(v == total)
            total = v
        day_units[d, None] = total
        for c in SHIFTS:
            count = sum(cell(d, j, c) for j in pool)
            if d >= cut:
                v = model.NewIntVar(0, len(pool), f"pool_count_{d}_{c}")
                model.Add(v == count)
                count = v
            day_counts[d, c] = count
    for i, entries in rows.items():
        own = target = n = nt = morn = aftr = mt = at = 0
        for d, pool in entries:
            own += scale * day_units[d, i]
            target += coefficients(new, d, pool, scale).get(i, 0) * day_units[d, None]
            for c in SHIFTS:
                eligible = [j for j in pool if can_work_shift(new.staff[d][j], c)]
                share = (
                    coefficients(new, d, pool, scale, c).get(i, 0) * day_counts[d, c]
                    if i in eligible
                    else 0
                )
                if c == "1":
                    n += scale * cell(d, i, c)
                    nt += share
                elif c == "2":
                    morn += cell(d, i, c)
                    mt += share
                else:
                    aftr += cell(d, i, c)
                    at += share
        w = absvar(own - target, f"work_delta_{i}")
        work_parts.append(w)
        b = model.NewIntVar(0, bound, f"work_band_{i}")
        model.AddMaxEquality(b, [0, w - int(band * scale)])
        bands.append(b)
        night_parts.append(absvar(n - nt, f"night_delta_{i}"))
        annual_mix = (
            mix_expression(
                model,
                morn,
                aftr,
                mt,
                at,
                length=len(entries),
                people_count=len(new.employees),
                scale=scale,
                label=f"year_{i}",
            )
            if include_mix
            else 0
        )
        mix_parts.append(annual_mix)
    expr.update(
        WORK_YEAR_ERROR=sum(work_parts),
        WORK_YEAR=sum(bands),
        NIGHT_YEAR_ERROR=sum(night_parts),
        MIX_YEAR=sum(mix_parts),
    )
    year_night = []
    for index, value in enumerate(night_parts):
        v = model.NewIntVar(0, bound, f"year_night_band_{index}")
        model.AddMaxEquality(v, [0, value - int(policy.year_night_band * scale)])
        year_night.append(v)
    expr["NIGHT_YEAR"] = sum(year_night)
    violations = []
    work_month = []
    night_month = []
    night_fine = []
    mix_fine = []
    for month, people in spec["groups"].items():
        for i, entries in people.items():
            own = target = n = nt = morning = afternoon = mt = at = 0
            label = f"{month}_{i}"
            for d, pool in entries:
                own += scale * day_units[d, i]
                target += (
                    coefficients(new, d, pool, scale).get(i, 0) * day_units[d, None]
                )
                for c in SHIFTS:
                    eligible = [j for j in pool if can_work_shift(new.staff[d][j], c)]
                    share = (
                        coefficients(new, d, pool, scale, c).get(i, 0)
                        * day_counts[d, c]
                        if i in eligible
                        else 0
                    )
                    if c == "1":
                        n += scale * cell(d, i, c)
                        nt += share
                    elif c == "2":
                        morning += cell(d, i, c)
                        mt += share
                    else:
                        afternoon += cell(d, i, c)
                        at += share
            correction = spec["corrections"][month][i]
            parts, night_error, mix_error = monthly_band_expressions(
                model,
                own - target - correction["work"],
                n - nt - correction["night"],
                morning,
                afternoon,
                mt,
                at,
                length=len(entries),
                people_count=len(new.employees),
                scale=scale,
                policy=policy,
                label=label,
                include_mix=include_mix,
            )
            work_month.append(parts[0])
            night_month.append(parts[1])
            night_fine.append(night_error)
            mix_fine.append(mix_error)
            violations.extend(parts)
    peak = model.NewIntVar(0, bound, "month_peak")
    model.AddMaxEquality(peak, [0, *violations])
    expr.update(
        WORK_MONTH=sum(work_month),
        NIGHT_MONTH=sum(night_month),
        MONTH_BAND_PEAK=peak,
        MONTH_BAND_TOTAL=sum(violations),
        NIGHT_MONTH_ERROR=sum(night_fine),
        MIX_MONTH=sum(mix_fine),
    )
    if not include_mix:
        for n in ("MIX_YEAR", "MIX_MONTH", "MONTH_BAND_PEAK", "MONTH_BAND_TOTAL"):
            expr.pop(n, None)
    return expr
