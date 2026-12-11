"""8.5 ANNUAL: sequential live monthly models with cumulative fairness."""

from autoshift.rules.admin_policy import activate_admin_policy
from copy import deepcopy
from dataclasses import replace
from datetime import date, timedelta
from time import monotonic
from autoshift.metrics import calculate_metrics
from autoshift.rules import validate
from autoshift.solver.inputs import prepare
from .fresh import run_fresh
from .objective_policy import ANNUAL_ORDER, expand_order
from autoshift.metrics.planning import annual_targets


def offset(day, n):
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def history_length(ctx):
    configs = [*ctx.months.values(), *ctx.boundary_months.values()]
    return max(
        6,
        *(
            max(
                c["rules"]["max_consecutive_nights"],
                c["rules"]["max_consecutive_shift_days"],
            )
            for c in configs
            if c is not None
        ),
    )


def month_context(ctx, month, completed, *, include_future=False):
    """Slice the already-loaded year. Only known generated days become history.

    include_future=True is for final scoring/export, not the sequential solve.
    External boundary rows always retain their original source labels.
    """
    days = [d for d in ctx.days if d[:7] == month]
    if not days:
        raise ValueError(f"Month outside annual context: {month}")
    start, end = days[0], days[-1]
    n = history_length(ctx)
    edges = [offset(start, -i) for i in range(n, 0, -1)] + [
        offset(end, i) for i in range(1, n + 1)
    ]
    boundary, staff, sources, configs = {}, {}, {}, {}
    for d in edges:
        if d in ctx.staff:
            staff[d] = ctx.staff[d]
            known = d in completed and (d < start or include_future)
            boundary[d] = completed[d] if known else {}
            sources[d] = "ANNUAL_SEED" if known else "MISSING"
            configs[d[:7]] = ctx.months[d[:7]]
        else:
            boundary[d] = ctx.boundary.get(d, {})
            staff[d] = ctx.boundary_staff.get(d, {})
            sources[d] = ctx.boundary_sources.get(d, "MISSING")
            configs[d[:7]] = ctx.boundary_months.get(d[:7])
    return deepcopy(
        replace(
            ctx,
            start=start,
            end=end,
            days=days,
            staff={d: ctx.staff[d] for d in days},
            months={month: ctx.months[month]},
            standard_work={month: ctx.standard_work[month]},
            demands={d: ctx.demands[d] for d in days},
            holidays={d: v for d, v in ctx.holidays.items() if start <= d <= end},
            requests=[r for r in ctx.requests if start <= r["day"] <= end],
            overtime_entries=[
                r for r in ctx.overtime_entries if start <= r["day"] <= end
            ],
            reference={},
            reference_versions={},
            boundary=boundary,
            boundary_staff=staff,
            boundary_months=configs,
            boundary_sources=sources,
            warnings=[
                "Final monthly scoring uses known adjacent annual days."
                if include_future
                else "Annual seed: future internal dates are unknown until solved."
            ],
        )
    )


def event_blocks(ctx):
    """Adjacent months in one holiday event must be solved together."""
    from autoshift.metrics.holiday import groups

    spans = [(min(ds)[:7], max(ds)[:7]) for ds in groups(ctx).values()]
    blocks = []
    for month in sorted(ctx.months):
        if blocks and any(a <= blocks[-1][-1] and month <= b for a, b in spans):
            blocks[-1].append(month)
        else:
            blocks.append([month])
    return blocks


def block_context(ctx, months, completed):
    from dataclasses import replace
    from copy import deepcopy

    first = month_context(ctx, months[0], completed)
    last = month_context(ctx, months[-1], completed)
    days = [d for d in ctx.days if d[:7] in months]
    boundary = {
        d: v
        for local in (first, last)
        for d, v in local.boundary.items()
        if d < days[0] or d > days[-1]
    }
    return replace(
        deepcopy(ctx),
        start=days[0],
        end=days[-1],
        days=days,
        months={m: deepcopy(ctx.months[m]) for m in months},
        standard_work={m: deepcopy(ctx.standard_work[m]) for m in months},
        staff={d: deepcopy(ctx.staff[d]) for d in days},
        demands={d: deepcopy(ctx.demands[d]) for d in days},
        holidays={d: v for d, v in ctx.holidays.items() if d in days},
        requests=[r for r in ctx.requests if r["day"] in days],
        overtime_entries=[r for r in ctx.overtime_entries if r["day"] in days],
        reference={},
        reference_versions={},
        boundary=boundary,
        boundary_staff={
            d: (first.boundary_staff if d < days[0] else last.boundary_staff)[d]
            for d in boundary
        },
        boundary_sources={
            d: (first.boundary_sources if d < days[0] else last.boundary_sources)[d]
            for d in boundary
        },
        boundary_months={**first.boundary_months, **last.boundary_months},
    )


