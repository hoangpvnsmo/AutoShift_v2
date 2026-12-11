"""Equal effective participation in ordinary weekend duty, independent of holidays."""

from datetime import date
from .participation import _coefficients, share_scale
from autoshift.rules.definitions import can_work_shift, SHIFTS


def weekend_terms(ctx, scale):
    result = {}
    for d in ctx.days:
        if d in ctx.holidays or date.fromisoformat(d).weekday() < 5:
            continue
        pool = [
            i
            for i, p in ctx.staff[d].items()
            if p["role"] == "SHIFT" and any(can_work_shift(p, c) for c in SHIFTS)
        ]
        shares = _coefficients(
            tuple((i, 1) for i in pool),
            scale,
            date.fromisoformat(d).toordinal() % len(pool) if pool else 0,
        )
        for i in pool:
            result.setdefault(i, []).append((d, pool, shares[i]))
    return result


def weekend_score(ctx, schedule, scale=None):
    scale = share_scale(ctx) if scale is None else scale
    return sum(
        abs(
            sum(
                scale * (schedule[d].get(i) in SHIFTS)
                - a * sum(schedule[d].get(j) in SHIFTS for j in pool)
                for d, pool, a in entries
            )
        )
        for i, entries in weekend_terms(ctx, scale).items()
    )
