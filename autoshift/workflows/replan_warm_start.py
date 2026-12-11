"""Validated same-day SHIFT transfers to initialize the joint CP-SAT search.

No change to staffing, pool totals or ADMIN. Thus work entitlement targets stay
constant, allowing exact incremental duty scores. Never a proof of optimality.
"""

from copy import deepcopy
from time import monotonic
from autoshift.rules import validate
from autoshift.rules.definitions import SHIFTS, can_work_shift
from autoshift.metrics.credit import WORK
from autoshift.metrics.balance_work import SHIFT_MINUTES


def improve_seed(
    ctx,
    reference,
    roster,
    cut,
    scores,
    scale,
    band,
    fixed,
    plans,
    announced,
    seconds,
    log,
    monthly_state=None,
):
    started = monotonic()
    best = deepcopy(roster)
    dev = dict(scores["work_deviation_scaled"])
    nights = dict(scores["night_deviation_scaled"])
    mix = dict(scores["mix_deviation_scaled"])
    # Independent scoring already provides counts and fixed pool targets.
    # Reuse them; rescanning the entire year would consume a small hint budget.
    mix_state = deepcopy(scores["mix_state"])

    def moved_mix(i, code, sign):
        m, a, mt, at = mix_state[i]
        m += sign * (code == "2")
        a += sign * (code == "3")
        numerator = abs(at * m - mt * a) * scale
        return (numerator + mt + at - 1) // (mt + at) if mt + at else 0

    threshold = int(band * scale)
    ledger = (
        {i: [dict(v) for v in scores["ot_ledger"][i]] for i in dev} if plans else {}
    )
    ds = [d for d in ctx.days if d >= cut]
    monthly = {
        (m, i): sum(best[d].get(i) in WORK["SHIFT"] for d in ds if d[:7] == m)
        for m in ctx.months
        for i in dev
    }
    accepted = attempted = 0

    def penalty(v):
        return max(0, abs(v) - threshold)

    initial = sum(map(penalty, dev.values()))
    while monotonic() - started < seconds:
        choices = []
        for d in ds:
            m = d[:7]
            pool = [i for i in dev if ctx.staff[d].get(i, {}).get("role") == "SHIFT"]
            for donor in pool:
                code = best[d][donor]
                if code not in SHIFTS or (d, donor) in fixed:
                    continue
                amount = (480 + SHIFT_MINUTES[code]) * scale
                for receiver in pool:
                    if (
                        receiver == donor
                        or best[d][receiver] != "OFF"
                        or (d, receiver) in fixed
                        or not can_work_shift(ctx.staff[d][receiver], code)
                    ):
                        continue
                    leaders = sum(
                        ctx.staff[d][j]["leader"]
                        for j, c in best[d].items()
                        if c == code
                    )
                    if (
                        leaders
                        - int(ctx.staff[d][donor]["leader"])
                        + int(ctx.staff[d][receiver]["leader"])
                        < ctx.demands[d][int(code)]["min_leaders"]
                    ):
                        continue
                    # Moving a donor's OT may reduce the next month's source.
                    # Protect every declared future use, not just total year OT.
                    ot = SHIFT_MINUTES[code]
                    if plans and any(
                        v["month"] > m and v["opening"] - ot < v["planned_use"]
                        for v in ledger[donor]
                    ):
                        continue
                    before = penalty(dev[donor]) + penalty(dev[receiver])
                    after = penalty(dev[donor] - amount) + penalty(
                        dev[receiver] + amount
                    )
                    gain = before - after
                    if gain < 0 or (gain == 0 and monthly_state is None):
                        continue

                    def excess(i, count):
                        return max(
                            0,
                            480 * count
                            + plans.get(m, {}).get(i, 0)
                            - 480 * ctx.standard_work[m][i],
                        )

                    a, b = monthly[m, donor], monthly[m, receiver]
                    if excess(donor, a - 1) + excess(receiver, b + 1) > excess(
                        donor, a
                    ) + excess(receiver, b):
                        continue
                    delta = sum(
                        reference[d].get(i, "OFF") != v
                        for i, v in ((donor, "OFF"), (receiver, code))
                    ) - sum(
                        reference[d].get(i, "OFF") != best[d][i]
                        for i in (donor, receiver)
                    )
                    night_step = scale * int(code == "1")
                    night_gain = (
                        abs(nights[donor])
                        + abs(nights[receiver])
                        - abs(nights[donor] - night_step)
                        - abs(nights[receiver] + night_step)
                    )
                    mix_gain = (
                        abs(mix[donor])
                        + abs(mix[receiver])
                        - moved_mix(donor, code, -1)
                        - moved_mix(receiver, code, 1)
                    )
                    month_rank = ()
                    if monthly_state is not None:
                        month_rank = monthly_state.rank(
                            d, donor, receiver, code, amount, delta
                        )
                        if month_rank is None:
                            continue
                        night_threshold = int(
                            monthly_state.policy.year_night_band * scale
                        )
                        night_gain = sum(
                            max(0, abs(v) - night_threshold)
                            for v in (nights[donor], nights[receiver])
                        ) - sum(
                            max(0, abs(v) - night_threshold)
                            for v in (
                                nights[donor] - night_step,
                                nights[receiver] + night_step,
                            )
                        )
                        if gain == 0 and (
                            night_gain < 0 or (night_gain == 0 and month_rank >= (0, 0))
                        ):
                            continue
                    # Approximately one-work transfers rank together so the
                    # small night OT increment cannot frontload all nights.
                    bucket = (gain + 240 * scale) // (480 * scale)
                    priority = (
                        -bucket,
                        -night_gain,
                        *month_rank,
                        -mix_gain,
                        d in announced,
                        delta,
                        d,
                        donor,
                        receiver,
                    )
                    choices.append((priority, d, donor, receiver, code, amount, delta))
        choices.sort()
        found = False
        for _, d, donor, receiver, code, amount, edit_delta in choices:
            if monotonic() - started >= seconds:
                break
            attempted += 1
            best[d][donor] = "OFF"
            best[d][receiver] = code
            # Independent full-context validation includes cross-month chains,
            # leaders, requests, rest and unchanged history.
            if validate(ctx, best, locked_cells=fixed).valid:
                if monthly_state is not None:
                    monthly_state.accept(d, donor, receiver, code, amount, edit_delta)
                monthly[d[:7], donor] -= 1
                monthly[d[:7], receiver] += 1
                dev[donor] -= amount
                dev[receiver] += amount
                night_step = scale * int(code == "1")
                nights[donor] -= night_step
                nights[receiver] += night_step
                mix[donor] = moved_mix(donor, code, -1)
                mix[receiver] = moved_mix(receiver, code, 1)
                for i, sign in ((donor, -1), (receiver, 1)):
                    mix_state[i][0] += sign * (code == "2")
                    mix_state[i][1] += sign * (code == "3")
                if plans:
                    for person, sign in ((donor, -1), (receiver, 1)):
                        for v in ledger[person]:
                            if v["month"] >= d[:7]:
                                v["closing"] += sign * SHIFT_MINUTES[code]
                            if v["month"] > d[:7]:
                                v["opening"] += sign * SHIFT_MINUTES[code]
                            if v["month"] == d[:7]:
                                v["earned_forecast"] += sign * SHIFT_MINUTES[code]
                accepted += 1
                found = True
                break
            best[d][donor] = code
            best[d][receiver] = "OFF"
        if not found:
            break
    stage = {
        "name": "MONTH_TRANSFER_SEED" if monthly_state is not None else "WARM_START",
        "status": "VALIDATED_HEURISTIC",
        "seconds": monotonic() - started,
        "accepted_transfers": accepted,
        "ot_source_protected": True,
        "attempts": attempted,
        "initial_fair_band": initial,
        "final_fair_band": sum(map(penalty, dev.values())),
        "final_fair_night": sum(map(abs, nights.values())),
        "final_fair_mix": sum(map(abs, mix.values())),
        "note": "same-day SHIFT transfers; no ADMIN increase, no proof of optimality",
    }
    log(stage)
    return best, stage
