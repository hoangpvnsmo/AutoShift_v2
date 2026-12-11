"""8.5 exact forecast and prospective OT ledger, independently rescored.

The monthly allocation is a proposed planning offset, never confirmed leave.
Actual work/OT is counted ONCE in annual Q. Allocations are not earned OT.
"""

from .excess import score_excess
from autoshift.metrics.balance_work import MINUTES, SHIFT_MINUTES
from autoshift.metrics.credit import monthly_credits


def future_task_minutes(ctx, plan):
    out = {m: dict.fromkeys(plan["ids"], 0) for m in plan["future"]}
    for r in ctx.overtime_entries:
        m, i = r["day"][:7], r["employee_id"]
        if (
            m in out
            and i in out[m]
            and ctx.staff.get(r["day"], {}).get(i, {}).get("role") == "SHIFT"
            and r.get("status", "CONFIRMED") == "CONFIRMED"
        ):
            v = r["minutes"]
            if type(v) is not int or v < 0:
                raise ValueError("Invalid declared future task minutes")
            out[m][i] += v
    return out


def forecast(ctx, schedule, plan, allocation=None, use_limits=None):
    ids, months = plan["ids"], plan["future"]
    allocation = allocation or {m: dict.fromkeys(ids, 0) for m in months}
    tasks = future_task_minutes(ctx, plan)
    credits = monthly_credits(ctx, schedule)
    if any(r["excess_work"] is None for m in months for r in credits[m].values()):
        raise ValueError(
            "8.5 requires complete months, stable roles and confirmed monthly quotas"
        )
    people, ledger = {}, {m: {} for m in months}
    monthly_q = {m: {} for m in months}
    for i in ids:
        balance = plan.get("opening_ot_minutes", plan["total"])[i]
        earned_total = work_total = 0
        for m in months:
            earned = tasks[m][i] + sum(
                SHIFT_MINUTES.get(schedule[d].get(i), 0)
                for d in ctx.days
                if d[:7] == m and ctx.staff[d].get(i, {}).get("role") == "SHIFT"
            )
            used = allocation[m][i]
            if type(used) is not int or not 0 <= used <= balance:
                raise ValueError(f"OT next-month availability violated: {m}/{i}")
            if used and m not in plan["shift_months"][i]:
                raise ValueError(
                    f"OT planning credit outside SHIFT participation: {m}/{i}"
                )
            limit = (use_limits or {}).get(m, {}).get(i)
            if limit is not None and used > limit:
                raise ValueError(f"OT planning limit violated: {m}/{i}")
            ledger[m][i] = {
                "opening": balance,
                "earned_forecast": earned,
                "allocated_plan": used,
                "closing": balance + earned - used,
            }
            balance += earned - used
            work = credits[m].get(i, {}).get("basic_work", 0)
            if m in plan["shift_months"][i]:
                monthly_q[m][i] = MINUTES * work + used
            earned_total += earned
            work_total += work
        q = (
            MINUTES * (plan["past_work"][i] + work_total)
            + plan["total"][i]
            + earned_total
        )
        standard = MINUTES * plan["standard"][i]
        people[i] = {
            "past_work": plan["past_work"][i],
            "future_work": work_total,
            "past_ot_minutes": plan["total"][i],
            "future_ot_minutes": earned_total,
            "annual_q_minutes": q,
            "annual_standard_minutes": standard,
            "annual_difference_minutes": q - standard,
            "carry_minutes": balance,
        }
    spread = max(p["annual_difference_minutes"] for p in people.values()) - min(
        p["annual_difference_minutes"] for p in people.values()
    )
    return {
        "people": people,
        "ledger": ledger,
        "monthly_q": monthly_q,
        "scores": {
            **score_excess(
                {
                    i: (v["annual_q_minutes"], v["annual_standard_minutes"])
                    for i, v in people.items()
                },
                {
                    (m, i): (q, MINUTES * ctx.standard_work[m][i])
                    for m, rs in monthly_q.items()
                    for i, q in rs.items()
                },
            ),
            "ANNUAL_SPREAD": spread,
            "OT_CARRY": sum(p["carry_minutes"] for p in people.values()),
        },
        "policy": "FORECAST_ONLY; allocation is not approved compensatory leave",
        "spread_basis": "annual Q minus personal active-month standard; participation fairness is scored separately",
    }
