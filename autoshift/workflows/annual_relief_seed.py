"""Optional validated annual-relief hint for REPLAN's joint solver.

Only above-standard SHIFT may be released; every accepted move passes the same
annual gate and full Validator. No approved leave or source balance is invented.
"""

from copy import deepcopy
from math import ceil
from time import monotonic
from zlib import crc32
from autoshift.metrics.annual_ot_gate import annual_rows, audit_gate, admin_count
from autoshift.metrics.balance_work import SHIFT_MINUTES
from autoshift.metrics.credit import WORK
from autoshift.rules import validate
from autoshift.rules.definitions import SHIFTS, can_assign_shift


def annual_relief_seed(
    ctx,
    schedule,
    cut,
    tasks,
    gate,
    plans,
    ledger,
    edit_ref,
    announced,
    fixed,
    profile,
    *,
    seconds,
    max_edits=None,
    log=print,
):
    started = monotonic()
    s = deepcopy(schedule)
    year = annual_rows(ctx, s, tasks, gate["people"])
    ledger = deepcopy(ledger)
    days = list(edit_ref)
    monthly = {}
    for d in days:
        for i, c in s[d].items():
            key = d[:7], i
            monthly[key] = monthly.get(key, 0) + int(c in WORK[ctx.staff[d][i]["role"]])
    daily = {
        d: sum(s[d].get(i, "ABSENT") != c for i, c in row.items())
        for d, row in edit_ref.items()
    }
    edits = sum(daily.values())
    support = {
        i: sum(
            ctx.staff[d].get(i, {}).get("role") == "ADMIN" and s[d].get(i) in SHIFTS
            for d in ctx.days
        )
        for i in ctx.employees
    }
    caps = {i: v["capacity"] for i, v in profile["YEAR"].items() if v["capacity"]}
    removed = {i: dict.fromkeys(SHIFTS, 0) for i in year}
    accepted = attempted = 0
    initial = sum(max(0, v["difference_minutes"]) for v in year.values())
    limit = gate["baseline_admin"] + gate["additional_admin_limit"]
    admin = admin_count(ctx, s, cut)
    while admin < limit and monotonic() - started < seconds:
        options = []
        cap = sum(caps.values())
        total = sum(support.get(i, 0) for i in caps)
        for d in days:
            # Hint relief uses ordinary days; preserve holiday shares/night mix.
            # The main live model still opens eligible holiday assignments.
            if d in ctx.holidays:
                continue
            m = d[:7]
            for i, r in year.items():
                c = s[d].get(i)
                if (
                    ctx.staff[d].get(i, {}).get("role") != "SHIFT"
                    or c not in SHIFTS
                    or (d, i) in fixed
                    or not gate["people"][i]["eligible_relief_minutes"]
                ):
                    continue
                amount = 480 + SHIFT_MINUTES[c]
                if r["total_minutes"] - amount < r["standard_minutes"]:
                    continue
                if any(
                    v["month"] > m
                    and v["opening"] - SHIFT_MINUTES[c] < v["planned_use"]
                    for v in ledger[i]
                ):
                    continue
                for j, p in ctx.staff[d].items():
                    if (
                        p["role"] != "ADMIN"
                        or (d, j) in fixed
                        or not can_assign_shift(p, c, d, ctx.months[m]["rules"])
                        or s[d][j] not in ("T", "OFF")
                    ):
                        continue
                    leaders = sum(
                        ctx.staff[d][k]["leader"] for k, v in s[d].items() if v == c
                    )
                    if (
                        leaders - int(ctx.staff[d][i]["leader"]) + int(p["leader"])
                        < ctx.demands[d][int(c)]["min_leaders"]
                    ):
                        continue
                    delta_basic = int(s[d][j] == "OFF")
                    if j in year and sum(v.get(j, 0) for v in plans.values()) > max(
                        0,
                        gate["people"][j]["basic_minutes"]
                        - year[j]["basic_minutes"]
                        - 480 * delta_basic,
                    ):
                        continue

                    def ex(k, n):
                        return max(
                            0,
                            480 * n
                            + plans.get(m, {}).get(k, 0)
                            - 480 * ctx.standard_work[m][k],
                        )

                    if ex(i, monthly[m, i] - 1) + ex(
                        j, monthly[m, j] + delta_basic
                    ) > ex(i, monthly[m, i]) + ex(j, monthly[m, j]):
                        continue
                    delta = sum(
                        edit_ref[d][k] != v for k, v in ((i, "OFF"), (j, c))
                    ) - sum(edit_ref[d][k] != s[d][k] for k in (i, j))
                    if max_edits is not None and edits + delta > max_edits:
                        continue
                    fair = sum(
                        abs(
                            cap * (support.get(k, 0) + int(k == j))
                            - capacity * (total + 1)
                        )
                        for k, capacity in caps.items()
                    )
                    rank = (
                        -ceil(r["difference_minutes"] / 480),
                        removed[i][c],
                        fair,
                        d in announced,
                        delta,
                        daily[d] + delta,
                        crc32(f"{d}/{i}/{j}".encode()),
                    )
                    options.append((rank, d, i, j, c, delta_basic, delta))
        options.sort()
        found = False
        for _, d, i, j, c, delta_basic, delta in options:
            if monotonic() - started >= seconds:
                break
            attempted += 1
            old = s[d][j]
            s[d][i] = "OFF"
            s[d][j] = c
            if not validate(ctx, s, locked_cells=fixed).valid:
                s[d][i] = c
                s[d][j] = old
                continue
            try:
                audit_gate(ctx, s, cut, tasks, gate, plans)
            except ValueError:
                s[d][i] = c
                s[d][j] = old
                continue
            year = annual_rows(ctx, s, tasks, gate["people"])
            monthly[d[:7], i] -= 1
            monthly[d[:7], j] += delta_basic
            for v in ledger[i]:
                if v["month"] >= d[:7]:
                    v["closing"] -= SHIFT_MINUTES[c]
                if v["month"] > d[:7]:
                    v["opening"] -= SHIFT_MINUTES[c]
                if v["month"] == d[:7]:
                    v["earned_forecast"] -= SHIFT_MINUTES[c]
            support[j] = support.get(j, 0) + 1
            removed[i][c] += 1
            daily[d] += delta
            edits += delta
            accepted += 1
            admin += 1
            found = True
            break
        if not found:
            break
    stage = {
        "name": "ANNUAL_OT_SEED",
        "status": "VALIDATED_HEURISTIC",
        "seconds": monotonic() - started,
        "accepted": accepted,
        "attempts": attempted,
        "before_excess_minutes": initial,
        "after_excess_minutes": sum(
            max(0, v["difference_minutes"]) for v in year.values()
        ),
        "note": "hint only; no global optimality proof; annual and monthly source gates retained",
    }
    log(stage)
    return s, stage