def prefix_context(ctx, end):
    """Only completed dates and the block under solve enter cumulative targets."""
    days = [d for d in ctx.days if d <= end]
    months = {m: deepcopy(v) for m, v in ctx.months.items() if m <= end[:7]}
    return replace(
        deepcopy(ctx),
        end=end,
        days=days,
        months=months,
        staff={d: deepcopy(ctx.staff[d]) for d in days},
        demands={d: deepcopy(ctx.demands[d]) for d in days},
        standard_work={m: deepcopy(ctx.standard_work[m]) for m in months},
        holidays={d: v for d, v in ctx.holidays.items() if d in days},
        requests=[deepcopy(r) for r in ctx.requests if r["day"] in days],
        overtime_entries=[
            deepcopy(r) for r in ctx.overtime_entries if r["day"] in days
        ],
    )


def run_annual(
    ctx,
    *,
    month_time_limit=240,
    stage_time_limit=20,
    workers=4,
    on_stage=None,
    on_month=None,
    monthly_shift_relief=1,
    order=None,
    work_band=1,
    night_band=0,
    year_work_band=1,
    year_night_band=1,
):
    """Produce annual_seed.json content. Every month must complete and validate."""
    y = date.fromisoformat(ctx.start).year
    months = [f"{y}-{m:02d}" for m in range(1, 13)]
    if (
        ctx.start != f"{y}-01-01"
        or ctx.end != f"{y}-12-31"
        or sorted(ctx.months) != months
    ):
        raise ValueError("ANNUAL requires one complete calendar year")
    if (
        ctx.reference
        or ctx.reference_versions
        or any(
            c.get("v1_approved_at")
            or any(c.get(k) is not None for k in ("v0_id", "v1_id", "v2_id"))
            for c in ctx.months.values()
        )
    ):
        raise ValueError("ANNUAL cannot replace an existing or approved schedule")
    selected = tuple(ANNUAL_ORDER if order is None else order)
    from autoshift.solver.objective_registry import validate_public_order

    validate_public_order(selected)
    ctx = activate_admin_policy(ctx, ctx.start)
    targets = annual_targets(ctx, monthly_shift_relief)
    prepare(ctx)
    started = monotonic()
    schedule, resources, reports = {}, {}, {}

    def result(status, message, failed_month=None, failed_report=None):
        return dict(
            version="8.5",
            context=ctx.to_dict(),
            status=status,
            message=message,
            year=y,
            failed_month=failed_month,
            failed_report=failed_report,
            completed_months=list(reports),
            monthly_reports=reports,
            schedule=schedule if status == "SEED_READY" else None,
            partial_schedule=None if status == "SEED_READY" else schedule,
            resources=resources,
            order=list(selected),
            database_written=False,
            planning={
                "policy": "EXPLICIT_MONTHLY_BASIC_RELIEF",
                "monthly_shift_relief": monthly_shift_relief,
                "targets": targets,
                "standard_work_unchanged": True,
                "forecast_only": True,
            },
            elapsed_seconds=monotonic() - started,
        )

    for block in event_blocks(ctx):
        local = block_context(ctx, block, schedule)
        prefix = prefix_context(ctx, local.end)
        label = "+".join(block)
        if on_month:
            on_month(label, "START", None)
        try:
            monthly = run_fresh(
                local,
                time_limit=month_time_limit,
                stage_time_limit=stage_time_limit,
                workers=workers,
                order=selected,
                planning_targets={m: targets[m] for m in block},
                full_ctx=prefix,
                history=schedule,
                allow_event_block=len(block) > 1,
                work_band=work_band,
                night_band=night_band,
                year_work_band=year_work_band,
                year_night_band=year_night_band,
                on_stage=(lambda row: on_stage(label, "MAIN", row))
                if on_stage
                else None,
            )
        except (ValueError, RuntimeError) as exc:
            return result("MONTH_FAILED", str(exc), label)
        if monthly.get("schedule") is None or monthly["status"] not in (
            "FEASIBLE",
            "OPTIMAL",
        ):
            return result("MONTH_FAILED", monthly["message"], label, monthly)
        if tuple(monthly["completed_stages"]) != expand_order(selected):
            return result(
                "MONTH_INCOMPLETE",
                "Increase monthly time budget; a stage did not complete",
                label,
                monthly,
            )
        schedule.update(monthly["schedule"])
        resources.update(monthly["resources"])
        for m in block:
            reports[m] = dict(
                order=list(selected),
                stages=monthly["stages"],
                block=block,
                elapsed_seconds=monthly["elapsed_seconds"],
                schedule={
                    d: row for d, row in monthly["schedule"].items() if d[:7] == m
                },
            )
        if on_month:
            on_month(label, "DONE", monthly)
    check = validate(ctx, schedule)
    if not check.valid:
        return result("VALIDATION_FAILED", str(check.to_dict()))
    out = result(
        "SEED_READY", "Validated complete annual seed; no approval or database write"
    )
    out.update(
        validation=check.to_dict(),
        metrics=calculate_metrics(ctx, schedule, planning_targets=targets),
    )
    return out
