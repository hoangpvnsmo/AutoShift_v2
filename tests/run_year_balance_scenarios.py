"""Audit YEAR BALANCE after REPLAN on a real annual snapshot; isolated output only.

python tests/run_year_balance_scenarios.py --source path/to/annual_seed.json
Use --resume to continue saved cases in the same output directory.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autoshift.metrics.balance_work import SHIFT_MINUTES
from autoshift.reporting.audit import audit_schedule
from autoshift.reporting.html import export_report
from autoshift.rules import validate
from autoshift.snapshots import load_snapshot, restore_context, save_snapshot
from autoshift.workflows.replan import run_replan
from autoshift.workflows.objective_policy import expand_order
from autoshift.workflows.year_balance import run_balance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--stage-seconds", type=float, default=15)
    parser.add_argument("--time-limit", type=float, default=360)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    ctx, source = load_snapshot(args.source)
    source_hash = sha256(args.source.read_bytes()).hexdigest()
    summary = {}

    def run(name, cut, before, solve):
        path = args.output / f"{name}.json"
        if args.resume and path.exists():
            result = json.loads(path.read_text(encoding="utf-8"))
            result["schedule"] = {
                d: {int(i): c for i, c in row.items()}
                for d, row in result["schedule"].items()
            }
            if "plan" in result:
                result["plan"]["active_months"] = {
                    int(i): months
                    for i, months in result["plan"]["active_months"].items()
                }
                report = result["result"]["forecast"]
                report["people"] = {int(i): p for i, p in report["people"].items()}
                report["ledger"] = {
                    m: {int(i): p for i, p in people.items()}
                    for m, people in report["ledger"].items()
                }
        else:
            print("START", name, flush=True)
            result = solve()
            if not result.get("schedule"):
                save_snapshot(result, path)
                raise AssertionError(
                    f"{name}: no validated schedule: {result.get('status')}"
                )
        current = restore_context(result["context"])
        roster = result["schedule"]
        assert validate(current, roster).valid
        assert all(roster[d] == before[d] for d in current.days if d < cut)
        audit = audit_schedule(current, roster, before=before, editable_from=cut)
        assert audit["validation"]["valid"]
        if "plan" in result:
            plan = result["plan"]
            order = expand_order(result["order"])
            assert tuple(result["result"]["scores"][n] for n in order) <= tuple(
                result["baseline"]["scores"][n] for n in order
            ), "Balance must preserve or improve the configured priority vector"
            for row in audit["annual"]:
                i = row["employee_id"]
                person = result["result"]["forecast"]["people"].get(i)
                if person is None:
                    continue
                assert person["annual_q_minutes"] == round(row["q"] * 480)
                assert person["annual_standard_minutes"] == row["standard"] * 480
                assert set(plan["active_months"][i]) == {
                    r["month"] for r in audit["monthly"] if r["employee_id"] == i
                }
            assert result["annual_ot_gate"]["status"] == "PASS"
            for m, people in result["result"]["forecast"]["ledger"].items():
                for i, ledger in people.items():
                    earned = sum(
                        SHIFT_MINUTES.get(roster[d].get(i), 0)
                        for d in current.days
                        if d[:7] == m
                        and current.staff[d].get(i, {}).get("role") == "SHIFT"
                    )
                    earned += sum(
                        e["minutes"]
                        for e in current.overtime_entries
                        if e["day"][:7] == m
                        and e["employee_id"] == i
                        and e.get("status", "CONFIRMED") == "CONFIRMED"
                        and current.staff[e["day"]].get(i, {}).get("role") == "SHIFT"
                    )
                    assert ledger["earned_forecast"] == earned
                    assert ledger["allocated_plan"] <= ledger["opening"]
                    assert (
                        ledger["closing"]
                        == ledger["opening"] + earned - ledger["allocated_plan"]
                    )
        result["audit"] = audit
        save_snapshot(result, path)
        export_report(
            current, result, path.with_suffix(".html"), before=before, title=name
        )
        summary[name] = dict(
            status=result["status"],
            seconds=result["elapsed_seconds"],
            changed_cells=audit["changed_cells"],
            scores=result["result"]["scores"],
            new_people=[r for r in audit["annual"] if r["employee_id"] in (22, 23)],
            history_unchanged=True,
            validation="PASS",
        )
        save_snapshot(summary, args.output / "summary.json")
        print(
            "COMPLETE", name, json.dumps(summary[name], ensure_ascii=True), flush=True
        )
        return current, roster

    common = dict(
        workers=args.workers,
        stage_seconds=args.stage_seconds,
        time_limit=args.time_limit,
    )
    balance = dict(**common, allow_shift_reassignment=True, seed_seconds=35)
    new_person = dict(
        employee_id=22,
        name="Validation joiner July",
        role="SHIFT",
        leader=False,
        can_night=True,
        can_morning=True,
        can_afternoon=True,
    )
    added_ctx, added = run(
        "replan_add",
        "2027-07-01",
        source,
        lambda: run_replan(
            ctx,
            source,
            changes=[new_person],
            effective_from="2027-07-01",
            hard_seconds=45,
            warm_start_seconds=75,
            ot_seed_seconds=30,
            **common,
        ),
    )
    balanced_ctx, balanced = run(
        "balance_july",
        "2027-07-01",
        added,
        lambda: run_balance(added_ctx, added, start_month=7, **balance),
    )
    run(
        "balance_october",
        "2027-10-01",
        added,
        lambda: run_balance(added_ctx, added, start_month=10, **balance),
    )
    run(
        "balance_repeat",
        "2027-07-01",
        balanced,
        lambda: run_balance(balanced_ctx, balanced, start_month=7, **balance),
    )
    second = dict(new_person, employee_id=23, name="Validation joiner October")
    two_ctx, two = run(
        "replan_second",
        "2027-10-01",
        added,
        lambda: run_replan(
            added_ctx,
            added,
            changes=[second],
            effective_from="2027-10-01",
            hard_seconds=45,
            warm_start_seconds=60,
            ot_seed_seconds=20,
            **common,
        ),
    )
    run(
        "balance_two_joiners",
        "2027-07-01",
        two,
        lambda: run_balance(two_ctx, two, start_month=7, **balance),
    )
    run(
        "balance_before_join",
        "2027-04-01",
        two,
        lambda: run_balance(two_ctx, two, start_month=4, **balance),
    )
    run(
        "balance_stable",
        "2027-07-01",
        source,
        lambda: run_balance(ctx, source, start_month=7, **balance),
    )
    assert sha256(args.source.read_bytes()).hexdigest() == source_hash
    save_snapshot(
        dict(
            source=str(args.source.resolve()),
            sha256=source_hash,
            source_unchanged=True,
            cases=len(summary),
        ),
        args.output / "source_audit.json",
    )
    print("ALL_CASES_PASS", args.output.resolve(), flush=True)


if __name__ == "__main__":
    main()
