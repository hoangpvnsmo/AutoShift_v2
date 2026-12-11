"""HTTP boundary only. Scheduling decisions live in service/core Python code."""

from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
from urllib.parse import urlparse, quote
import os
import sqlite3
import time

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from .auth import (
    COOKIE,
    create_session,
    password_hash,
    password_matches,
    public_user,
    session_user,
)
from .catalog import Catalog
from .config import (
    WORKFLOWS,
    PARAMETERS,
    LABELS,
    defaults,
    validate_config,
    available_goals,
)
from .export import export_month
from .jobs import Jobs
from .official import OfficialSchedules, MAX_FILE_BYTES
from .service import Service, Conflict
from .store import Store, ROOT, LOCAL_TZ, encode, decode, now


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    username: str = Field(min_length=1, max_length=60, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=1, max_length=256)


class Setup(Credentials):
    name: str = Field(min_length=1, max_length=120)


class Account(Setup):
    role: str
    employee_id: StrictInt | None = None


class Registration(Input):
    day: str
    employee_id: StrictInt
    code: str


class JobInput(Input):
    workflow: str
    year: StrictInt
    month: str | None = None
    start_month: StrictInt | None = None
    effective_from: str | None = None
    simulation_as_of: str | None = None


class Action(Input):
    action: str


class MonthAction(Action):
    expected_job_id: StrictInt | None = None
    expected_version: StrictInt | None = None


class Swap(Input):
    day: str
    first: StrictInt
    second: StrictInt
    expected_version: StrictInt


class Clear(Input):
    confirmation: str


class NewYear(Input):
    year: StrictInt


class Personnel(Input):
    effective_from: str
    employee_id: StrictInt
    name: str = Field(min_length=1, max_length=120)
    role: str
    leader: StrictBool
    can_night: StrictBool
    can_morning: StrictBool
    can_afternoon: StrictBool
    admin_support: StrictBool
    admin_holiday_support: StrictBool


class Holiday(Input):
    day: str
    name: str = Field(min_length=1, max_length=120)


class Calendar(Input):
    holidays: list[Holiday] = Field(max_length=366)
    core_days: list[str] = Field(max_length=366)
    rules: dict


class Task(Input):
    employee_id: StrictInt
    day: str
    minutes: StrictInt = Field(ge=1, le=100000)
    description: str = Field(min_length=1, max_length=1000)


