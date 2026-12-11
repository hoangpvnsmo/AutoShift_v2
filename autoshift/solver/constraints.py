"""Compile the Step 04 rule set into CP-SAT constraints.

Exact staffing = explicit exact_staff or min_staff (Step 06 policy).
Only explicit FIXED/LOCK/locked cells may create CT/DT/BKD. ADMIN's
ordinary day is T on weekdays (except holidays by policy), OFF otherwise.
The independent Validator remains the final acceptance gate.
"""

from datetime import date
from .inputs import prepare
from autoshift.rules.definitions import SHIFTS, can_assign_shift, shift_interval
from autoshift.rules.validator import _offset
from autoshift.rules.admin_policy import admin_months, ADMIN_WORK, strict_admin


def build_model(ctx, locked_cells=None, require_future=False, *, minimum_as_exact=True):
    from ortools.sat.python import cp_model

    p = prepare(ctx, locked_cells, require_future)
    model = cp_model.CpModel()
    x = {}
    scope = set(ctx.days)
    for d in ctx.days:
        rules = p["rules"][d[:7]]
        for i, person in p["people"][d].items():
            fixed = p["fixed"].get((d, i))
            allowed = ["OFF"] + [
                s for s in SHIFTS if can_assign_shift(person, s, d, rules)
            ]
            if person["role"] == "ADMIN":
                ordinary = (
                    "T"
                    if date.fromisoformat(d).weekday() < 5
                    and (d not in ctx.holidays or rules["admin_holiday_work"])
                    else "OFF"
                )
                allowed = ([ordinary, "OFF"] if strict_admin(rules) else [ordinary]) + [
                    s for s in SHIFTS if can_assign_shift(person, s, d, rules)
                ]
                if (
                    fixed == "OFF"
                    or fixed == "T"
                    and (d not in ctx.holidays or rules["admin_holiday_work"])
                ):
                    allowed.append(fixed)
            if fixed in ("CT", "DT", "BKD"):
                allowed.append(fixed)
            allowed = sorted(set(allowed))
            if fixed is not None and fixed not in allowed:
                model.AddBoolOr([])
            for c in allowed:
                x[d, i, c] = model.NewBoolVar(f"x_{d}_{i}_{c}")
            model.Add(sum(x[d, i, c] for c in allowed) == 1)
            if fixed in allowed:
                model.Add(x[d, i, fixed] == 1)
    # Basic work only: T and credited duties count once; OT is not basic work.
    for month, i, days, quota in admin_months(ctx):
        model.Add(sum(x.get((d, i, c), 0) for d in days for c in ADMIN_WORK) == quota)

    def v(d, i, c):
        if d in scope:
            return x.get((d, i, c), 0)
        return int(ctx.boundary.get(d, {}).get(i) == c) if d in p["boundary"] else 0

    def worked(d, i):
        return sum(v(d, i, c) for c in SHIFTS)

    def forbid(a, b):
        model.Add(a + b <= 1)

    for d in ctx.days:
        for s in SHIFTS:
            demand = ctx.demands[d][int(s)]
            target = (
                demand["exact_staff"]
                if demand["exact_staff"] is not None
                else demand["min_staff"]
            )
            staffing = sum(v(d, i, s) for i in p["people"][d])
            if demand["exact_staff"] is not None or minimum_as_exact:
                model.Add(staffing == target)
            else:
                model.Add(staffing >= target)
            model.Add(
                sum(v(d, i, s) for i, q in p["people"][d].items() if q["leader"])
                >= demand["min_leaders"]
            )
    # R2: conjunction of current shift and previous-day work.
    for d in p["end_days"]:
        prev = _offset(d, -1)
        if d not in scope and prev not in scope:
            continue
        for s in SHIFTS:
            if d not in scope and s not in ctx.boundary[d].values():
                continue
            links = []
            for i in p["people"][d]:
                z = model.NewBoolVar(f"link_{d}_{i}_{s}")
                a, b = v(d, i, s), worked(prev, i)
                model.Add(z <= a)
                model.Add(z <= b)
                model.Add(z >= a + b - 1)
                links.append(z)
            model.Add(sum(links) >= 1)
    for d in p["end_days"]:
        rules = p["rules"][d[:7]]
        for key, codes in [
            ("max_consecutive_nights", ("1",)),
            ("max_consecutive_shift_days", SHIFTS),
        ]:
            cap = rules[key]
            window = [_offset(d, -k) for k in range(cap, -1, -1)]
            if not scope.intersection(window) or not all(
                w in p["people"] for w in window
            ):
                continue
            for i in p["people"][d]:
                model.Add(sum(v(w, i, c) for w in window for c in codes) <= cap)
        prev = _offset(d, -1)
        if prev in p["people"] and (d in scope or prev in scope):
            forbidden = {
                (str(a), str(b)) for a, b in rules["forbidden_transitions"]
            } | {("3", "1")}
            for i in p["people"][d]:
                for a, b in forbidden:
                    forbid(v(prev, i, a), v(d, i, b))
        # With explicit offsets in [-1,1] and rest <=24h, dates >=4 apart
        # cannot violate rest. Check all closer pairs, including non-adjacent days.
        for lag in (1, 2, 3):
            prev = _offset(d, -lag)
            if prev not in p["people"] or (prev not in scope and d not in scope):
                continue
            for a in SHIFTS:
                _, end = shift_interval(prev, a, p["rules"][prev[:7]])
                for b in SHIFTS:
                    start, _ = shift_interval(d, b, rules)
                    if (start - end).total_seconds() < rules["min_rest_hours"] * 3600:
                        for i in p["people"][d].keys() & p["people"][prev].keys():
                            forbid(v(prev, i, a), v(d, i, b))
    return model, x, p
