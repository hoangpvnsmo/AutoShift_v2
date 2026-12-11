"""Local objectives. Live shared fairness is compiled in participation_fairness."""

from autoshift.metrics.credit import WORK, complete_month
from autoshift.rules.definitions import SHIFTS

from .quality_objectives import QUALITY, quality_expression

SUPPORTED = (
    "O01",
    "OT_PLAN_EXCESS",
    "ADMIN_USE",
    "ADMIN_FAIR",
    "HOLIDAY_FAIR",
    "EDIT_COUNT",
    "PREFERENCES",
    *QUALITY,
)


def expression(
    model,
    x,
    ctx,
    p,
    name,
    confirmed_mixed_quotas=(),
    resources=None,
    planning_targets=None,
):
    if name == "OT_PLAN_EXCESS":
        from autoshift.metrics.planning import validate_targets

        validate_targets(ctx, planning_targets)
        parts = []
        for month, people in planning_targets.items():
            days = [d for d in ctx.days if d[:7] == month]
            for i, target in people.items():
                work = sum(x.get((d, i, c), 0) for d in days for c in WORK["SHIFT"])
                excess = model.NewIntVar(0, len(days), f"planning_excess_{month}_{i}")
                model.AddMaxEquality(excess, [0, work - target])
                parts.append(excess)
        return sum(parts)
    if name == "ADMIN_FAIR":
        from .admin_objectives import admin_expressions

        return admin_expressions(model, x, ctx)["ADMIN_FAIR"]
    if name == "HOLIDAY_FAIR":
        from .holiday import holiday_expressions

        return holiday_expressions(model, x, ctx)["HOLIDAY_FAIR"]
    if name in QUALITY:
        return quality_expression(model, x, ctx, p, name)
    if name == "ADMIN_USE":
        return sum(
            v
            for (d, i, c), v in x.items()
            if d not in ctx.holidays
            and c in SHIFTS
            and p["people"][d][i]["role"] == "ADMIN"
        )
    if name == "O01":
        parts = []
        for m in ctx.months:
            days = [d for d in ctx.days if d[:7] == m]
            if not complete_month(ctx, m):
                raise ValueError(f"O01: partial month {m}")
            ids = set().union(*(set(p["people"][d]) for d in days))
            for i in sorted(ids):
                roles = [p["people"][d][i]["role"] for d in days if i in p["people"][d]]
                if (len(roles) != len(days) or len(set(roles)) != 1) and (
                    m,
                    i,
                ) not in confirmed_mixed_quotas:
                    raise ValueError(f"O01: unconfirmed mixed-role quota {m}/{i}")
                q = ctx.standard_work.get(m, {}).get(i)
                if type(q) is not int or q < 0:
                    raise ValueError(f"O01: invalid quota {m}/{i}")
                work = sum(
                    x.get((d, i, c), 0)
                    for d in days
                    if i in p["people"][d]
                    for c in WORK[p["people"][d][i]["role"]]
                )
                excess = model.NewIntVar(0, len(days), f"excess_{m}_{i}")
                model.AddMaxEquality(excess, [0, work - q])
                parts.append(excess)
        return sum(parts)
    if name == "EDIT_COUNT":
        if not ctx.reference or any(d not in ctx.reference for d in ctx.days):
            raise ValueError("EDIT_COUNT: complete reference days required")
        return sum(
            1 - x.get((d, i, c), 0)
            for d in ctx.days
            for i, c in ctx.reference[d].items()
            if i in p["people"][d]
        )
    if name == "PREFERENCES":
        terms = []
        for r in ctx.requests:
            if r["kind"] not in ("PREFER", "AVOID") or r["status"] not in (
                "APPROVED",
                "APPLIED",
            ):
                continue
            d, i = r["day"], r["employee_id"]
            if i not in p["people"].get(d, {}):
                raise ValueError(f"PREFERENCES: no active cell for request {r['id']}")
            hit = (
                sum(x.get((d, i, c), 0) for c in WORK[p["people"][d][i]["role"]])
                if r["code"] == "WORK"
                else x.get((d, i, r["code"]), 0)
            )
            terms.append(r["weight"] * ((1 - hit) if r["kind"] == "PREFER" else hit))
        return sum(terms)
    raise ValueError(f"Unsupported objective {name}; available: {SUPPORTED}")
