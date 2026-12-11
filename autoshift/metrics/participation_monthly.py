"""Monthly participation targets and independent scoring for YEAR BALANCE and REPLAN.

Targets follow actual SHIFT resources, permissions and credited special duties.
Only continuing staff share historical corrections; a joiner starts with zero
history. Corrections sum to zero each month and are fixed before optimization.
All comparisons use integers/Fraction; floats are presentation only.
"""

from fractions import Fraction
from collections import defaultdict

from autoshift.rules.definitions import can_work_shift
from autoshift.metrics.credit import WORK
from .monthly_fairness import monthly_band_values


from .participation import person_observations


def balanced_round(values, scale):
    """Largest-remainder rounding: exact zero sum, error < one scale unit."""
    scaled = {i: v * scale for i, v in values.items()}
    result = {i: v.numerator // v.denominator for i, v in scaled.items()}
    remainder = -sum(result.values())
    order = sorted(values, key=lambda i: (-(scaled[i] - result[i]), i))
    for i in order[:remainder]:
        result[i] += 1
    assert sum(result.values()) == 0
    return result


def centered_corrections(values, limits):
    """Project onto sum=0 with bounds containing zero; no impossible catch-up."""
    result = {i: max(limits[i][0], min(limits[i][1], v)) for i, v in values.items()}
    for _ in range(len(values) + 1):
        total = sum(result.values(), Fraction(0))
        if not total:
            return result
        free = (
            [i for i in result if result[i] > limits[i][0]]
            if total > 0
            else [i for i in result if result[i] < limits[i][1]]
        )
        if not free:
            raise ValueError("Historical correction projection failed")
        step = total / len(free)
        for i in free:
            result[i] = max(limits[i][0], min(limits[i][1], result[i] - step))
    raise ValueError("Historical correction projection did not converge")


def monthly_spec(ctx, reference, baseline, cut, tasks, rows, scale):
    groups = defaultdict(dict)
    history = {}
    for i, entries in rows.items():
        past = [(d, p) for d, p in entries if d < cut]
        future = [(d, p) for d, p in entries if d >= cut]
        for d, pool in future:
            groups[d[:7]].setdefault(i, []).append((d, pool))
        a, t, n, nt = person_observations(ctx, reference, tasks, i, past, scale)
        history[i] = {
            "days": len(past),
            "future_days": len(future),
            "work": a - t,
            "night": n["1"] - nt["1"],
        }
    continuing = [i for i, h in history.items() if h["days"] and h["future_days"]]
    means = {
        k: (
            sum((history[i][k] for i in continuing), Fraction(0)) / len(continuing)
            if continuing
            else Fraction(0)
        )
        for k in ("work", "night")
    }
    corrections = {}
    for m, people in sorted(groups.items()):
        present = [i for i in continuing if i in people]
        corrections[m] = {i: {"work": 0, "night": 0} for i in people}
        for k in ("work", "night"):
            raw = {
                i: -(history[i][k] - means[k])
                * Fraction(len(people[i]), history[i]["future_days"])
                for i in present
            }
            limits = {}
            for i in present:
                _, t, _, nt = person_observations(
                    ctx, baseline, tasks, i, people[i], scale
                )
                base = t if k == "work" else nt["1"]
                capacity = (
                    sum(525 + tasks[d].get(i, 0) for d, _ in people[i])
                    if k == "work"
                    else sum(can_work_shift(ctx.staff[d][i], "1") for d, _ in people[i])
                )
                limits[i] = (-max(0, base), max(0, capacity - base))
            exact = centered_corrections(raw, limits) if raw else {}
            rounded = balanced_round(exact, scale)
            for i, value in rounded.items():
                corrections[m][i][k] = value
    return {"groups": dict(groups), "corrections": corrections, "history": history}


def monthly_scores(ctx, schedule, tasks, spec, scale, policy, annual_nights):
    rows = []
    outside = []
    night_fine = mix_fine = 0
    work_month = night_month = 0
    for m, people in sorted(spec["groups"].items()):
        for i, entries in sorted(people.items()):
            actual, target, counts, shares = person_observations(
                ctx, schedule, tasks, i, entries, scale
            )
            correction = spec["corrections"][m][i]
            target += Fraction(correction["work"], scale)
            night_target = shares["1"] + Fraction(correction["night"], scale)
            wd = (actual - target) * scale
            nd = (counts["1"] - night_target) * scale
            violations, mix_error, md = monthly_band_values(
                wd,
                nd,
                counts["2"],
                counts["3"],
                shares["2"],
                shares["3"],
                scale,
                policy,
            )
            work_month += violations[0]
            night_month += violations[1]
            outside.extend(violations)
            night_fine += abs(int(nd))
            mix_fine += md
            rows.append(
                {
                    "month": m,
                    "employee_id": i,
                    "participating_days": len(entries),
                    "basic": sum(
                        schedule[d].get(i) in WORK["SHIFT"] for d, _ in entries
                    ),
                    "night": counts["1"],
                    "morning": counts["2"],
                    "afternoon": counts["3"],
                    "actual_q": float(actual / 480),
                    "target_q": float(target / 480),
                    "work_deviation_q": float((actual - target) / 480),
                    "night_target": float(night_target),
                    "night_deviation": float(counts["1"] - night_target),
                    "morning_target": float(shares["2"]),
                    "afternoon_target": float(shares["3"]),
                    "mix_error": float(mix_error),
                    "history_work_correction_q": correction["work"] / (480 * scale),
                    "history_night_correction": correction["night"] / scale,
                    "outside_scaled": violations,
                    "within_bands": not any(violations),
                }
            )
    scores = {
        "NIGHT_YEAR": sum(
            max(0, abs(v) - int(policy.year_night_band * scale))
            for v in annual_nights.values()
        ),
        "WORK_MONTH": work_month,
        "NIGHT_MONTH": night_month,
        "MONTH_BAND_PEAK": max(outside, default=0),
        "MONTH_BAND_TOTAL": sum(outside),
        "NIGHT_MONTH_ERROR": night_fine,
        "MIX_MONTH": mix_fine,
    }
    return {
        "scores": scores,
        "rows": rows,
        "worst": sorted(rows, key=lambda r: max(r["outside_scaled"]), reverse=True)[
            :10
        ],
        "history": {
            i: {
                "past_shift_days": h["days"],
                "past_work_deviation_q": float(h["work"] / 480),
                "past_night_deviation": float(h["night"]),
            }
            for i, h in spec["history"].items()
        },
    }
