"""Live count allocator coupled to the incumbent repair model.

Aggregate counts are exact projections of day variables. This
prevents an unattainable aggregate target or stale OT after a substitution.
All months in the remaining horizon are optimized together. No SQL writes.
"""

from .excess import compile_excess
from autoshift.rules.definitions import SHIFTS
from autoshift.metrics.credit import WORK
from autoshift.metrics.balance_work import MINUTES, SHIFT_MINUTES
from autoshift.metrics.year_forecast import future_task_minutes


def compile_allocation(
    model,
    x,
    ctx,
    full_ctx,
    plan,
    annual_band_minutes,
    month_band_minutes,
    use_limits=None,
):
    ids, months = plan["ids"], plan["future"]
    tasks = future_task_minutes(full_ctx, plan)
    work, counts, earned, allocation, closing, annual_q = {}, {}, {}, {}, {}, {}
    annual_inputs, monthly_inputs = {}, {}
    big = (
        480 * (len(full_ctx.days) + 1)
        + max(plan["total"].values())
        + max(plan.get("opening_ot_minutes", plan["total"]).values())
        + 60 * len(ctx.days)
        + max(sum(tasks[m][i] for m in months) for i in ids)
    )
    for i in ids:
        balance = plan.get("opening_ot_minutes", plan["total"])[i]
        for m in months:
            days = [
                d
                for d in ctx.days
                if d[:7] == m and i in ctx.staff[d] and ctx.staff[d][i]["role"] in WORK
            ]
            shift_days = [d for d in days if ctx.staff[d][i]["role"] == "SHIFT"]
            for c in SHIFTS:
                v = model.NewIntVar(0, len(days), f"count_{m}_{i}_{c}")
                model.Add(v == sum(x.get((d, i, c), 0) for d in shift_days))
                counts[m, i, c] = v
            w = model.NewIntVar(0, len(days), f"work_{m}_{i}")
            model.Add(
                w
                == sum(
                    x.get((d, i, c), 0)
                    for d in days
                    for c in WORK[ctx.staff[d][i]["role"]]
                )
            )
            work[m, i] = w
            e = model.NewIntVar(0, big + tasks[m][i], f"earned_ot_{m}_{i}")
            model.Add(
                e
                == sum(SHIFT_MINUTES[c] * counts[m, i, c] for c in SHIFTS) + tasks[m][i]
            )
            earned[m, i] = e
            a = model.NewIntVar(0, big, f"planning_credit_{m}_{i}")
            model.Add(a <= balance)  # Current-month OT cannot be used yet.
            if m not in plan["shift_months"][i]:
                model.Add(a == 0)
            limit = (use_limits or {}).get(m, {}).get(i)
            if limit is not None:
                if type(limit) is not int or limit < 0:
                    raise ValueError(
                        "OT planning limits must be nonnegative integer minutes"
                    )
                model.Add(a <= limit)
            b = model.NewIntVar(
                0, big + sum(tasks[k][i] for k in months), f"ot_closing_{m}_{i}"
            )
            model.Add(b == balance + e - a)
            allocation[m, i], closing[m, i], balance = a, b, b
            if m in plan["shift_months"][i]:
                monthly_inputs[m, i] = (
                    MINUTES * w + a,
                    MINUTES * full_ctx.standard_work[m][i],
                    big,
                )
        q = model.NewIntVar(
            0, 3 * big + sum(tasks[m][i] for m in months), f"annual_q_{i}"
        )
        model.Add(
            q
            == MINUTES * plan["past_work"][i]
            + plan["total"][i]
            + sum(MINUTES * work[m, i] + earned[m, i] for m in months)
        )
        annual_q[i] = q
        annual_inputs[i] = (
            q,
            MINUTES * plan["standard"][i],
            3 * big,
        )
    excess = compile_excess(model, annual_inputs, monthly_inputs)
    return {
        "work": work,
        "counts": counts,
        "earned": earned,
        "allocation": allocation,
        "closing": closing,
        "annual_q": annual_q,
        "expressions": {
            **excess,
            "ADMIN_USE": sum(
                v
                for (d, i, c), v in x.items()
                if d not in ctx.holidays
                and c in SHIFTS
                and ctx.staff[d][i]["role"] == "ADMIN"
            ),
            "OT_CARRY": sum(closing[months[-1], i] for i in ids),
        },
    }
