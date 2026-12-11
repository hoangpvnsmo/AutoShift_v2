"""CLI worker: python -m autoshift_web.worker WEB_DATABASE JOB_ID.

Calls the existing pure-Python workflows; never imports FastAPI or the frontend.
"""

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from datetime import date, datetime
import sys
import traceback

from autoshift.rules import validate
from autoshift.snapshots import restore_context, add_external_tasks
from .store import Store, encode, decode, now
from .service import Service, Conflict


class JobLog:
    def __init__(self, store, jid):
        self.store, self.jid, self.buffer = store, jid, ""

    def write(self, value):
        self.buffer += str(value)
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            if line.strip():
                self.append(line)
        return len(value)

    def flush(self):
        if self.buffer:
            self.append(self.buffer)
            self.buffer = ""

    def append(self, value):
        line = value if isinstance(value, str) else encode(value)
        with self.store.connection(write=True) as conn:
            conn.execute(
                "UPDATE jobs SET log=substr(log || ?, -200000) WHERE id=? AND status='running'",
                (f"{now()[11:19]}  {line}\n", self.jid),
            )


def execute(store, jid):
    service = Service(store)
    log = JobLog(store, jid)
    try:
        with store.connection(write=True) as conn:
            job = store.one(conn, "SELECT * FROM jobs WHERE id=?", (jid,))
            if not job or job["status"] != "queued":
                return
            conn.execute("UPDATE jobs SET status='running' WHERE id=?", (jid,))
            year, mapping, reference = store.compose(conn, job["year"])
            if year["generation"] != job["source_generation"]:
                raise Conflict("Nguồn đã thay đổi trước khi worker bắt đầu.")
            ctx = service.repair_context(conn, job["year"], reference)
            original = service.context(conn, job["year"]).to_dict()
            request = decode(job["request_json"])
            params = request["config"]["parameters"]
            params["order"] = request["config"]["order"]
            options = request["options"]
            changes = (
                store.all(
                    conn,
                    "SELECT day,employee_id,code FROM registrations WHERE month=?",
                    (job["month"],),
                )
                if job["month"]
                else []
            )
            personnel = store.all(
                conn,
                "SELECT * FROM personnel_changes WHERE year=? AND state='pending'",
                (job["year"],),
            )
        workflow = job["workflow"]
        log.append(
            f"{workflow.upper()} · nguồn năm #{year['current_revision_id']} · dữ liệu thế hệ {job['source_generation']}"
        )
        with redirect_stdout(log), redirect_stderr(log):
            if workflow == "annual":
                from autoshift.workflows.annual import run_annual

                ctx.reference, ctx.reference_versions = {}, {}
                result = run_annual(
                    ctx,
                    on_stage=lambda *a: log.append(list(a)),
                    on_month=lambda *a: log.append([str(v) for v in a[:2]]),
                    **params,
                )
            elif workflow in ("repair", "tet_repair"):
                from autoshift.workflows.repair import run_repair, run_tet_repair

                ctx.reference, ctx.reference_versions = {}, {}
                params.update(
                    month=job["month"],
                    changes=changes,
                    as_of=options["as_of"],
                    log=log.append,
                )
                if workflow == "tet_repair":
                    params["core_days"] = options["core_days"]
                result = (run_tet_repair if workflow == "tet_repair" else run_repair)(
                    ctx, reference, **params
                )
            elif workflow == "year_balance":
                from autoshift.workflows.year_balance import run_balance

                if personnel:
                    raise ValueError(
                        "Có thay đổi nhân sự đang chờ. Chạy REPLAN và áp dụng phương án trước khi cân bằng năm."
                    )
                result = run_balance(
                    ctx,
                    reference,
                    start_month=options["start_month"],
                    log=log.append,
                    **params,
                )
            elif workflow == "replan":
                from autoshift.workflows.replan import run_replan

                selected = [
                    p
                    for p in personnel
                    if p["effective_from"] >= options["effective_from"]
                ]
                if len(selected) != len(personnel):
                    raise ValueError(
                        "Có thay đổi nhân sự trước ngày hiệu lực đã chọn. Chọn ngày Replan sớm hơn hoặc hủy thay đổi đó."
                    )
                # New ADMIN personnel use the same core role-transition path:
                # represent them as inactive in the original context first.
                for change in selected:
                    event = decode(change["payload_json"])
                    i = event["employee_id"]
                    if i not in ctx.employees and event["role"] == "ADMIN":
                        ctx.employees[i] = event["name"]
                        for day in ctx.days:
                            ctx.staff[day][i] = {
                                "employee_id": i,
                                "role": "INACTIVE",
                                "leader": False,
                                "can_night": False,
                                "can_morning": False,
                                "can_afternoon": False,
                                "admin_support": False,
                                "admin_holiday_support": False,
                                "starts_on": event["effective_from"],
                                "ends_before": None,
                            }
                result = run_replan(
                    ctx,
                    reference,
                    effective_from=options["effective_from"],
                    changes=[decode(p["payload_json"]) for p in selected],
                    log=log.append,
                    **params,
                )
            else:
                raise ValueError("Unknown workflow")
        log.flush()
        if not result.get("schedule") or not result.get("validation", {}).get("valid"):
            raise ValueError(
                f"Chưa có lịch đầy đủ hợp lệ: {result.get('status')} · {result.get('message', '')}"
            )
        output = result["schedule"]
        next_ctx = restore_context(result["context"]) if result.get("context") else ctx
        checked = validate(next_ctx, output)
        if not checked.valid:
            raise ValueError(
                "Kiểm định độc lập từ chối kết quả: " + encode(checked.to_dict())
            )
        if set(output) != set(next_ctx.days):
            raise ValueError("Không lưu lịch thiếu ngày.")
        patch = {k: v for k, v in next_ctx.to_dict().items() if v != original.get(k)}
        differences = (
            sum(
                output[d].get(i) != reference.get(d, {}).get(i)
                for d in output
                for i in set(output[d]) | set(reference.get(d, {}))
            )
            if reference
            else 0
        )
        report = {
            "validation": checked.to_dict(),
            "solver_status": result["status"],
            "changed_cells": differences,
            "changed_months": sorted(
                {d[:7] for d in output if output[d] != reference.get(d)}
            ),
            "message": result.get("message", ""),
            "objective_order": params["order"],
        }
        with store.connection(write=True) as conn:
            current = store.one(conn, "SELECT * FROM jobs WHERE id=?", (jid,))
            if current["status"] != "running":
                return
            if store.year(conn, job["year"])["generation"] != job["source_generation"]:
                raise Conflict(
                    "Dữ liệu đã thay đổi trong lúc giải. Kết quả không được lưu đè; chạy lại."
                )
            if workflow in ("repair", "tet_repair"):
                state = store.state(conn, job["month"])
                if state["request_generation"] != job["request_generation"]:
                    raise Conflict("Đăng ký thay đổi trong lúc repair. Hãy chạy lại.")
                rid = store.save_month(conn, job["month"], output, job["actor"])
                conn.execute(
                    "INSERT OR IGNORE INTO month_states(month) VALUES(?)",
                    (job["month"],),
                )
                conn.execute(
                    "UPDATE month_states SET draft_id=?,draft_source_id=?,draft_job_id=? WHERE month=?",
                    (rid, mapping[job["month"]], jid, job["month"]),
                )
            else:
                rid = store.save_year(
                    conn,
                    job["year"],
                    output,
                    job["actor"],
                    workflow,
                    f"{workflow.upper()} · {now()[:16]}",
                    year["current_revision_id"],
                )
            conn.execute(
                "UPDATE jobs SET status='succeeded',finished_at=?,result_id=?,result_context_patch=?,"
                "report_json=?,request_json='{}' WHERE id=?",
                (now(), rid, encode(patch), encode(report), jid),
            )
            store.event(
                conn,
                job["actor"],
                "Chạy hoàn tất",
                job["month"],
                f"{workflow} · #{jid} · {differences} ô đổi",
            )
        log.append("Hoàn tất; kết quả chưa tự công bố hoặc áp dụng.")
    except BaseException as exc:
        try:
            log.flush()
            with store.connection(write=True) as conn:
                conn.execute(
                    "UPDATE jobs SET status='failed',finished_at=?,request_json='{}',log=log || ? "
                    "WHERE id=? AND status IN ('queued','running')",
                    (now(), f"\nLỖI: {exc}\n", jid),
                )
        except Exception:
            pass


if __name__ == "__main__":
    execute(Store(sys.argv[1]), int(sys.argv[2]))
