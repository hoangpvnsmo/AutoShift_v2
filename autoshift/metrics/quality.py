"""Provisional quality definitions (rest/rotation/preference objectives), not hard rules.

REST_ISOLATED isolated OFF (minimize), REST_WEEKEND full Saturday+Sunday OFF (maximize).
ROTATION rolling 7-day single-shift windows with >=3 shifts (minimize), only when
at least two shift permissions exist on every worked day in the window.
Missing required boundary cells are counted as unknown, never assumed OFF.
PREFERENCES weighted unmet PREFER / hit AVOID, WORK means basic work for daily role.
"""

from datetime import date, timedelta
from autoshift.rules.definitions import CODES, SHIFTS, can_work_shift
from .credit import WORK


def offset(d, n):
    return (date.fromisoformat(d) + timedelta(days=n)).isoformat()


def quality(ctx, schedule):
    rows = {**ctx.boundary, **schedule}
    staff = {**ctx.boundary_staff, **ctx.staff}

    def cell(d, i):
        if d not in schedule and ctx.boundary_sources.get(d) in (None, "MISSING"):
            return None, None
        p = staff.get(d, {}).get(i)
        if not p or p["role"] == "INACTIVE":
            return None, None
        c = rows.get(d, {}).get(i)
        return (c, p) if isinstance(c, str) and c in CODES else (None, p)

    result = {
        m: {
            "REST_ISOLATED": 0,
            "REST_WEEKEND": 0,
            "ROTATION": 0,
            "PREFERENCES": 0,
            "unknown_isolated_rest": 0,
            "unknown_weekend_rest": 0,
            "unknown_rotation": 0,
            "people": {},
        }
        for m in ctx.months
    }
    for d in ctx.days:
        r = result[d[:7]]
        for i, c in schedule[d].items():
            p = ctx.staff[d][i]
            if p["role"] != "SHIFT":
                continue
            per = r["people"].setdefault(
                i, {k: 0 for k in ("REST_ISOLATED", "REST_WEEKEND", "ROTATION")}
            )
            if c == "OFF":
                adjacent = [cell(offset(d, x), i) for x in (-1, 1)]
                if all(
                    q and q["role"] == "SHIFT" and a is not None for a, q in adjacent
                ):
                    if all(a != "OFF" for a, q in adjacent):
                        r["REST_ISOLATED"] += 1
                        per["REST_ISOLATED"] += 1
                else:
                    r["unknown_isolated_rest"] += 1
                if date.fromisoformat(d).weekday() == 5:
                    a, q = cell(offset(d, 1), i)
                    if not q or q["role"] != "SHIFT" or a is None:
                        r["unknown_weekend_rest"] += 1
                    elif a == "OFF":
                        r["REST_WEEKEND"] += 1
                        per["REST_WEEKEND"] += 1
            if c in SHIFTS:
                window = [cell(offset(d, x), i) for x in range(-6, 1)]
                if any(a is None or not q or q["role"] != "SHIFT" for a, q in window):
                    r["unknown_rotation"] += 1
                else:
                    shifts = [(a, q) for a, q in window if a in SHIFTS]
                    if (
                        len(shifts) >= 3
                        and len({a for a, q in shifts}) == 1
                        and all(
                            sum(can_work_shift(q, s) for s in SHIFTS) >= 2
                            for a, q in shifts
                        )
                    ):
                        r["ROTATION"] += 1
                        per["ROTATION"] += 1
    for req in ctx.requests:
        if req["kind"] not in ("PREFER", "AVOID") or req["status"] not in (
            "APPROVED",
            "APPLIED",
        ):
            continue
        d, i = req["day"], req["employee_id"]
        c, p = cell(d, i)
        if c is None:
            raise ValueError(f"Soft request {req['id']} has no active roster cell.")
        hit = c in WORK[p["role"]] if req["code"] == "WORK" else c == req["code"]
        if (req["kind"] == "PREFER" and not hit) or (req["kind"] == "AVOID" and hit):
            result[d[:7]]["PREFERENCES"] += req["weight"]
    return result
