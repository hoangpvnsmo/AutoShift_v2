"""Independent, JSON-friendly audit for every workflow and its before/after report."""

from autoshift.metrics.credit import WORK
from autoshift.metrics.balance_work import SHIFT_MINUTES
from autoshift.metrics.annual_ot_gate import task_minutes
from autoshift.metrics.participation import fair_rows, annual_scores
from autoshift.metrics.holiday import holiday_spec, holiday_score
from autoshift.rules import validate


def audit_schedule(
    ctx, schedule, *, before=None, editable_from=None, month=None, tet_core_days=()
):
    tasks = task_minutes(ctx, {}, ctx.start)
    monthly = []
    annual = {}
    for m in ctx.months:
        ds = [d for d in ctx.days if d[:7] == m]
        ids = sorted({i for d in ds for i in schedule[d]})
        for i in ids:
            active = [d for d in ds if i in schedule[d]]
            counts = {
                c: sum(schedule[d].get(i) == c for d in active)
                for c in ("1", "2", "3", "CT", "DT", "BKD", "T")
            }
            basic = sum(schedule[d][i] in WORK[ctx.staff[d][i]["role"]] for d in active)
            shift_ot = sum(
                SHIFT_MINUTES.get(schedule[d][i], 0)
                for d in active
                if ctx.staff[d][i]["role"] == "SHIFT"
            )
            extra = sum(tasks[d].get(i, 0) for d in active)
            standard = ctx.standard_work[m].get(i) if len(active) == len(ds) else None
            q = basic + (shift_ot + extra) / 480
            row = dict(
                month=m,
                employee_id=i,
                role="/".join(sorted({ctx.staff[d][i]["role"] for d in active})),
                basic=basic,
                night=counts["1"],
                morning=counts["2"],
                afternoon=counts["3"],
                ct=counts["CT"],
                dt=counts["DT"],
                bkd=counts["BKD"],
                t=counts["T"],
                shift_ot_minutes=shift_ot,
                task_ot_minutes=extra,
                q=q,
                standard=standard,
                difference=q - standard if standard is not None else None,
            )
            monthly.append(row)
            person = annual.setdefault(
                i,
                dict(
                    employee_id=i,
                    name=ctx.employees[i],
                    basic=0,
                    night=0,
                    morning=0,
                    afternoon=0,
                    shift_ot_minutes=0,
                    task_ot_minutes=0,
                    q=0,
                    standard=0,
                    months=0,
                    quota_complete=True,
                ),
            )
            for k in (
                "basic",
                "night",
                "morning",
                "afternoon",
                "shift_ot_minutes",
                "task_ot_minutes",
                "q",
            ):
                person[k] += row[k]
            person["months"] += 1
            person["quota_complete"] &= standard is not None
            if standard is not None:
                person["standard"] += standard
    _, entries, scale = fair_rows(ctx, schedule, editable_from or ctx.start, tasks)
    fair = annual_scores(ctx, schedule, tasks, entries, scale)
    for i, p in annual.items():
        p["difference"] = p["q"] - p["standard"] if p["quota_complete"] else None
        p["night_target"] = (
            p["night"] - fair["night_deviation"].get(i, 0) if i in entries else None
        )
        p["night_deviation"] = fair["night_deviation"].get(i)
        p["work_fair_deviation"] = (
            fair["work_deviation_minutes"].get(i, 0) / 480 if i in entries else None
        )
    events = []
    for core in (False, True):
        for name, spec in holiday_spec(
            ctx, tet_core_days=tet_core_days, core=core
        ).items():
            people = []
            for i in sorted(spec["ids"]):
                n = sum(schedule[d].get(i) in ("1", "2", "3") for d in spec["days"])
                old = (
                    sum(
                        before.get(d, {}).get(i) in ("1", "2", "3")
                        for d in spec["days"]
                    )
                    if before
                    else n
                )
                people.append(
                    dict(
                        employee_id=i,
                        role="SHIFT" if i in spec["shifts"] else "ADMIN",
                        before=old,
                        after=n,
                        target_floor=spec["base_by_id"][i],
                        exposure=spec["exposure"][i],
                    )
                )
            events.append(
                dict(
                    name=name,
                    core=core,
                    days=spec["days"],
                    people=people,
                    admin_target=None if core else spec["admin_target"],
                    admin_actual=sum(
                        p["after"] for p in people if p["role"] == "ADMIN"
                    ),
                )
            )
    changes = []
    for d in ctx.days:
        if month and d[:7] != month or editable_from and d < editable_from:
            continue
        if before is not None:
            for i in sorted(set(before.get(d, {})) | set(schedule[d])):
                a = before.get(d, {}).get(i, "OFF")
                b = schedule[d].get(i, "OFF")
                if a != b:
                    changes.append(
                        dict(
                            day=d,
                            employee_id=i,
                            before=a,
                            after=b,
                            holiday=d in ctx.holidays,
                        )
                    )
    cells = sum(
        len(set((before or schedule).get(d, {})) | set(schedule[d]))
        for d in ctx.days
        if (not month or d[:7] == month) and (not editable_from or d >= editable_from)
    )
    return dict(
        validation=validate(ctx, schedule).to_dict(),
        annual=list(annual.values()),
        monthly=monthly,
        holidays=events,
        holiday_scores=holiday_score(
            ctx, schedule, before, tet_core_days=tet_core_days
        ),
        changes=changes,
        changed_cells=len(changes),
        affected_ids=sorted({v["employee_id"] for v in changes}),
        affected_people=len({v["employee_id"] for v in changes}),
        compared_cells=cells,
        change_fraction=len(changes) / cells if cells else 0,
        holiday_changed_cells=sum(v["holiday"] for v in changes),
        scale=scale,
        night_deviation=fair["night_deviation"],
        work_deviation_minutes=fair["work_deviation_minutes"],
    )
