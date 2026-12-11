"""Optional rest and rotation objectives; independent scorer: metrics.quality."""

from datetime import date
from autoshift.metrics.quality import offset
from autoshift.rules.definitions import CODES, SHIFTS, can_work_shift

QUALITY = ("REST_ISOLATED", "REST_WEEKEND", "ROTATION")


def quality_expression(model, x, ctx, p, name, *, anchor_days=None):
    scope = set(ctx.days)
    staff = {**ctx.boundary_staff, **ctx.staff}

    def person(d, i):
        q = staff.get(d, {}).get(i)
        if not q or q["role"] != "SHIFT":
            return None
        if d not in scope and (
            ctx.boundary_sources.get(d) in (None, "MISSING")
            or ctx.boundary.get(d, {}).get(i) not in CODES
        ):
            return None
        return q

    def v(d, i, c):
        if d in scope:
            return x.get((d, i, c), 0)
        return int(ctx.boundary.get(d, {}).get(i) == c)

    def conjunction(parts, label):
        z = model.NewBoolVar(label)
        for a in parts:
            model.Add(z <= a)
        model.Add(z >= sum(parts) - len(parts) + 1)
        return z

    terms = []
    for d in ctx.days if anchor_days is None else anchor_days:
        for i, q in p["people"][d].items():
            if q["role"] != "SHIFT":
                continue
            if name == "REST_ISOLATED":
                a, b = offset(d, -1), offset(d, 1)
                if person(a, i) and person(b, i):
                    terms.append(
                        conjunction(
                            [v(d, i, "OFF"), 1 - v(a, i, "OFF"), 1 - v(b, i, "OFF")],
                            f"{name}_{d}_{i}",
                        )
                    )
            elif name == "REST_WEEKEND":
                b = offset(d, 1)
                if date.fromisoformat(d).weekday() == 5 and person(b, i):
                    terms.append(
                        conjunction([v(d, i, "OFF"), v(b, i, "OFF")], f"{name}_{d}_{i}")
                    )
            else:
                window = [offset(d, k) for k in range(-6, 1)]
                qs = [person(w, i) for w in window]
                if not all(qs):
                    continue
                for c in SHIFTS:
                    count = sum(v(w, i, c) for w in window)
                    enough = model.NewBoolVar(f"e05_count_{d}_{i}_{c}")
                    model.Add(count >= 3).OnlyEnforceIf(enough)
                    model.Add(count <= 2).OnlyEnforceIf(enough.Not())
                    parts = [v(d, i, c), enough]
                    parts.extend(
                        1 - v(w, i, s) for w in window for s in SHIFTS if s != c
                    )
                    parts.extend(
                        1 - v(w, i, c)
                        for w, qw in zip(window, qs)
                        if sum(can_work_shift(qw, s) for s in SHIFTS) < 2
                    )
                    terms.append(conjunction(parts, f"{name}_{d}_{i}_{c}"))
    return -sum(terms) if name == "REST_WEEKEND" else sum(terms)
