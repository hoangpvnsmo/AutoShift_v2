"""Explicit synthetic annual fixture, isolated from production input loading."""

from contextlib import closing
from copy import deepcopy
from autoshift.storage.database import connect, initialize
from autoshift.storage.demo import seed_demo, seed_holidays_2027
from autoshift.storage.repository import Repository
from autoshift.context import build_context
from autoshift.rules.demo import example


def demo_context(*, holidays=False, shift_count=16):
    with closing(connect(":memory:")) as conn:
        initialize(conn)
        seed_demo(conn)
        if not 9 <= shift_count <= 16:
            raise ValueError("Demo SHIFT count must be 9..16")
        conn.execute(
            "DELETE FROM staff_periods WHERE employee_id>? AND employee_id<=16",
            (shift_count,),
        )
        if holidays:
            seed_holidays_2027(conn)
        repo = Repository(conn)
        repo.add_request(10, "2027-03-20", "PREFER", "OFF", weight=2, status="APPROVED")
        ctx = build_context(repo, "2027-01-01", "2027-12-31")
    short, _ = example()
    hours = short.months["2027-03"]["rules"]["shift_hours"]
    for cfg in ctx.months.values():
        cfg["rules"]["shift_hours"] = deepcopy(hours)
    # Explicit fictitious December history. Staff in seed_demo formally starts Jan 1;
    # extend only the in-memory fixture, never write fabricated history to SQLite.
    ctx.boundary_months["2026-12"] = deepcopy(ctx.months["2027-01"])
    ctx.boundary_months["2026-12"]["month"] = "2026-12"
    prior = deepcopy(ctx.staff[ctx.start])
    for d in ctx.boundary:
        if d < ctx.start:
            ctx.boundary_staff[d] = deepcopy(prior)
            for p in ctx.boundary_staff[d].values():
                p["starts_on"] = "2026-12-01"
            ctx.boundary[d] = {i: "OFF" for i in prior}
            ctx.boundary_sources[d] = "SEED"
    # Last day of December has nine workers, so R2 can be satisfied on Jan 1.
    ctx.boundary["2026-12-31"] = {
        i: c for i, c in short.boundary["2027-02-28"].items() if i in prior
    }
    ctx.warnings = [
        "Synthetic shift hours and December history; not production.",
        "User-configured holiday groups; illustrative quotas."
        if holidays
        else "No holidays configured; illustrative quotas.",
        "January 2028 absent; recheck when next year is created.",
    ]
    return ctx
