"""Basic work and resource counts. Never use demand targets as monthly quota."""

from collections import Counter, defaultdict
from calendar import monthrange
from datetime import date
from autoshift.rules.definitions import CODES, SHIFTS, active_staff

WORK = {
    "SHIFT": frozenset((*SHIFTS, "CT", "DT")),
    "ADMIN": frozenset((*SHIFTS, "CT", "DT", "T")),
}


def check_cells(ctx, schedule):
    """Metrics require explicit, complete roster cells, not necessarily feasible."""
    if not ctx.days or set(schedule) != set(ctx.days):
        raise ValueError("Metrics require all and only days in context.")
    for d in ctx.days:
        rows = schedule[d]
        if set(rows) != set(active_staff(ctx.staff[d])):
            raise ValueError(f"{d}: missing or inactive employee cells.")
        if any(not isinstance(c, str) or c not in CODES for c in rows.values()):
            raise ValueError(f"{d}: invalid roster code.")
        if any(
            c == "T" and ctx.staff[d][i]["role"] == "SHIFT" for i, c in rows.items()
        ):
            raise ValueError(f"{d}: SHIFT cannot have T.")


def complete_month(ctx, m):
    y, n = map(int, m.split("-"))
    return {d for d in ctx.days if d[:7] == m} == {
        date(y, n, i).isoformat() for i in range(1, monthrange(y, n)[1] + 1)
    }


def monthly_credits(ctx, schedule, *, confirmed_mixed_quotas=()):
    """Mixed-role monthly overtime requires an explicitly approved quota policy.

    confirmed_mixed_quotas contains (month, employee_id) for explicitly approved
    monthly quotas in Context; no automatic proration. Partial month: no overtime.
    """
    check_cells(ctx, schedule)
    groups = defaultdict(lambda: defaultdict(Counter))
    for d in ctx.days:
        for i, c in schedule[d].items():
            groups[d[:7], i][ctx.staff[d][i]["role"]][c] += 1
    result = {m: {} for m in ctx.months}
    for (m, i), roles in sorted(groups.items()):
        counts = Counter()
        for cnt in roles.values():
            counts.update(cnt)
        work = {
            r: sum(n for c, n in cnt.items() if c in WORK[r])
            for r, cnt in roles.items()
        }
        basic = sum(work.values())
        quota = ctx.standard_work.get(m, {}).get(i)
        days_active = sum(counts.values())
        y, mn = map(int, m.split("-"))
        transition = len(roles) > 1 or days_active < monthrange(y, mn)[1]
        if not complete_month(ctx, m):
            reason = "PARTIAL_MONTH"
        elif quota is None:
            reason = "MISSING_QUOTA"
        elif transition and (m, i) not in confirmed_mixed_quotas:
            reason = "QUOTA_POLICY_REQUIRED"
        else:
            reason = None
        result[m][i] = {
            "counts": {c: counts[c] for c in sorted(CODES)},
            "by_role": {
                r: {c: cnt[c] for c in sorted(CODES)} for r, cnt in roles.items()
            },
            "basic_work": basic,
            "shift_work": work.get("SHIFT", 0),
            "admin_work": work.get("ADMIN", 0),
            "standard_work": quota,
            "excess_work": None if reason else max(0, basic - quota),
            "excess_unavailable_reason": reason,
            "admin_support_shifts": sum(
                roles.get("ADMIN", {}).get(c, 0) for c in SHIFTS
            ),
            "active_days": days_active,
        }
    return result


def annual_credits(monthly):
    """Aggregate supplied months only; no offset of overtime across months."""
    result = {}
    for rows in monthly.values():
        for i, r in rows.items():
            a = result.setdefault(
                i,
                {
                    "basic_work": 0,
                    "shift_work": 0,
                    "admin_support_shifts": 0,
                    "known_excess_work": 0,
                    "excess_complete": True,
                    "months": 0,
                },
            )
            for key in ("basic_work", "shift_work", "admin_support_shifts"):
                a[key] += r[key]
            a["months"] += 1
            if r["excess_work"] is None:
                a["excess_complete"] = False
            else:
                a["known_excess_work"] += r["excess_work"]
    for a in result.values():
        a["excess_work"] = a["known_excess_work"] if a["excess_complete"] else None
    return result
