"""Per-event holiday duty shares, with group remainder assigned to SHIFT first."""

from collections import defaultdict


def groups(ctx):
    result = defaultdict(list)
    for day, key in ctx.holidays.items():
        result[str(key)].append(day)
    return {key: sorted(ds) for key, ds in result.items()}


def holiday_spec(ctx, *, tet_core_days=(), core=False, event_days=None):
    result = {}
    core_days = set(tet_core_days)
    if core_days - set(ctx.holidays):
        raise ValueError("Tet core dates must already be configured holidays")
    events = {"TET_CORE": sorted(core_days)} if core else groups(ctx)
    selected = set(event_days) if event_days is not None else None
    for key, original_days in events.items():
        # Select an entire affected event BEFORE subtracting core dates.
        # Its immutable days in the neighboring month still count.
        if selected is not None and not selected.intersection(original_days):
            continue
        days = (
            original_days if core else [d for d in original_days if d not in core_days]
        )
        if not days:
            continue
        eligible = {
            i
            for d in days
            for i, p in ctx.staff.get(d, {}).items()
            if p["role"] == "SHIFT"
            or p["role"] == "ADMIN"
            and p.get("admin_holiday_support", False)
        }
        if not eligible:
            continue
        # A joiner/leaver participates only on their eligible event dates. With
        # stable membership this reduces exactly to base = slots // people.
        roles = {
            i: {
                ctx.staff[d][i]["role"]
                for d in days
                if i in ctx.staff[d]
                and (
                    ctx.staff[d][i]["role"] == "SHIFT"
                    or ctx.staff[d][i]["role"] == "ADMIN"
                    and ctx.staff[d][i].get("admin_holiday_support", False)
                )
            }
            for i in eligible
        }
        if any(len(rs) > 1 for rs in roles.values()):
            raise ValueError(
                "Holiday role change SHIFT/ADMIN needs explicit mixed-role monthly quota"
            )
        shifts = {i for i in eligible if roles[i] == {"SHIFT"}}
        admins = eligible - shifts
        exposure = {
            i: sum(
                i in ctx.staff[d]
                and (
                    ctx.staff[d][i]["role"] == "SHIFT"
                    or ctx.staff[d][i]["role"] == "ADMIN"
                    and ctx.staff[d][i].get("admin_holiday_support", False)
                )
                for d in days
            )
            for i in eligible
        }
        total = sum(
            (q["exact_staff"] if q["exact_staff"] is not None else q["min_staff"])
            for d in days
            for q in ctx.demands[d].values()
        )
        denominator = sum(exposure.values())
        floors = {i: total * n // denominator for i, n in exposure.items()}
        rem = total - sum(floors.values())
        admin_target = sum(floors[i] for i in admins) + max(0, rem - len(shifts))
        result[key] = dict(
            days=days,
            ids=eligible,
            shifts=shifts,
            admins=admins,
            base=total // len(eligible),
            base_by_id=floors,
            exposure=exposure,
            total_slots=total,
            admin_target=admin_target,
        )
    return result


def holiday_score(ctx, schedule, reference=None, *, tet_core_days=(), event_days=None):
    scores = {"HOLIDAY_FAIR": 0, "TET_CORE_FAIR": 0}
    for core, name in ((False, "HOLIDAY_FAIR"), (True, "TET_CORE_FAIR")):
        for item in holiday_spec(
            ctx, tet_core_days=tet_core_days, core=core, event_days=event_days
        ).values():
            counts = {
                i: sum(schedule[d].get(i) in ("1", "2", "3") for d in item["days"])
                for i in item["ids"]
            }
            if not core:
                scores[name] += abs(
                    sum(counts[i] for i in item["admins"]) - item["admin_target"]
                ) * (len(item["days"]) * len(item["ids"]) + 1)
            scores[name] += sum(
                max(0, item["base_by_id"][i] - n, n - item["base_by_id"][i] - 1)
                for i, n in counts.items()
            )
    scores["HOLIDAY_KEEP"] = sum(
        schedule.get(d, {}).get(i, "OFF") != row.get(i, "OFF")
        for d, row in (reference or {}).items()
        if d in ctx.holidays
        for i in set(row) | set(schedule.get(d, {}))
    )
    return scores
