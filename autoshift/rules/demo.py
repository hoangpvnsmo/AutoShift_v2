"""Small synthetic test roster, not a production schedule or a solver."""

from contextlib import closing
from copy import deepcopy
from autoshift.context import build_context
from autoshift.storage.database import connect, initialize
from autoshift.storage.demo import seed_demo
from autoshift.storage.repository import Repository
from .validator import validate


def example():
    with closing(connect(":memory:")) as conn:
        initialize(conn)
        seed_demo(conn)
        ctx = build_context(Repository(conn), "2027-03-01", "2027-03-02")
    # Synthetic 8-hour shifts; explicitly NOT the real shift times of the department.
    hours = {
        "1": {
            "start": "00:00",
            "end": "08:00",
            "start_day_offset": 0,
            "end_day_offset": 0,
        },
        "2": {
            "start": "08:00",
            "end": "16:00",
            "start_day_offset": 0,
            "end_day_offset": 0,
        },
        "3": {
            "start": "16:00",
            "end": "00:00",
            "start_day_offset": 0,
            "end_day_offset": 1,
        },
    }
    for cfg in [*ctx.months.values(), *ctx.boundary_months.values()]:
        if cfg is not None:
            cfg["rules"]["shift_hours"] = deepcopy(hours)
    roster = {i: "OFF" for i in ctx.employees}
    for code, ids in [("1", (1, 7, 8)), ("2", (2, 9, 10)), ("3", (3, 11, 12))]:
        roster.update({i: code for i in ids})
    for d in ctx.boundary:
        if d < ctx.start:
            ctx.boundary[d] = {i: "OFF" for i in ctx.employees}
            ctx.boundary_sources[d] = "SEED"
    ctx.boundary["2027-02-28"] = roster.copy()
    schedule = {d: roster.copy() for d in ctx.days}
    return ctx, schedule


def run_demo():
    ctx, schedule = example()
    cases = [("Valid synthetic roster", ctx, schedule, None)]
    wrong = deepcopy(schedule)
    wrong["2027-03-02"][1] = "OFF"
    wrong["2027-03-02"][13] = "1"
    cases.append(("No qualified night leader", ctx, wrong, "R1"))
    wrong = deepcopy(schedule)
    wrong["2027-03-02"][11] = "1"
    cases.append(("Afternoon to night", ctx, wrong, "R4"))
    missing = deepcopy(ctx)
    missing.boundary["2027-02-28"] = {}
    missing.boundary_sources["2027-02-28"] = "MISSING"
    cases.append(("Missing history", missing, schedule, "BOUNDARY"))
    print("\n--- Independent Validator (synthetic examples) ---")
    for title, c, s, expected in cases:
        report = validate(c, s)
        print(f"{title}: {report.status}")
        for item in report.errors + report.blockers:
            print(
                f"  {item.rule} | {item.day or '-'} | ID {item.employee_id or '-'} | shift {item.shift or '-'} | {item.message}"
            )
        if expected is None:
            assert report.valid
        else:
            assert expected in {i.rule for i in report.errors + report.blockers}
            assert not report.valid
    return validate(ctx, schedule)
