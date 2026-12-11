"""Reproduce the 8.5 synthetic 2027 validation; never touches a production database.

python tests/run_scenarios.py
python tests/run_scenarios.py --source path/to/annual_seed.json --workers 4
"""

from pathlib import Path
from datetime import datetime, timezone, timedelta
from tempfile import mkdtemp
import argparse
import sys
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from autoshift.fixtures import demo_context
from autoshift.snapshots import (
    load_snapshot,
    save_snapshot,
    restore_context,
    add_external_tasks,
)
from autoshift.workflows.annual import run_annual
from autoshift.workflows.year_balance import run_balance
from autoshift.workflows.replan import run_replan
from autoshift.workflows.repair import run_repair, run_tet_repair
from autoshift.reporting.audit import audit_schedule
from autoshift.reporting.html import export_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "validation",
    )
    parser.add_argument("--stage-seconds", type=float, default=22)
    parser.add_argument("--replan-stage-seconds", type=float, default=25)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    folder = Path(
        mkdtemp(
            prefix=datetime.now(timezone(timedelta(hours=7))).strftime("%Y%m%d_%H%M%S")
            + "_",
            dir=args.output,
        )
    )
    summary = {}

    def publish(name, result, before=None):
        out = folder / name
        out.mkdir(exist_ok=True)
        if result.get("schedule") is None:
            save_snapshot(result, out / "failure.json")
            raise RuntimeError(name + ": no complete validated candidate")
        ctx = restore_context(result["context"])
        audit = audit_schedule(
            ctx,
            result["schedule"],
            before=before,
            editable_from=result.get("effective_from")
            or ("2027-07-01" if name == "year_balance" else None),
            month=result.get("month"),
            tet_core_days=result.get("tet_core_days", ()),
        )
        if not audit["validation"]["valid"]:
            raise ValueError("Final audit failed: " + name)
        result.update(workflow=name.upper(), audit=audit)
        save_snapshot(
            result, out / ("annual_seed.json" if name == "annual" else name + ".json")
        )
        export_report(
            ctx, result, out / (name + ".html"), before=before, title=name.upper()
        )
        summary[name] = {
            "status": result["status"],
            "seconds": result["elapsed_seconds"],
            "changed_cells": audit["changed_cells"],
            "affected_people": audit["affected_people"],
            "holiday_changed_cells": audit["holiday_changed_cells"],
            "scores": result.get("result", {}).get("scores", {}),
        }
        save_snapshot(summary, folder / "summary.json")
        print("COMPLETE", name, result["status"], "OUTPUT", out, flush=True)
        return ctx, result["schedule"]

    if args.source:
        raw = json.loads(args.source.read_text(encoding="utf-8"))
        if raw.get("status") != "SEED_READY":
            raise ValueError(
                "This scenario suite requires an original annual_seed.json"
            )
        ctx, annual = load_snapshot(args.source, year=2027, expected_shift=13)
    else:
        ctx = demo_context(holidays=True, shift_count=13)
        result = run_annual(
            ctx,
            month_time_limit=max(300, 12 * args.stage_seconds),
            stage_time_limit=args.stage_seconds,
            workers=args.workers,
            on_month=lambda m, p, r: print(m, p, flush=True),
        )
        ctx, annual = publish("annual", result)
    tasks = [
        {
            "key": f"validation-job-{i}",
            "employee_id": i,
            "day": "2027-06-30",
            "hours": h,
        }
        for i, h in {1: 120, 3: 60, 5: 80, 7: 50, 9: 83}.items()
    ]
    with_tasks = add_external_tasks(ctx, tasks)
    balanced = run_balance(
        with_tasks,
        annual,
        start_month=7,
        stage_seconds=args.stage_seconds,
        time_limit=max(500, 18 * args.stage_seconds),
        seed_seconds=60,
        allow_shift_reassignment=True,
        workers=args.workers,
    )
    bctx, broster = publish("year_balance", balanced, annual)
    new = [
        {
            "employee_id": 22,
            "name": "New",
            "role": "SHIFT",
            "leader": False,
            "can_night": True,
            "can_morning": True,
            "can_afternoon": True,
        }
    ]
    common = dict(
        effective_from="2027-07-01",
        stage_seconds=args.replan_stage_seconds,
        hard_seconds=60,
        warm_start_seconds=90,
        ot_seed_seconds=45,
        time_limit=max(600, 22 * args.replan_stage_seconds),
        workers=args.workers,
    )
    added = run_replan(bctx, broster, changes=new, **common)
    actx, aroster = publish("replan_add", added, broster)
    transferred = run_replan(
        bctx,
        broster,
        changes=[
            {
                "employee_id": 13,
                "role": "ADMIN",
                "leader": False,
                "admin_support": True,
                "admin_holiday_support": True,
            }
        ],
        **common,
    )
    publish("replan_transfer", transferred, broster)
    changes = []
    for i, code in ((7, "DT"), (8, "CT"), (9, "BKD")):
        day = next(
            d
            for d in actx.days
            if d[:7] == "2027-08"
            and aroster[d][i] in ("1", "2", "3")
            and not any(e["day"] == d for e in changes)
        )
        changes.append({"day": day, "employee_id": i, "code": code})
    repaired = run_repair(
        actx,
        aroster,
        month="2027-08",
        changes=changes,
        as_of="2027-07-20T09:00:00+07:00",
        time_limit=180,
        stage_seconds=15,
        hard_seconds=40,
        workers=args.workers,
    )
    publish("repair", repaired, aroster)
    tet = run_tet_repair(
        ctx,
        annual,
        month="2027-02",
        core_days=["2027-02-04", "2027-02-05", "2027-02-06", "2027-02-07"],
        as_of="2027-01-20T09:00:00+07:00",
        time_limit=300,
        stage_seconds=25,
        workers=args.workers,
    )
    publish("tet_repair", tet, annual)
    print("ALL SCENARIOS COMPLETED", folder, flush=True)


if __name__ == "__main__":
    main()
