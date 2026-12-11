"""Read-only night audit, using the same daily participation shares as fairness."""

from fractions import Fraction
from .participation import coefficients


def night_summary(ctx, schedule, rows, scale, band):
    people = {}
    total_outside = 0
    for i, entries in rows.items():
        actual = target = 0
        monthly = {}
        for day, pool in entries:
            n = int(schedule[day].get(i) == "1")
            share = coefficients(ctx, day, pool, scale, "1").get(i, 0)
            share *= sum(schedule[day].get(j) == "1" for j in pool)
            actual += n
            target += share
            m = monthly.setdefault(day[:7], {"actual": 0, "target_scaled": 0})
            m["actual"] += n
            m["target_scaled"] += share
        deviation = actual * scale - target
        outside = max(0, abs(deviation) - int(band * scale))
        total_outside += outside
        people[i] = {
            "actual": actual,
            "target": float(Fraction(target, scale)),
            "deviation": float(Fraction(deviation, scale)),
            "outside": float(Fraction(outside, scale)),
            "months": {
                m: {
                    "actual": v["actual"],
                    "target": float(Fraction(v["target_scaled"], scale)),
                }
                for m, v in monthly.items()
            },
        }
    return {
        "band": float(band),
        "outside_scaled": total_outside,
        "scale": scale,
        "outside": float(Fraction(total_outside, scale)),
        "max_outside": max((p["outside"] for p in people.values()), default=0),
        "people": people,
    }
