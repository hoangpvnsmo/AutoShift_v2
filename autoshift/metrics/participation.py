"""Common participation targets for YEAR BALANCE and REPLAN.

Q = basic minutes + earned shift OT + confirmed external OT, once only.
Daily entitlement follows effective SHIFT membership and personal month quota.
Fixed OFF/BKD/CT/DT affect placement, not entitlement. Count shares also respect
shift permissions. Quantization, if needed, conserves every daily pool total.
"""

from fractions import Fraction
from math import lcm
from functools import lru_cache
from datetime import date
from autoshift.rules.definitions import SHIFTS, can_work_shift
from .credit import WORK
from .balance_work import SHIFT_MINUTES
from .monthly_fairness import ceil_fraction


def weights(ctx, day, pool, code=None):
    eligible = [
        i for i in pool if code is None or can_work_shift(ctx.staff[day][i], code)
    ]
    raw = {
        i: Fraction(ctx.standard_work[day[:7]][i] if code is None else 1)
        for i in eligible
    }
    if any(v < 0 for v in raw.values()):
        raise ValueError("Negative personal quota in participation target")
    total = sum(raw.values())
    if not total:
        return {i: Fraction(1, len(eligible)) for i in eligible} if eligible else {}
    return {i: v / total for i, v in raw.items()}


def share_scale(ctx):
    exact = 1
    for day in ctx.days:
        pool = [i for i, p in ctx.staff[day].items() if p["role"] == "SHIFT"]
        for code in (None, *SHIFTS):
            for value in weights(ctx, day, pool, code).values():
                exact = lcm(exact, value.denominator)
                if exact > 100000:
                    return 10000
    return exact


def coefficients(ctx, day, pool, scale, code=None):
    raw = tuple(
        (i, ctx.standard_work[day[:7]][i] if code is None else 1)
        for i in pool
        if code is None or can_work_shift(ctx.staff[day][i], code)
    )
    rotation = date.fromisoformat(day).toordinal() % len(raw) if raw else 0
    return _coefficients(raw, scale, rotation)


@lru_cache(maxsize=8192)
def _coefficients(raw, scale, rotation):
    # Cached by immutable input values, so edited contexts cannot leave stale targets.
    total = sum(v for _, v in raw)
    if not raw:
        return {}
    if total == 0:
        raw = tuple((i, 1) for i, _ in raw)
        total = len(raw)
    scaled = {i: Fraction(v * scale, total) for i, v in raw}
    result = {i: value.numerator // value.denominator for i, value in scaled.items()}
    remainder = scale - sum(result.values())
    ids = sorted(result)
    rank = {i: (n - rotation) % len(ids) for n, i in enumerate(ids)}
    order = sorted(ids, key=lambda i: (-(scaled[i] - result[i]), rank[i]))
    for i in order[:remainder]:
        result[i] += 1
    assert sum(result.values()) == scale
    return result


def fair_rows(ctx, reference, cut, tasks):
    ids = sorted(
        {
            i
            for d in ctx.days
            if d >= cut
            for i, p in ctx.staff[d].items()
            if p["role"] == "SHIFT"
        }
    )
    rows = {i: [] for i in ids}
    for day in ctx.days:
        pool = [i for i, p in ctx.staff[day].items() if p["role"] == "SHIFT"]
        for i in pool:
            quota = ctx.standard_work.get(day[:7], {}).get(i)
            if type(quota) is not int or quota < 0:
                raise ValueError(
                    f"{day[:7]}/{i}: explicit nonnegative SHIFT quota required"
                )
            if i in rows:
                rows[i].append((day, pool))
    return ids, rows, share_scale(ctx)


def person_observations(ctx, schedule, tasks, i, entries, scale=None):
    scale = share_scale(ctx) if scale is None else scale
    actual = target = Fraction(0)
    counts = dict.fromkeys(SHIFTS, 0)
    shares = dict.fromkeys(SHIFTS, Fraction(0))
    for day, pool in entries:

        def units(j):
            code = schedule[day].get(j)
            return (
                480 * (code in WORK["SHIFT"])
                + SHIFT_MINUTES.get(code, 0)
                + tasks[day].get(j, 0)
            )

        actual += units(i)
        target += Fraction(coefficients(ctx, day, pool, scale).get(i, 0), scale) * sum(
            units(j) for j in pool
        )
        for code in SHIFTS:
            counts[code] += schedule[day].get(i) == code
            shares[code] += Fraction(
                coefficients(ctx, day, pool, scale, code).get(i, 0), scale
            ) * sum(schedule[day].get(j) == code for j in pool)
    return actual, target, counts, shares


def annual_scores(ctx, schedule, tasks, rows, scale, band=0):
    work, night, mix, duty, mix_state = {}, {}, {}, {}, {}
    for i, entries in rows.items():
        actual, target, counts, shares = person_observations(
            ctx, schedule, tasks, i, entries, scale
        )
        work[i] = int((actual - target) * scale)
        night[i] = int((counts["1"] - shares["1"]) * scale)
        denominator = shares["2"] + shares["3"]
        error = (
            abs(shares["3"] * counts["2"] - shares["2"] * counts["3"]) / denominator
            if denominator
            else Fraction(0)
        )
        mix[i] = ceil_fraction(error * scale)
        mix_state[i] = [
            counts["2"],
            counts["3"],
            int(shares["2"] * scale),
            int(shares["3"] * scale),
        ]
        duty[i] = dict(
            participating_shift_days=len(entries),
            actual_minutes=float(actual),
            target_minutes=float(target),
        )
    scores = {
        "WORK_YEAR_ERROR": sum(abs(v) for v in work.values()),
        "WORK_YEAR": sum(max(0, abs(v) - int(band * scale)) for v in work.values()),
        "NIGHT_YEAR_ERROR": sum(abs(v) for v in night.values()),
        "MIX_YEAR": sum(mix.values()),
    }
    return dict(
        scores=scores,
        duty=duty,
        mix_state=mix_state,
        work_deviation_scaled=work,
        night_deviation_scaled=night,
        mix_deviation_scaled=mix,
        work_deviation_minutes={i: float(Fraction(v, scale)) for i, v in work.items()},
        night_deviation={i: float(Fraction(v, scale)) for i, v in night.items()},
    )