def create_app(database=None, *, bootstrap=True, run_workers=True):
    store = Store(
        database
        or os.getenv("AUTOSHIFT_WEB_DATABASE", ROOT / "data/web/autoshift.sqlite3")
    )
    service, jobs = Service(store), Jobs(store)
    catalog = Catalog(service)
    officials = OfficialSchedules(service)
    attempts = {}

    @asynccontextmanager
    async def lifespan(app):
        store.initialize()
        if bootstrap:
            service.bootstrap()
        with store.connection(write=True) as conn:
            conn.execute(
                "UPDATE jobs SET status='interrupted',finished_at=?,request_json='{}',"
                "log=log || '\nAPI đã khởi động lại; tác vụ cũ không tự chạy lại.' WHERE status IN ('queued','running')",
                (now(),),
            )
        yield
        jobs.shutdown()

    app = FastAPI(title="AutoShift Web v1", version="1.0.0", lifespan=lifespan)
    app.state.store, app.state.service, app.state.jobs = store, service, jobs

    @app.exception_handler(Conflict)
    async def conflict_handler(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def value_handler(request, exc):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(PermissionError)
    async def permission_handler(request, exc):
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity_handler(request, exc):
        return JSONResponse(
            status_code=409,
            content={
                "detail": "Dữ liệu trùng hoặc không còn phù hợp. Tải lại rồi kiểm tra."
            },
        )

    @app.middleware("http")
    async def same_origin(request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc != request.url.netloc:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Yêu cầu phải đến từ cùng ứng dụng."},
                )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def user(request: Request):
        found = session_user(store, request.cookies.get(COOKIE))
        if not found:
            raise HTTPException(401, "Vui lòng đăng nhập.")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if not compare_digest(
                request.headers.get("x-csrf-token", ""), found["csrf"]
            ):
                raise HTTPException(403, "Phiên làm việc thay đổi. Đăng nhập lại.")
        return found

    def admin(current=Depends(user)):
        if current["role"] != "admin":
            raise HTTPException(403, "Chức năng dành cho người quản lý.")
        return current

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": "1.0.0"}

    @app.get("/api/auth/state")
    def auth_state():
        with store.connection() as conn:
            return {
                "setup_required": not bool(
                    conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
                )
            }

    def login_response(conn, row, response):
        token, csrf = create_session(store, conn, row["id"])
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="strict",
            max_age=43200,
            secure=os.getenv("AUTOSHIFT_COOKIE_SECURE") == "1",
        )
        return {"user": public_user(row), "csrf": csrf}

    @app.post("/api/auth/setup")
    def setup(payload: Setup, response: Response):
        hashed = password_hash(payload.password)
        with store.connection(write=True) as conn:
            if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                raise Conflict("Tài khoản quản lý đã được tạo. Hãy đăng nhập.")
            uid = conn.execute(
                "INSERT INTO users(username,name,password_hash,role) VALUES(?,?,?,'admin')",
                (payload.username, payload.name.strip(), hashed),
            ).lastrowid
            row = store.one(conn, "SELECT * FROM users WHERE id=?", (uid,))
            return login_response(conn, row, response)

    @app.post("/api/auth/login")
    def login(payload: Credentials, response: Response, request: Request):
        key = (
            request.client.host if request.client else "local",
            payload.username.lower(),
        )
        recent = [t for t in attempts.get(key, []) if t > time.monotonic() - 300]
        if len(recent) >= 8:
            raise HTTPException(429, "Đăng nhập sai nhiều lần. Thử lại sau 5 phút.")
        with store.connection(write=True) as conn:
            row = store.one(
                conn,
                "SELECT * FROM users WHERE username=? AND active=1",
                (payload.username,),
            )
            if not row or not password_matches(payload.password, row["password_hash"]):
                attempts[key] = recent + [time.monotonic()]
                raise HTTPException(401, "Tên đăng nhập hoặc mật khẩu không đúng.")
            attempts.pop(key, None)
            return login_response(conn, row, response)

    @app.get("/api/auth/me")
    def me(current=Depends(user)):
        return {"user": public_user(current), "csrf": current["csrf"]}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response, current=Depends(user)):
        with store.connection(write=True) as conn:
            conn.execute(
                "DELETE FROM sessions WHERE token_hash=?",
                (sha256(request.cookies[COOKIE].encode()).hexdigest(),),
            )
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.post("/api/accounts")
    def create_account(payload: Account, current=Depends(admin)):
        if payload.role not in ("admin", "employee", "viewer") or (
            payload.role == "employee" and not payload.employee_id
        ):
            raise ValueError("Nhân viên cần liên kết ID nhân sự.")
        with store.connection(write=True) as conn:
            conn.execute(
                "INSERT INTO users(username,name,password_hash,role,employee_id) VALUES(?,?,?,?,?)",
                (
                    payload.username,
                    payload.name.strip(),
                    password_hash(payload.password),
                    payload.role,
                    payload.employee_id,
                ),
            )
            store.event(
                conn, current["username"], "Tạo tài khoản", detail=payload.username
            )
        return {"ok": True}

    @app.get("/api/bootstrap")
    def bootstrap_data(current=Depends(user)):
        with store.connection() as conn:
            years = store.all(conn, "SELECT year,demo FROM years ORDER BY year DESC")
            return {
                "years": years,
                "user": public_user(current),
                "today": now()[:10],
                "version": "1.0.0",
            }

    @app.post("/api/years")
    def new_year(payload: NewYear, current=Depends(admin)):
        service.create_year(payload.year, current["username"])
        return {"ok": True}

    @app.get("/api/years/{year}")
    def year_summary(year: int, current=Depends(user)):
        with store.connection() as conn:
            return service.summary(conn, year)

    @app.get("/api/years/{year}/statistics")
    def year_stats(year: int, view: str = "latest", current=Depends(user)):
        if view not in ("latest", "year"):
            raise ValueError("Chọn loại thống kê hợp lệ.")
        return service.year_statistics(year, view)

    @app.post("/api/years/{year}/clear")
    def clear_year(year: int, payload: Clear, current=Depends(admin)):
        service.clear_year(year, payload.confirmation, current["username"])
        return {"ok": True}

    @app.get("/api/months/{month}")
    def month_data(
        month: str,
        view: str = "latest",
        job_id: int | None = None,
        record_id: int | None = None,
        current=Depends(user),
    ):
        return service.month_view(
            int(month[:4]),
            month,
            view=view,
            job_id=job_id,
            record_id=record_id,
            admin=current["role"] == "admin",
        )

    async def excel_body(request):
        content = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > MAX_FILE_BYTES:
                raise ValueError("File Excel phải có dung lượng tối đa 5 MB.")
        return bytes(content)

    @app.post("/api/months/{month}/official/preview")
    async def preview_official(month: str, request: Request, filename: str, current=Depends(admin)):
        return officials.preview(month, await excel_body(request), filename)

    @app.post("/api/months/{month}/official")
    async def apply_official(
        month: str, request: Request, filename: str, expected_approved_id: int,
        expected_record_id: int | None = None, current=Depends(admin),
    ):
        return officials.apply(
            month, await excel_body(request), filename, current["username"],
            expected_approved_id, expected_record_id,
        )

    @app.get("/api/months/{month}/records")
    def month_records(month: str, current=Depends(user)):
        date.fromisoformat(month + "-01")
        return officials.history(month)

    def original_excel(month, record_id):
        with store.connection() as conn:
            record = store.record(conn, record_id, include_file=True)
        if record["month"] != month or record["kind"] != "official" or not record["file_data"]:
            raise ValueError("Không có file Excel gốc cho bản lịch này.")
        return Response(
            record["file_data"],
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition":
                f'attachment; filename="AutoShift-{month}-official.xlsx"; filename*=UTF-8\'\'{quote(record["filename"], safe="")}'},
        )

    @app.get("/api/months/{month}/records/{record_id}/file")
    def record_file(month: str, record_id: int, current=Depends(user)):
        return original_excel(month, record_id)

    @app.post("/api/months/{month}/registrations")
    def registration(month: str, payload: Registration, current=Depends(user)):
        service.register(month, payload.day, payload.employee_id, payload.code, current)
        return {"ok": True}

    @app.post("/api/months/{month}/action")
    def month_action(month: str, payload: MonthAction, current=Depends(admin)):
        service.publish(
            month,
            payload.action,
            current["username"],
            payload.expected_job_id,
            payload.expected_version,
        )
        return {"ok": True}

    @app.post("/api/months/{month}/swap")
    def month_swap(month: str, payload: Swap, current=Depends(admin)):
        service.swap(
            month,
            payload.first,
            payload.second,
            payload.day,
            current["username"],
            payload.expected_version,
        )
        return {"ok": True}

    @app.get("/api/months/{month}/swap-requests")
    def swap_requests(month: str, current=Depends(user)):
        with store.connection() as conn:
            return store.all(
                conn,
                "SELECT * FROM swap_requests WHERE month=? ORDER BY id DESC",
                (month,),
            )

    @app.post("/api/months/{month}/swap-requests")
    def propose_swap(month: str, payload: Swap, current=Depends(user)):
        service.propose_swap(
            month,
            payload.first,
            payload.second,
            payload.day,
            current,
            payload.expected_version,
        )
        return {"ok": True}

    @app.post("/api/swap-requests/{request_id}/action")
    def decide_swap(request_id: int, payload: Action, current=Depends(admin)):
        with store.connection() as conn:
            proposal = store.one(
                conn,
                "SELECT * FROM swap_requests WHERE id=? AND status='pending'",
                (request_id,),
            )
        if not proposal:
            raise Conflict("Đề nghị không còn chờ xử lý.")
        if payload.action == "approve":
            service.swap(
                proposal["month"],
                proposal["first_employee"],
                proposal["second_employee"],
                proposal["day"],
                current["username"],
                proposal["source_version_id"],
                request_id,
            )
        elif payload.action == "reject":
            with store.connection(write=True) as conn:
                conn.execute(
                    "UPDATE swap_requests SET status='rejected' WHERE id=? AND status='pending'",
                    (request_id,),
                )
                store.event(
                    conn,
                    current["username"],
                    "Từ chối đổi ca",
                    proposal["month"],
                    str(request_id),
                )
        else:
            raise ValueError("Chọn approve hoặc reject.")
        return {"ok": True}

    @app.get("/api/months/{month}/export")
    def export(
        month: str,
        view: str = "latest",
        job_id: int | None = None,
        record_id: int | None = None,
        current=Depends(user),
    ):
        data = service.month_view(
            int(month[:4]),
            month,
            view=view,
            job_id=job_id,
            record_id=record_id,
            admin=current["role"] == "admin",
        )
        if not data["schedule"]:
            raise ValueError("Chưa có lịch để xuất.")
        if data["kind"] == "official":
            return original_excel(month, data["official"]["id"])
        # A read-only snapshot of the preceding day makes the Excel file standalone.
        previous_day = (
            date.fromisoformat(month + "-01") - timedelta(days=1)
        ).isoformat()
        with store.connection() as conn:
            ctx = service.context(conn, int(month[:4]))
            previous = ctx.boundary.get(previous_day, {})
            previous_year = int(previous_day[:4])
            if conn.execute(
                "SELECT 1 FROM years WHERE year=?", (previous_year,)
            ).fetchone():
                _, mapping, _ = store.compose(
                    conn, previous_year, operational=view != "year"
                )
                if job_id and previous_year == int(month[:4]):
                    job = store.one(conn, "SELECT * FROM jobs WHERE id=?", (job_id,))
                    mapping = (
                        decode(job["source_months_json"])
                        if job["workflow"] in ("repair", "tet_repair")
                        else store.month_map(conn, job["result_id"])
                    )
                previous_version = mapping.get(previous_day[:7])
                if previous_version:
                    previous = store.version(conn, previous_version)[1].get(
                        previous_day, {}
                    )
        return Response(
            export_month(data, previous=previous),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="AutoShift-{month}-{data["kind"]}.xlsx"'
            },
        )

    @app.get("/api/years/{year}/personnel")
    def personnel(year: int, month: str | None = None, current=Depends(user)):
        result = catalog.personnel(year, month or f"{year}-01")
        if current["role"] != "admin":
            result["accounts"] = []
        return result

    @app.post("/api/years/{year}/personnel")
    def save_person(year: int, payload: Personnel, current=Depends(admin)):
        data = payload.model_dump()
        effective = data.pop("effective_from")
        data["name"] = data["name"].strip()
        if data["role"] == "INACTIVE":
            for key in (
                "leader",
                "can_night",
                "can_morning",
                "can_afternoon",
                "admin_support",
                "admin_holiday_support",
            ):
                data[key] = False
        if data["role"] != "ADMIN":
            data["admin_support"] = False
        catalog.change_person(year, effective, data, current["username"])
        return {"ok": True}

    @app.delete("/api/personnel-changes/{change_id}")
    def delete_change(change_id: int, current=Depends(admin)):
        catalog.remove_pending(change_id, current["username"])
        return {"ok": True}

    @app.get("/api/config")
    def get_config(current=Depends(admin)):
        with store.connection() as conn:
            result = {}
            for workflow in WORKFLOWS:
                item = store.one(
                    conn,
                    "SELECT payload_json FROM settings WHERE workflow=?",
                    (workflow,),
                )
                result[workflow] = {
                    **(decode(item["payload_json"]) if item else defaults(workflow)),
                    "available": available_goals(workflow),
                    "limits": PARAMETERS[workflow],
                }
            return {"workflows": result, "labels": LABELS}

    @app.put("/api/config/{workflow}")
    def save_config(workflow: str, payload: dict, current=Depends(admin)):
        validated = validate_config(workflow, payload)
        with store.connection(write=True) as conn:
            conn.execute(
                "INSERT INTO settings VALUES(?,?) ON CONFLICT(workflow) DO UPDATE SET payload_json=excluded.payload_json",
                (workflow, encode(validated)),
            )
            store.event(conn, current["username"], "Lưu cấu hình", detail=workflow)
        return {"ok": True}

    @app.get("/api/years/{year}/calendar")
    def get_calendar(year: int, current=Depends(admin)):
        return catalog.calendar(year)

    @app.put("/api/years/{year}/calendar")
    def save_calendar(year: int, payload: Calendar, current=Depends(admin)):
        catalog.save_calendar(
            year,
            [h.model_dump() for h in payload.holidays],
            payload.core_days,
            payload.rules,
            current["username"],
        )
        return {"ok": True}

    @app.get("/api/years/{year}/tasks")
    def tasks(year: int, current=Depends(user)):
        return catalog.tasks(year)

    @app.post("/api/years/{year}/tasks")
    def add_task(year: int, payload: Task, current=Depends(user)):
        if current["role"] == "viewer":
            raise PermissionError("Tài khoản chỉ có quyền xem.")
        catalog.save_task(
            year,
            payload.employee_id,
            payload.day,
            payload.minutes,
            payload.description,
            current,
        )
        return {"ok": True}

    @app.post("/api/tasks/{task_id}/status")
    def task_status(task_id: int, payload: Action, current=Depends(admin)):
        catalog.task_status(task_id, payload.action, current["username"])
        return {"ok": True}

    @app.get("/api/jobs")
    def list_jobs(current=Depends(user)):
        jobs.reap()
        with store.connection() as conn:
            return store.all(
                conn,
                "SELECT id,workflow,year,month,status,actor,created_at,finished_at,result_id,applied,report_json FROM jobs ORDER BY id DESC LIMIT 100",
            )

    @app.get("/api/jobs/{job_id}")
    def job_detail(job_id: int, current=Depends(admin)):
        jobs.reap()
        with store.connection() as conn:
            result = store.one(
                conn,
                "SELECT id,workflow,year,month,status,actor,created_at,finished_at,result_id,applied,report_json,log FROM jobs WHERE id=?",
                (job_id,),
            )
            if not result:
                raise HTTPException(404, "Không tìm thấy lần chạy.")
            result["report"] = decode(result.pop("report_json"))
            return result

    @app.post("/api/jobs", status_code=202)
    def submit_job(payload: JobInput, current=Depends(admin)):
        if not run_workers:
            raise HTTPException(503, "Worker bị tắt trong môi trường kiểm thử.")
        options = {"as_of": now()}
        if payload.workflow == "year_balance":
            if payload.start_month is None or not 2 <= payload.start_month <= 12:
                raise ValueError("Balance cần tháng bắt đầu từ 2–12.")
            first = f"{payload.year}-{payload.start_month:02}-01"
            if first < now()[:10]:
                raise ValueError("Balance chỉ mở từ một đầu tháng chưa qua.")
            options["start_month"] = payload.start_month
        if payload.workflow == "replan":
            if (
                not payload.effective_from
                or date.fromisoformat(payload.effective_from).day != 1
                or payload.effective_from[:4] != str(payload.year)
            ):
                raise ValueError(
                    "Replan cần ngày hiệu lực đầu tháng trong năm đã chọn."
                )
            if payload.effective_from < now()[:10]:
                raise ValueError("Không replan phần thời gian đã qua.")
            options["effective_from"] = payload.effective_from
        if payload.simulation_as_of:
            with store.connection() as conn:
                if not store.year(conn, payload.year)["demo"]:
                    raise ValueError(
                        "Chỉ dữ liệu mẫu mới được chọn thời điểm mô phỏng."
                    )
            from autoshift.workflows.repair_inputs import parse_as_of

            options["as_of"] = parse_as_of(payload.simulation_as_of).isoformat()
        if payload.workflow == "tet_repair":
            options["core_days"] = [
                d
                for d in catalog.calendar(payload.year)["core_days"]
                if d[:7] == payload.month
            ]
            if not options["core_days"]:
                raise ValueError("Chưa chọn ngày lõi lễ cho tháng này trong Cấu hình.")
        return {
            "id": jobs.submit(
                payload.workflow,
                payload.year,
                payload.month,
                options,
                current["username"],
            )
        }

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: int, current=Depends(admin)):
        jobs.cancel(job_id, current["username"])
        return {"ok": True}

    @app.post("/api/jobs/{job_id}/apply")
    def apply(job_id: int, current=Depends(admin)):
        service.apply_year(job_id, current["username"])
        return {"ok": True}

    @app.get("/api/events")
    def events(current=Depends(admin)):
        with store.connection() as conn:
            return store.all(conn, "SELECT * FROM events ORDER BY id DESC LIMIT 200")

    dist = ROOT / "frontend/dist"
    if (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    else:
        @app.get("/", response_class=HTMLResponse, include_in_schema=False)
        def frontend_setup():
            return HTMLResponse(
                """<!doctype html>
<html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Thiết lập AutoShift</title>
<style>body{font:16px/1.7 'Segoe UI',sans-serif;max-width:680px;margin:8vh auto;
padding:24px;color:#203e53}pre{background:#f2f5f9;padding:18px;overflow:auto}
h1{font-size:26px}code{font-family:Consolas,monospace}</style>
<h1>Giao diện AutoShift chưa được build</h1>
<p>Sau khi clone từ Git, cần cài thư viện và build giao diện trên máy này.</p>
<p>Cài Python 3.12+ và Node.js 22.18+, rồi mở lại Terminal.
Dừng server bằng <strong>Ctrl+C</strong> và chạy trong thư mục dự án:</p>
<pre><code>python setup_web.py
python run_web.py</code></pre>
<p>Sau đó mở lại địa chỉ web vừa được in trong Terminal.</p>
</html>""",
                status_code=503,
            )
    return app


app = create_app()
