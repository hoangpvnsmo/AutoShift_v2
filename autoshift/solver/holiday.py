"""Independent CP counterpart of the unchanged holiday-event policy.

Tet core uses a separate fair-share score without SHIFT remainder preference.
Outside core, the normal ADMIN target and SHIFT-first remainder are unchanged.
"""

from autoshift.metrics.holiday import holiday_spec


def holiday_expressions(
    model, x, ctx, reference=None, *, tet_core_days=(), event_days=None
):
    editable = {d for d, i, c in x}
    represented = {(d, i) for d, i, c in x}

    def cell(d, i, c):
        if d in editable:
            # An absent joiner/leaver has a virtual OFF cell, like EDIT_COUNT.
            return x.get((d, i, c), 0) if (d, i) in represented else int(c == "OFF")
        return int((reference or {}).get(d, {}).get(i, "OFF") == c)

    expressions = {}
    for core, name in ((False, "HOLIDAY_FAIR"), (True, "TET_CORE_FAIR")):
        parts = []
        for key, item in holiday_spec(
            ctx, tet_core_days=tet_core_days, core=core, event_days=event_days
        ).items():
            counts = {
                i: sum(cell(d, i, c) for d in item["days"] for c in ("1", "2", "3"))
                for i in item["ids"]
            }
            bound = len(item["days"]) * len(item["ids"]) + 1
            if not core:
                v = model.NewIntVar(0, bound, "holiday_admin_" + key)
                model.AddAbsEquality(
                    v, sum(counts[i] for i in item["admins"]) - item["admin_target"]
                )
                parts.append(v * bound)
            for i, n in counts.items():
                e = model.NewIntVar(0, bound, f"holiday_person_{key}_{i}_{core}")
                model.AddMaxEquality(
                    e, [0, item["base_by_id"][i] - n, n - item["base_by_id"][i] - 1]
                )
                parts.append(e)
        expressions[name] = sum(parts)
    expressions["HOLIDAY_KEEP"] = sum(
        1 - cell(d, i, row.get(i, "OFF"))
        for d, row in (reference or {}).items()
        if d in ctx.holidays and d in editable
        for i in set(row) | set(ctx.staff.get(d, {}))
    )
    return expressions
