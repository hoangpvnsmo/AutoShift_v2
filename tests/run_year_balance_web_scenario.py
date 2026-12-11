"""Exercise apply-REPLAN -> real web worker -> apply-YEAR BALANCE in an isolated DB."""

import argparse
from pathlib import Path
import sys
from time import monotonic, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autoshift.reporting.audit import audit_schedule
from autoshift.snapshots import load_snapshot, save_snapshot
from autoshift_web.catalog import Catalog
from autoshift_web.config import defaults
from autoshift_web.jobs import Jobs
from autoshift_web.service import Service
from autoshift_web.store import Store, decode, encode, now


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--replan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    ctx, source = load_snapshot(args.source)
    added_ctx, added = load_snapshot(args.replan)
    store = Store(args.output / "web_test.sqlite3")
    assert not store.path.exists(), "Choose a fresh output directory"
    store.initialize()
    service = Service(store)
    with store.connection(write=True) as conn:
        conn.execute(
            "INSERT INTO years(year,context_json,demo) VALUES(2027,?,1)",
            (encode(ctx.to_dict()),),
        )
        base = store.save_year(conn, 2027, source, "validation", "annual", "Source")
        conn.execute(
            "UPDATE years SET base_revision_id=?,current_revision_id=? WHERE year=2027",
            (base, base),
        )
    event = dict(
        employee_id=22,
        name=added_ctx.employees[22],
        role="SHIFT",
        leader=False,
        can_night=True,
        can_morning=True,
        can_afternoon=True,
    )
    Catalog(service).change_person(2027, "2027-07-01", event, "validation")
    with store.connection(write=True) as conn:
        generation = store.year(conn, 2027)["generation"]
        rid = store.save_year(
            conn, 2027, added, "validation", "replan", "Checked REPLAN", base
        )
        jid = conn.execute(
            "INSERT INTO jobs(workflow,year,status,actor,created_at,request_json,source_generation,result_id,result_context_patch) "
            "VALUES('replan',2027,'succeeded','validation',?,'{}',?,?,?)",
            (now(), generation, rid, encode(added_ctx.to_dict())),
        ).lastrowid
    service.apply_year(jid, "validation")
    with store.connection(write=True) as conn:
        assert (
            conn.execute("SELECT state FROM personnel_changes").fetchone()[0]
            == "applied"
        )
        assert store.compose(conn, 2027)[2] == added
        config = defaults("year_balance")
        # Also exercise the supported extra mix goals used by the user's web config.
        config["order"].extend(["MIX_YEAR", "MIX_MONTH"])
        config["parameters"].update(
            time_limit=240, stage_seconds=10, seed_seconds=20, workers=2
        )
        conn.execute(
            "INSERT INTO settings(workflow,payload_json) VALUES('year_balance',?)",
            (encode(config),),
        )
    jobs = Jobs(store)
    balance_id = jobs.submit(
        "year_balance", 2027, None, {"start_month": 10}, "validation"
    )
    started = monotonic()
    while monotonic() - started < 360:
        jobs.reap()
        with store.connection() as conn:
            job = store.one(conn, "SELECT * FROM jobs WHERE id=?", (balance_id,))
        if job["status"] not in ("queued", "running"):
            break
        sleep(1)
    assert job["status"] == "succeeded", job["log"]
    assert not job["applied"]
    with store.connection() as conn:
        assert store.compose(conn, 2027)[2] == added, "Worker must not auto-apply"
    service.apply_year(balance_id, "validation")
    with store.connection() as conn:
        year, _, schedule = store.compose(conn, 2027)
        final_ctx = service.context(conn, 2027)
        assert year["base_revision_id"] == base
        assert final_ctx.to_dict()["staff"] == added_ctx.to_dict()["staff"]
        assert all(schedule[d] == added[d] for d in schedule if d < "2027-10-01")
        audit = audit_schedule(
            final_ctx, schedule, before=added, editable_from="2027-10-01"
        )
        assert audit["validation"]["valid"]
    save_snapshot(
        dict(
            status="PASS",
            job_id=balance_id,
            report=decode(job["report_json"]),
            replan_applied=True,
            balance_applied=True,
            history_unchanged=True,
            audit=audit,
            log=job["log"],
        ),
        args.output / "web_audit.json",
    )
    print("WEB_FLOW_PASS", args.output.resolve(), flush=True)


if __name__ == "__main__":
    main()
