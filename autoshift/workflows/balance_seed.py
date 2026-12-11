"""Bounded verified warm start. Exact live annual Q; no stale OT constants.

Not an optimality certificate. All candidates pass full-year Validator. Every
iteration considers the entire remaining calendar; date ties use neutral hash,
not ascending day/employee ID. CP-SAT subsequently improves this incumbent.
"""

from copy import deepcopy
from math import floor
from math import ceil
from time import monotonic
from zlib import crc32
from autoshift.metrics.balance_work import SHIFT_MINUTES
from autoshift.metrics.year_forecast import forecast
from autoshift.metrics.credit import monthly_credits
from autoshift.metrics.annual_ot_gate import task_minutes
from autoshift.metrics.participation import fair_rows, person_observations
from autoshift.metrics.admin_support import score_support
from autoshift.rules import validate
from autoshift.rules.definitions import SHIFTS, can_assign_shift
from autoshift.rules.admin_policy import strict_admin
from .schedule_utils import fixed_cells, ordinary
from .annual import month_context


def live_seed(
    ctx,
    reference,
    plan,
    profile,
    *,
    annual_band,
    width=7,
    seconds=25,
    max_change_fraction=None,
    change_reference=None,
    log=print,
):
    started = monotonic()
    s = deepcopy(reference)
    locked = fixed_cells(ctx, reference)
    out = forecast(ctx, s, plan)
    q = {i: v["annual_q_minutes"] for i, v in out["people"].items()}
    standards = {i: v["annual_standard_minutes"] for i, v in out["people"].items()}
    days = [d for d in ctx.days if d[:7] in plan["future"]]
    windows = [
        days[j : j + min(width, len(days))]
        for j in range(max(1, len(days) - width + 1))
    ]
    memberships = {
        d: [j for j, window in enumerate(windows) if d in window] for d in days
    }
    edit_ref = change_reference or reference
    per_day = {d: sum(c != s[d][i] for i, c in edit_ref[d].items()) for d in days}
    edits = {m: sum(per_day[d] for d in days if d[:7] == m) for m in plan["future"]}
    support = score_support(ctx, s, profile=profile)["periods"]["YEAR"]
    admin_count = {i: v["support"] for i, v in support.items()}
    credits = monthly_credits(ctx, s)
    locals = {m: month_context(ctx, m, s, include_future=True) for m in plan["future"]}
    work = {(m, i): r["basic_work"] for m, rs in credits.items() for i, r in rs.items()}
    eligible = {i: v["capacity"] for i, v in profile["YEAR"].items() if v["capacity"]}
    tasks = task_minutes(ctx, {}, days[0])
    _, rows, scale = fair_rows(ctx, reference, days[0], tasks)
    observations = {
        i: person_observations(ctx, reference, tasks, i, entries, scale)
        for i, entries in rows.items()
    }
    shift_counts = {i: value[2] for i, value in observations.items()}
    night_guide = {i: value[3]["1"] for i, value in observations.items()}

    def relief_rank(values):
        # Hint only: compare personal active-month surplus, never full-year Q
        # against a joiner's six-month Q. Main fairness uses live daily shares.
        deviations = [values[i] - standards[i] for i in values]
        return (
            sum(max(0, v) for v in deviations),
            max(max(0, abs(v) - annual_band) for v in deviations),
            sum(max(0, abs(v) - annual_band) for v in deviations),
        )

    total_cap = sum(eligible.values())
    admins = {
        (d, c): [
            (j, p)
            for j, p in ctx.staff[d].items()
            if p["role"] == "ADMIN"
            and (d, j) not in locked
            and can_assign_shift(p, c, d, ctx.months[d[:7]]["rules"])
        ]
        for d in days
        for c in SHIFTS
    }
    moves = checks = 0
    while monotonic() - started < seconds:
        current_rank = relief_rank(q)
        if not current_rank[0]:
            break
        window_totals = [sum(per_day[w] for w in window) for window in windows]
        pressure = {
            d: max((window_totals[j] for j in memberships[d]), default=0) for d in days
        }
        options = []
        total_admin = sum(admin_count.get(i, 0) for i in eligible)
        # These ranks depend on the employee/shift, not on the selected day.
        # Calculate them once per iteration rather than for every date pair.
        fair_by_admin = {
            j: sum(
                abs(
                    total_cap * (admin_count.get(k, 0) + int(k == j))
                    - cap * (total_admin + 1)
                )
                for k, cap in eligible.items()
            )
            for j in ctx.employees
        }
        relief = {}
        for i in plan["ids"]:
            for c in SHIFTS:
                nq = {**q, i: q[i] - 480 - SHIFT_MINUTES[c]}
                if q[i] <= standards[i] or nq[i] < standards[i]:
                    continue
                key = relief_rank(nq)
                if key < current_rank:
                    relief[i, c] = (nq, tuple(ceil(v / 480) for v in key))
        for i in plan["ids"]:
            for d in days:
                if ctx.staff[d].get(i, {}).get("role") != "SHIFT":
                    continue
                c = s[d][i]
                m = d[:7]
                if c not in SHIFTS or (d, i) in locked:
                    continue
                if (i, c) not in relief:
                    continue
                nq, key_rank = relief[i, c]
                if max_change_fraction is not None and edits[m] + 2 > floor(
                    max_change_fraction
                    * sum(len(reference[w]) for w in days if w[:7] == m)
                ):
                    continue
                for j, p in admins[d, c]:
                    if s[d][j] not in ("T", "OFF"):
                        continue
                    leaders = sum(
                        ctx.staff[d][k]["leader"] for k, v in s[d].items() if v == c
                    )
                    if (
                        leaders - int(ctx.staff[d][i]["leader"]) + int(p["leader"])
                        < ctx.demands[d][int(c)]["min_leaders"]
                    ):
                        continue
                    delta_work = int(s[d][j] == "OFF")
                    if strict_admin(ctx.months[m]["rules"]) and (
                        work[m, j] + delta_work != ctx.standard_work[m][j]
                    ):
                        # This greedy move has no compensating T -> OFF cell.
                        # Leave such multi-cell repairs to the live CP seed.
                        continue
                    if work[m, j] + delta_work > max(
                        ctx.standard_work[m][j], credits[m][j]["basic_work"]
                    ):
                        continue
                    fair = fair_by_admin[j] if d not in ctx.holidays else 0
                    night_cost = abs(
                        shift_counts[i]["1"] - int(c == "1") - night_guide[i]
                    )
                    mix_cost = abs(
                        shift_counts[i]["2"]
                        - int(c == "2")
                        - shift_counts[i]["3"]
                        + int(c == "3")
                    )
                    # Bucket sub-day forecast differences. Otherwise a 15-minute
                    # gain would always remove nights before equally useful
                    # morning/afternoon cells, destroying annual night fairness.
                    rank = (
                        *key_rank,
                        int(d in ctx.holidays),
                        fair,
                        night_cost,
                        mix_cost,
                        pressure[d] + 2,
                        per_day[d] + 2,
                        crc32(f"{d}/{i}/{j}".encode()),
                    )
                    options.append((rank, d, i, j, c, delta_work, nq))
        options.sort(key=lambda row: row[0])
        found = False
        for _, d, i, j, c, delta_work, nq in options:
            if monotonic() - started >= seconds:
                break
            new = {**s, d: {**s[d], i: ordinary(ctx, d, i), j: c}}
            checks += 1
            local = locals[d[:7]]
            local.boundary = {
                w: s.get(w, ctx.boundary.get(w, {})) for w in local.boundary
            }
            if not validate(
                local,
                {w: new[w] for w in local.days},
                locked_cells={
                    key: v for key, v in locked.items() if key[0] in local.days
                },
            ).valid:
                continue
            if not validate(ctx, new, locked_cells=locked).valid:
                continue
            s = new
            q = nq
            if d not in ctx.holidays:
                admin_count[j] = admin_count.get(j, 0) + 1
            work[d[:7], j] += delta_work
            shift_counts[i][c] -= 1
            per_day[d] += 2
            edits[d[:7]] += 2
            moves += 1
            found = True
            break
        if not found:
            break
    row = {
        "phase": "LIVE_SEED",
        "accepted": moves,
        "checks": checks,
        "seconds": round(monotonic() - started, 3),
    }
    log(row)
    return s, row
