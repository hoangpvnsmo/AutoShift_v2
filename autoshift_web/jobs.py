"""One solver subprocess at a time; API stays responsive and jobs are durable."""

from pathlib import Path
import os
import subprocess
import sys
from .store import ROOT, encode, now
from .config import WORKFLOWS, defaults
from .service import Conflict


class Jobs:
    def __init__(self, store):
        self.store = store
        self.processes = {}

    def submit(self, workflow, year, month, options, actor):
        if workflow not in WORKFLOWS:
            raise ValueError("Chức năng không được hỗ trợ.")
        with self.store.connection(write=True) as conn:
            data = self.store.year(conn, year)
            if conn.execute(
                "SELECT 1 FROM jobs WHERE status IN ('queued','running') LIMIT 1"
            ).fetchone():
                raise Conflict(
                    "Đang có một tác vụ chạy. Chờ hoàn tất hoặc dừng trước khi chạy tiếp."
                )
            state = self.store.state(conn, month) if month else None
            if workflow in ("repair", "tet_repair"):
                if not month or month[:4] != str(year):
                    raise ValueError("Chọn tháng cần repair.")
                if state["repair_status"] == "approved":
                    raise Conflict("Mở lại tháng đã chốt trước khi chạy repair.")
            if workflow != "annual" and not data["current_revision_id"]:
                raise ValueError("Cần có kế hoạch năm trước khi chạy chức năng này.")
            if (
                workflow == "year_balance"
                and conn.execute(
                    "SELECT 1 FROM personnel_changes WHERE year=? AND state='pending' LIMIT 1",
                    (year,),
                ).fetchone()
            ):
                raise Conflict(
                    "Có thay đổi nhân sự đang chờ. Chạy REPLAN và áp dụng phương án trước khi cân bằng năm."
                )
            from .store import decode

            config = self.store.one(
                conn, "SELECT payload_json FROM settings WHERE workflow=?", (workflow,)
            )
            config = decode(config["payload_json"]) if config else defaults(workflow)
            payload = {"config": config, "options": options}
            _, source_months, _ = self.store.compose(conn, year)
            jid = conn.execute(
                "INSERT INTO jobs(workflow,year,month,status,actor,created_at,request_json,"
                "source_generation,request_generation) VALUES(?,?,?,'queued',?,?,?,?,?)",
                (
                    workflow,
                    year,
                    month,
                    actor,
                    now(),
                    encode(payload),
                    data["generation"],
                    state["request_generation"] if state else 0,
                ),
            ).lastrowid
            conn.execute(
                "UPDATE jobs SET source_months_json=? WHERE id=?",
                (encode(source_months), jid),
            )
        try:
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "autoshift_web.worker",
                    str(self.store.path),
                    str(jid),
                ],
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            self.processes[jid] = process
            with self.store.connection(write=True) as conn:
                conn.execute("UPDATE jobs SET pid=? WHERE id=?", (process.pid, jid))
        except Exception as exc:
            with self.store.connection(write=True) as conn:
                conn.execute(
                    "UPDATE jobs SET status='failed',finished_at=?,log=? WHERE id=?",
                    (now(), str(exc), jid),
                )
            raise
        return jid

    def reap(self):
        for jid, process in list(self.processes.items()):
            if process.poll() is not None:
                with self.store.connection(write=True) as conn:
                    conn.execute(
                        "UPDATE jobs SET status='interrupted',finished_at=?,"
                        "log=log || ? WHERE id=? AND status IN ('queued','running')",
                        (now(), "\nTiến trình kết thúc trước khi lưu kết quả.", jid),
                    )
                del self.processes[jid]

    def cancel(self, jid, actor):
        with self.store.connection(write=True) as conn:
            row = self.store.one(conn, "SELECT * FROM jobs WHERE id=?", (jid,))
            if not row or row["status"] not in ("queued", "running"):
                raise ValueError("Tác vụ không còn chạy.")
            conn.execute(
                "UPDATE jobs SET status='cancelled',finished_at=?,request_json='{}' WHERE id=?",
                (now(), jid),
            )
            self.store.event(conn, actor, "Dừng tác vụ", row["month"], f"#{jid}")
        process = self.processes.pop(jid, None)
        if process and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)

    def shutdown(self):
        for jid in list(self.processes):
            try:
                self.cancel(jid, "system")
            except ValueError:
                pass
