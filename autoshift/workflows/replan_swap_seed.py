"""Validated shift-type swaps after work transfers, without adding ADMIN.

Swapping two SHIFT assignments on one day keeps basic work and demand fixed,
but updates each owner's forecast OT. It can fix nights when a work transfer
would unnecessarily move a whole workday. This is a bounded hint search only.
"""

from copy import deepcopy
from time import monotonic

from autoshift.metrics.balance_work import SHIFT_MINUTES
from autoshift.metrics.replan_scores import independent_scores
from autoshift.rules import validate
from autoshift.rules.definitions import SHIFTS, can_work_shift
from .replan_transfer_state import TransferState


def swap_priority(work_gain, night_gain, month_peak_gain, month_total_gain):
    """Rank a same-day type swap; positive gains mean an improvement.

    Improving the night band may trade earned OT minutes, never basic work.
    At equal night quality, protect the work band before monthly refinement.
    One function defines both admissibility and sorting to keep them consistent.
    """
    if night_gain < 0 or (night_gain == 0 and work_gain < 0):
        return None
    gains = (night_gain, work_gain, month_peak_gain, month_total_gain)
    return tuple(-v for v in gains) if gains > (0, 0, 0, 0) else None


def swap_seed(
    ctx,
    original,
    initial,
    cut,
    tasks,
    rows,
    scale,
    band,
    spec,
    policy,
    profile,
    edit_ref,
    announced,
    window,
    opening,
    locks,
    seconds,
    max_edits,
    log,
):
    started = monotonic()
    best = deepcopy(initial)
    scores = independent_scores(
        ctx,
        original,
        best,
        cut,
        tasks,
        rows,
        scale,
        profile,
        edit_ref,
        announced,
        window,
        {},
        opening,
    )
    work = dict(scores["work_deviation_scaled"])
    nights = dict(scores["night_deviation_scaled"])
    state = TransferState(ctx, best, tasks, spec, scale, policy, edit_ref, max_edits)
    accepted = attempted = 0
    wt = int(band * scale)
    nt = int(policy.year_night_band * scale)

    def excess(value, tolerance):
        return max(0, abs(value) - tolerance)

    while monotonic() - started < seconds:
        choices = []
        pair_cache = {}
        global_peak = max((max(v) for v in state.penalties.values()), default=0)
        for d in ctx.days:
            if d < cut:
                continue
            pool = [
                i
                for i in rows
                if ctx.staff[d].get(i, {}).get("role") == "SHIFT"
                and best[d].get(i) in SHIFTS
                and (d, i) not in locks
            ]
            for pos, a in enumerate(pool):
                ca = best[d][a]
                for b in pool[pos + 1 :]:
                    cb = best[d][b]
                    if (
                        ca == cb
                        or not can_work_shift(ctx.staff[d][a], cb)
                        or not can_work_shift(ctx.staff[d][b], ca)
                    ):
                        continue
                    delta = (SHIFT_MINUTES[cb] - SHIFT_MINUTES[ca]) * scale
                    night_delta = ((cb == "1") - (ca == "1")) * scale
                    wg = (
                        sum(excess(work[i], wt) for i in (a, b))
                        - excess(work[a] + delta, wt)
                        - excess(work[b] - delta, wt)
                    )
                    ng = (
                        sum(excess(nights[i], nt) for i in (a, b))
                        - excess(nights[a] + night_delta, nt)
                        - excess(nights[b] - night_delta, nt)
                    )
                    cache_key = (d[:7], a, b, ca, cb)
                    if cache_key in pair_cache:
                        keys, updated, penalties, pg, tg = pair_cache[cache_key]
                    else:
                        keys = [(d[:7], a), (d[:7], b)]
                        updated = []
                        for key, old, new, amount, ns in (
                            (keys[0], ca, cb, delta, night_delta),
                            (keys[1], cb, ca, -delta, -night_delta),
                        ):
                            value = list(state.values[key])
                            value[0] += amount
                            value[1] += ns
                            value[2] += (new == "2") - (old == "2")
                            value[3] += (new == "3") - (old == "3")
                            updated.append(value)
                        penalties = [state.penalty(v) for v in updated]
                        unaffected = max(
                            (
                                max(v)
                                for k, v in state.penalties.items()
                                if k not in keys
                            ),
                            default=0,
                        )
                        pg = global_peak - max(unaffected, *(max(v) for v in penalties))
                        tg = sum(sum(state.penalties[k]) for k in keys) - sum(
                            map(sum, penalties)
                        )
                        pair_cache[cache_key] = keys, updated, penalties, pg, tg
                    # Do not spend edits on residuals already inside all bands.
                    priority = swap_priority(wg, ng, pg, tg)
                    if priority is None:
                        continue
                    edit_delta = sum(
                        original[d].get(i, "OFF") != c for i, c in ((a, cb), (b, ca))
                    ) - sum(original[d].get(i, "OFF") != best[d][i] for i in (a, b))
                    if max_edits is not None and state.edits + edit_delta > max_edits:
                        continue
                    rank = (
                        *priority,
                        edit_delta if d not in announced else 1000 + edit_delta,
                        d,
                        a,
                        b,
                    )
                    choices.append(
                        (
                            rank,
                            d,
                            a,
                            b,
                            ca,
                            cb,
                            delta,
                            night_delta,
                            keys,
                            updated,
                            penalties,
                            edit_delta,
                        )
                    )
        choices.sort(key=lambda v: v[0])
        found = False
        for (
            _,
            d,
            a,
            b,
            ca,
            cb,
            delta,
            night_delta,
            keys,
            updated,
            penalties,
            edit_delta,
        ) in choices:
            if monotonic() - started >= seconds:
                break
            attempted += 1
            best[d][a], best[d][b] = cb, ca
            if validate(ctx, best, locked_cells=locks).valid:
                work[a] += delta
                work[b] -= delta
                nights[a] += night_delta
                nights[b] -= night_delta
                for key, value, penalty in zip(keys, updated, penalties):
                    state.values[key] = value
                    state.penalties[key] = penalty
                state.edits += edit_delta
                accepted += 1
                found = True
                break
            best[d][a], best[d][b] = ca, cb
        if not found:
            break
    stage = {
        "name": "MONTH_TYPE_SWAP_SEED",
        "status": "VALIDATED_HEURISTIC",
        "seconds": monotonic() - started,
        "accepted_swaps": accepted,
        "attempts": attempted,
        "scope": "SHIFT_ONLY_ALL_REMAINING_MONTHS",
        "note": "same-day types swapped; basic work, staffing and ADMIN unchanged; forecast OT recomputed",
    }
    log(stage)
    return best, stage
