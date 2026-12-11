"""Compile the same frozen annual gate checked independently by metrics."""

from autoshift.metrics.credit import WORK
from autoshift.metrics.balance_work import SHIFT_MINUTES
from autoshift.rules.definitions import SHIFTS


def compile_gate(model, x, local, full, history, tasks, gate, use):
    annual = {}
    basic = {}
    excess = []
    admin = sum(
        v
        for (d, i, c), v in x.items()
        if d not in full.holidays
        and c in SHIFTS
        and full.staff[d][i]["role"] == "ADMIN"
    )
    upper = gate["baseline_admin"] + gate["additional_admin_limit"]
    model.Add(admin <= upper)
    extra = model.NewBoolVar("annual_gate_extra_admin")
    model.Add(admin >= gate["baseline_admin"] + 1).OnlyEnforceIf(extra)
    model.Add(admin <= gate["baseline_admin"]).OnlyEnforceIf(extra.Not())

    def cell(d, i, c):
        return x.get((d, i, c), 0) if d in local.staff else int(history[d].get(i) == c)

    for i, base in gate["people"].items():
        b = o = 0
        for d in full.days:
            p = full.staff[d].get(i, {})
            if p.get("role") not in WORK:
                continue
            b += 480 * sum(cell(d, i, c) for c in WORK[p["role"]])
            if p["role"] == "SHIFT":
                o += sum(SHIFT_MINUTES[c] * cell(d, i, c) for c in SHIFTS) + tasks[
                    d
                ].get(i, 0)
        bound = (
            480 * len(full.days)
            + 45 * len(full.days)
            + sum(tasks[d].get(i, 0) for d in full.days)
            + 1
        )
        q = model.NewIntVar(0, bound, f"gate_annual_q_{i}")
        model.Add(q == b + o)
        release = model.NewIntVar(0, 480 * len(full.days), f"gate_basic_release_{i}")
        model.AddMaxEquality(release, [0, base["basic_minutes"] - b])
        allocated = sum(rs.get(i, 0) for rs in use.values())
        model.Add(allocated <= base["eligible_relief_minutes"])
        model.Add(allocated <= release)
        used = model.NewBoolVar(f"gate_has_allocation_{i}")
        model.Add(allocated >= 1).OnlyEnforceIf(used)
        model.Add(allocated == 0).OnlyEnforceIf(used.Not())
        floor = min(base["total_minutes"], base["standard_minutes"])
        model.Add(q >= floor).OnlyEnforceIf(extra)
        model.Add(q >= floor).OnlyEnforceIf(used)
        e = model.NewIntVar(0, bound, f"gate_annual_excess_{i}")
        model.AddMaxEquality(e, [0, q - base["standard_minutes"]])
        excess.append(e)
        annual[i] = q
        basic[i] = b
    return {
        "annual": annual,
        "basic": basic,
        "annual_excess": sum(excess),
        "admin": admin,
    }
