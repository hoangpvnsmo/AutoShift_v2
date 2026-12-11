"""Preflight independently of OR-Tools. Refuse missing hard-rule inputs."""

from autoshift.rules.validator import validate, _offset
from autoshift.rules.definitions import active_staff, CODES, SHIFTS, shift_interval


def prepare(ctx, locked_cells=None, require_future=False):
    if (
        not ctx.days
        or ctx.days != [_offset(ctx.start, i) for i in range(len(ctx.days))]
        or ctx.days[-1] != ctx.end
    ):
        raise ValueError("Context must have a continuous, non-empty date scope.")
    people = {d: active_staff(ctx.staff[d]) for d in ctx.days}
    probe = {d: {i: "OFF" for i in people[d]} for d in ctx.days}
    check = validate(
        ctx, probe, locked_cells=locked_cells, require_future=require_future
    )
    if check.blockers:
        raise ValueError(
            "; ".join(f"{b.rule}: {b.day or ''} {b.message}" for b in check.blockers)
        )
    rules = {
        m: c["rules"]
        for m, c in {**ctx.boundary_months, **ctx.months}.items()
        if c is not None
    }
    history = max(
        [
            3,
            *(
                max(r["max_consecutive_nights"], r["max_consecutive_shift_days"])
                for r in rules.values()
            ),
        ]
    )
    boundary = {_offset(ctx.start, -k) for k in range(1, history + 1)}
    known = [
        d
        for d in ctx.boundary
        if d > ctx.end
        and (
            ctx.boundary_sources.get(d) not in (None, "MISSING") or ctx.boundary.get(d)
        )
    ]
    if require_future:
        known += [_offset(ctx.end, k) for k in range(1, history + 1)]
    if known:
        # No gaps in known history; include every day through last known day.
        d = _offset(ctx.end, 1)
        while d <= max(known):
            boundary.add(d)
            d = _offset(d, 1)
    for d in boundary:
        ps = active_staff(ctx.boundary_staff.get(d, {}))
        rows = ctx.boundary.get(d, {})
        if (
            not ps
            or set(ps) != set(rows)
            or any(not isinstance(c, str) or c not in CODES for c in rows.values())
            or ctx.boundary_sources.get(d) in (None, "MISSING")
        ):
            raise ValueError(f"BOUNDARY: incomplete {d}")
        people[d] = ps
    for d in people:
        try:
            for s in SHIFTS:
                shift_interval(d, s, rules[d[:7]])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"CONFIG: missing/invalid shift hours on {d}") from exc
    for d in ctx.days:
        for s in (1, 2, 3):
            q = ctx.demands[d][s]
            n = q["exact_staff"] if q["exact_staff"] is not None else q["min_staff"]
            if any(
                type(a) is not int or a < 0
                for a in (n, q["min_staff"], q["min_leaders"])
            ) or n < max(q["min_staff"], q["min_leaders"]):
                raise ValueError(f"R1: invalid demand on {d}/{s}")
    fixed = {}

    def add(d, i, c):
        if (
            d not in ctx.days
            or i not in people[d]
            or not isinstance(c, str)
            or c not in CODES
        ):
            raise ValueError(f"R9/R10: invalid fixed cell {d}/{i}/{c}")
        if (d, i) in fixed and fixed[d, i] != c:
            raise ValueError(f"R9/R10: conflicting fixed codes {d}/{i}")
        fixed[d, i] = c

    for r in ctx.requests:
        if r["kind"] in ("FIXED", "LOCK") and r["status"] in ("APPROVED", "APPLIED"):
            add(r["day"], r["employee_id"], r["code"])
    for (d, i), c in (locked_cells or {}).items():
        add(d, i, c)
    return {
        "people": people,
        "rules": rules,
        "fixed": fixed,
        "boundary": boundary,
        "end_days": sorted(set(ctx.days) | {d for d in boundary if d > ctx.end}),
    }
