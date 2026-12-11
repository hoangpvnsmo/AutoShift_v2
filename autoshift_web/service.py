"""Application use cases shared by HTTP and the solver worker.

Year/approved repair schedules feed business operations. Official Excel imports
are display-only and have their own pointer and immutable import history.
"""

from collections import Counter
from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
import calendar

from autoshift.snapshots import restore_context, load_snapshot
from autoshift.rules import validate
from autoshift.workflows.repair_inputs import prepare_repair, code_start, parse_as_of
from .store import Store, ROOT, LOCAL_TZ, encode, decode, now


class Conflict(ValueError):
    """A newer source/request exists; never silently overwrite it."""


class Service:
    def __init__(self, store: Store):
        self.store = store

    def bootstrap(self):
        """Import one validated existing annual, or prepare explicit demo inputs.

        The original source files and core SQLite databases are never altered.
        """
        import settings

        with self.store.connection() as conn:
            if conn.execute("SELECT 1 FROM years LIMIT 1").fetchone():
                return
        paths = sorted(
            (Path(settings.DATA) / "annual_runs").glob("*/annual_seed.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if settings.DATABASE:
            paths = []  # Explicit production inputs take priority over demo files.
        source = None
        for path in paths:
            try:
                ctx, schedule = load_snapshot(path, year=settings.YEAR)
                source = path
                break
            except (ValueError, KeyError, OSError):
                continue
        else:
            if settings.DATABASE:
                from contextlib import closing
                from autoshift.storage.database import connect, require_schema
                from autoshift.storage.repository import Repository
                from autoshift.context import build_context

                with closing(connect(settings.DATABASE)) as conn:
                    require_schema(conn)
                    ctx = build_context(
                        Repository(conn),
                        f"{settings.YEAR}-01-01",
                        f"{settings.YEAR}-12-31",
                    )
            else:
                from autoshift.fixtures import demo_context

                ctx = demo_context(holidays=True, shift_count=settings.SHIFT_COUNT)
            schedule = None
        demo = any("synthetic" in str(w).lower() for w in ctx.warnings)
        with self.store.connection(write=True) as conn:
            if conn.execute("SELECT 1 FROM years LIMIT 1").fetchone():
                return
            year = int(ctx.start[:4])
            conn.execute(
                "INSERT INTO years(year,context_json,demo) VALUES(?,?,?)",
                (year, encode(ctx.to_dict()), int(demo)),
            )
            if schedule:
                rid = self.store.save_year(
                    conn, year, schedule, "system", "annual", "Lịch nền năm đã có"
                )
                conn.execute(
                    "UPDATE years SET base_revision_id=?,current_revision_id=? WHERE year=?",
                    (rid, rid, year),
                )
            self.store.event(
                conn,
                "system",
                "Khởi tạo",
                detail=f"Nhập {source.name if source else 'đầu vào năm'}; giữ nguyên dữ liệu nguồn.",
            )

    def create_year(self, year, actor):
        """Production years are built from the prepared core input database."""
        import settings

        if not 2000 <= year <= 2100:
            raise ValueError("Năm phải nằm trong 2000–2100.")
        if not settings.DATABASE:
            raise ValueError(
                "Demo chỉ hỗ trợ năm 2027. Khai báo DATABASE trong settings.py để tạo năm bằng dữ liệu thật."
            )
        from contextlib import closing
        from autoshift.storage.database import connect, require_schema
        from autoshift.storage.repository import Repository
        from autoshift.context import build_context

        with closing(connect(settings.DATABASE)) as source:
            require_schema(source)
            ctx = build_context(Repository(source), f"{year}-01-01", f"{year}-12-31")
        with self.store.connection(write=True) as conn:
            if conn.execute("SELECT 1 FROM years WHERE year=?", (year,)).fetchone():
                raise Conflict("Năm đã tồn tại.")
            conn.execute(
                "INSERT INTO years(year,context_json) VALUES(?,?)",
                (year, encode(ctx.to_dict())),
            )
            self.store.event(conn, actor, "Tạo năm", detail=str(year))

    def context(self, conn, year):
        return restore_context(decode(self.store.year(conn, year)["context_json"]))

    @staticmethod
    def protect_elapsed(ctx, before, after):
        stamp = parse_as_of(now())
        for day, row in before.items():
            for i, code in row.items():
                if after.get(day, {}).get(i) == code:
                    continue
                elapsed = day < stamp.date().isoformat() or (
                    code not in ("OFF", "BKD")
                    and code_start(day, code, ctx.months[day[:7]]["rules"]) <= stamp
                )
                if elapsed:
                    raise Conflict(
                        f"Không áp dụng thay đổi vào ca đã bắt đầu: {day}, nhân sự {i}."
                    )

    def repair_context(self, conn, year, schedule):
        ctx = self.context(conn, year)
        # Web approval is a separate lifecycle. The core adapter only receives a
        # reopened computational context; physical-time and LOCK protection stay.
        for config in ctx.months.values():
            config.update(
                v0_id=None,
                v1_id=None,
                v2_id=None,
                v1_approved_at=None,
                v1_approved_by=None,
            )
        ctx.reference_versions = {}
        ctx.reference = {}
        return ctx

    def summary(self, conn, year):
        data, mapping, schedule = self.store.compose(conn, year)
        months = []
        for n in range(1, 13):
            month = f"{year}-{n:02}"
            state = self.store.state(conn, month)
            count = conn.execute(
                "SELECT count(*) FROM registrations WHERE month=?", (month,)
            ).fetchone()[0]
            months.append(
                {**state, "planned": month in mapping, "registration_count": count}
            )
        revisions = self.store.all(
            conn, "SELECT * FROM year_revisions WHERE year=? ORDER BY id DESC", (year,)
        )
        return {
            "year": year,
            "generation": data["generation"],
            "demo": bool(data["demo"]),
            "base_revision_id": data["base_revision_id"],
            "current_revision_id": data["current_revision_id"],
            "months": months,
            "revisions": revisions,
        }

    def month_view(self, year, month, *, view="latest", job_id=None, admin=False, record_id=None):
        if month[:4] != str(year):
            raise ValueError("Tháng không thuộc năm đang chọn.")
        date.fromisoformat(month + "-01")
        if job_id and view in ("display", "official", "approved"):
            raise ValueError("Xem kết quả tác vụ riêng với lịch chốt/chính thức.")
        with self.store.connection() as conn:
            data, mapping, full = self.store.compose(conn, year)
            ctx = self.context(conn, year)
            state = self.store.state(conn, month)
            current_draft = (
                self.store.one(
                    conn, "SELECT * FROM jobs WHERE id=?", (state["draft_job_id"],)
                )
                if state["draft_job_id"]
                else None
            )
            draft_ready = bool(
                current_draft
                and current_draft["status"] == "succeeded"
                and current_draft["result_id"] == state["draft_id"]
                and current_draft["request_generation"] == state["request_generation"]
                and (
                    current_draft["applied"]
                    or current_draft["source_generation"] == data["generation"]
                )
            )
            plan_id = self.store.month_map(conn, data["current_revision_id"]).get(month)
            vid = state["visible_id"] or mapping.get(month)
            kind, status = state["visible_kind"], state["visible_status"]
            source_id = None
            official = None
            display_snapshot = None
            selected_record = self.store.record(conn, record_id) if record_id else None
            if selected_record and selected_record["month"] != month:
                raise ValueError("Bản lịch thuộc tháng khác.")
            if selected_record and job_id:
                raise ValueError("Chọn một bản lịch để xem.")
            if not selected_record and view in ("display", "official") and state["official_record_id"]:
                selected_record = self.store.record(conn, state["official_record_id"])
            if selected_record:
                vid = selected_record["version_id"]
                if selected_record["kind"] == "official":
                    kind, status = "official", "official"
                    display_snapshot = decode(selected_record["display_json"])
                    official = {k: v for k, v in selected_record.items() if k != "display_json"}
                    official["based_on_current_approved"] = (
                        selected_record["approved_version_id"] == state["approved_id"]
                    )
                else:
                    kind, status = "repair", "approved"
            elif view == "official":
                vid, kind, status = None, "official", "missing"
            elif view in ("display", "approved"):
                vid = state["approved_id"] or state["published_id"] or plan_id
                kind = "repair" if state["approved_id"] or state["published_id"] else "year"
                status = "approved" if state["approved_id"] else "published" if state["published_id"] else "planned"
            elif view == "year":
                vid, kind, status = plan_id, "year", "planned"
            elif view == "repair":
                vid = (state["draft_id"] if admin else state["published_id"]) or plan_id
                kind, status = "repair", state["repair_status"]
                source_id = state["draft_source_id"]
                if admin and state["draft_job_id"]:
                    job = self.store.one(
                        conn, "SELECT * FROM jobs WHERE id=?", (state["draft_job_id"],)
                    )
                    if job and not job["applied"]:
                        raw = ctx.to_dict()
                        raw.update(decode(job["result_context_patch"]))
                        ctx = restore_context(raw)
            elif view == "execution":
                vid, kind, status = state["execution_id"], "execution", "executing"
            elif view != "latest":
                raise ValueError("Loại lịch không hợp lệ.")
            if job_id:
                if not admin:
                    raise PermissionError(
                        "Chỉ người quản lý được xem kết quả chưa công bố."
                    )
                job = self.store.one(
                    conn, "SELECT * FROM jobs WHERE id=? AND year=?", (job_id, year)
                )
                if not job or job["status"] != "succeeded":
                    raise ValueError("Chưa có kết quả hợp lệ.")
                raw = ctx.to_dict()
                raw.update(decode(job["result_context_patch"]))
                ctx = restore_context(raw)
                source_mapping = decode(job["source_months_json"])
                if job["workflow"] in ("repair", "tet_repair"):
                    if job["month"] != month:
                        raise ValueError("Kết quả thuộc tháng khác.")
                    vid, kind, status = job["result_id"], "repair", "draft"
                    source_id = source_mapping.get(month) or state["draft_source_id"]
                else:
                    candidate_map = self.store.month_map(conn, job["result_id"])
                    full = {}
                    for candidate_vid in candidate_map.values():
                        full.update(self.store.version(conn, candidate_vid)[1])
                    vid, kind, status = candidate_map.get(month), "year", "draft"
                    source_id = source_mapping.get(month)
            chosen = self.store.version(conn, vid)[1] if vid else {}
            old = self.store.version(conn, source_id)[1] if source_id else chosen
            days = [d for d in ctx.days if d[:7] == month]
            ids = sorted(
                {i for d in days for i in ctx.staff[d]}
                | {i for row in chosen.values() for i in row}
            )
            staff = []
            for i in ids:
                active = next(
                    (
                        ctx.staff[d][i]
                        for d in days
                        if i in ctx.staff[d] and ctx.staff[d][i]["role"] != "INACTIVE"
                    ),
                    None,
                )
                if active is None and any(i in row for row in chosen.values()):
                    # A saved roster can still contain a person who has since
                    # left the team. Keep their row visible in history/export.
                    active = next(
                        (
                            ctx.staff[d][i]
                            for d in reversed(ctx.days)
                            if i in ctx.staff[d]
                            and ctx.staff[d][i]["role"] != "INACTIVE"
                        ),
                        None,
                    )
                    if active is None:
                        active = {"employee_id": i, "role": "SHIFT", "leader": False}
                if active:
                    staff.append(
                        {**active, "id": i, "name": ctx.employees.get(i, str(i))}
                    )
            registrations = self.store.all(
                conn, "SELECT * FROM registrations WHERE month=?", (month,)
            )
            statistics_warning = ""
            try:
                stats = (
                    self.statistics(ctx, {**full, **chosen})
                    if full and chosen and kind != "official" else []
                )
            except ValueError:
                stats = []
                statistics_warning = "Bản lịch cũ khác cơ cấu nhân sự hiện tại; chỉ hiển thị lịch, không tính lại công theo cơ cấu mới."
            return {
                "year": year,
                "month": month,
                "version_id": vid,
                "kind": kind,
                "status": status,
                "days": display_snapshot["days"] if display_snapshot else [
                    {
                        "date": d,
                        "day": int(d[-2:]),
                        "weekday": date.fromisoformat(d).weekday(),
                        "holiday": ctx.holidays.get(d),
                    }
                    for d in days
                ],
                "employees": display_snapshot["employees"] if display_snapshot else staff,
                "schedule": chosen,
                "before": old,
                "registrations": registrations,
                "statistics": [] if kind == "official" else [r for r in stats if r["month"] == month],
                "state": state,
                "generation": data["generation"],
                "demo": bool(data["demo"]),
                "statistics_warning": statistics_warning,
                "draft_ready": draft_ready,
                "official": official,
                "display_fallback": view == "display" and official is None,
            }

    @staticmethod
    def statistics(ctx, schedule):
        from autoshift.metrics.credit import monthly_credits, WORK
        from autoshift.metrics.balance_work import SHIFT_MINUTES

        credits = monthly_credits(ctx, schedule)
        rows = []
        today = now()[:10]
        for month, people in credits.items():
            for i, credit in people.items():
                days = [d for d in ctx.days if d[:7] == month and i in schedule[d]]
                shift_ot = sum(
                    SHIFT_MINUTES.get(schedule[d][i], 0)
                    for d in days
                    if ctx.staff[d][i]["role"] == "SHIFT"
                )
                extra = sum(
                    t["minutes"]
                    for t in ctx.overtime_entries
                    if t["employee_id"] == i
                    and t["day"][:7] == month
                    and t["status"] == "CONFIRMED"
                )
                holiday_work = sum(
                    d in ctx.holidays and schedule[d][i] in ("1", "2", "3")
                    for d in days
                )
                past = sum(
                    d < today and schedule[d][i] in WORK[ctx.staff[d][i]["role"]]
                    for d in days
                )
                rows.append(
                    {
                        "month": month,
                        "employee_id": i,
                        "name": ctx.employees.get(i, str(i)),
                        **credit,
                        "holiday_work": holiday_work,
                        "past_work": past,
                        "future_work": credit["basic_work"] - past,
                        "shift_ot_minutes": shift_ot,
                        "task_ot_minutes": extra,
                        "q": credit["basic_work"] + (shift_ot + extra) / 480,
                    }
                )
        return rows

    def year_statistics(self, year, view="latest"):
        with self.store.connection() as conn:
            data, mapping, schedule = self.store.compose(
                conn, year, operational=view != "year"
            )
            if not schedule:
                return []
            ctx = self.context(conn, year)
            rows = self.statistics(ctx, schedule)
        people = {}
        for row in rows:
            target = people.setdefault(
                row["employee_id"],
                {
                    "employee_id": row["employee_id"],
                    "name": row["name"],
                    "basic_work": 0,
                    "standard_work": 0,
                    "holiday_work": 0,
                    "past_work": 0,
                    "future_work": 0,
                    "shift_ot_minutes": 0,
                    "task_ot_minutes": 0,
                    "q": 0,
                    "quota_complete": True,
                    "counts": {},
                },
            )
            for key in (
                "basic_work",
                "holiday_work",
                "past_work",
                "future_work",
                "shift_ot_minutes",
                "task_ot_minutes",
                "q",
            ):
                target[key] += row[key]
            if row["standard_work"] is None:
                target["quota_complete"] = False
            else:
                target["standard_work"] += row["standard_work"]
            for code, count in row["counts"].items():
                target["counts"][code] = target["counts"].get(code, 0) + count
        return list(people.values())

    def register(self, month, day, employee_id, code, user):
        if day[:7] != month:
            raise ValueError("Ngày không thuộc tháng được chọn.")
        date.fromisoformat(day)
        if user["role"] != "admin" and user["employee_id"] != employee_id:
            raise PermissionError("Bạn chỉ được đăng ký cho chính mình.")
        if user["role"] == "viewer":
            raise PermissionError("Tài khoản chỉ có quyền xem.")
        if code not in ("BKD", "CT", "DT", "OFF", "CANCEL", "DELETE"):
            raise ValueError("Mã đăng ký không hợp lệ.")
        with self.store.connection(write=True) as conn:
            state = self.store.state(conn, month)
            if state["repair_status"] == "approved":
                raise Conflict(
                    "Tháng đã chốt. Người quản lý cần mở lại trước khi sửa đăng ký."
                )
            year, _, schedule = self.store.compose(conn, int(month[:4]))
            if not schedule:
                raise ValueError("Cần có lịch năm trước khi đăng ký.")
            ctx = self.repair_context(conn, int(month[:4]), schedule)
            if code != "DELETE":
                prepare_repair(
                    ctx,
                    schedule,
                    month,
                    [
                        {
                            "day": day,
                            "employee_id": employee_id,
                            "code": None if code == "CANCEL" else code,
                        }
                    ],
                    parse_as_of(now()),
                )
            elif day < now()[:10]:
                raise ValueError("Không sửa đăng ký của ngày đã qua.")
            conn.execute(
                "INSERT OR IGNORE INTO month_states(month) VALUES(?)", (month,)
            )
            if code == "DELETE":
                conn.execute(
                    "DELETE FROM registrations WHERE day=? AND employee_id=?",
                    (day, employee_id),
                )
            else:
                conn.execute(
                    "INSERT INTO registrations VALUES(?,?,?,?,?) ON CONFLICT(day,employee_id) "
                    "DO UPDATE SET code=excluded.code,updated_by=excluded.updated_by",
                    (
                        month,
                        day,
                        employee_id,
                        None if code == "CANCEL" else code,
                        user["username"],
                    ),
                )
            conn.execute(
                "UPDATE month_states SET request_generation=request_generation+1 WHERE month=?",
                (month,),
            )
            self.store.event(
                conn,
                user["username"],
                "Đăng ký",
                month,
                f"{employee_id} · {day} · {code}",
            )

    def publish(
        self, month, action, actor, expected_job_id=None, expected_version=None
    ):
        if action not in ("preview", "approve", "reopen", "execution"):
            raise ValueError("Thao tác không hợp lệ.")
        with self.store.connection(write=True) as conn:
            state = self.store.state(conn, month)
            year = self.store.year(conn, int(month[:4]))
            if action == "reopen":
                if state["repair_status"] != "approved":
                    raise Conflict("Chỉ mở lại tháng đã chốt.")
                conn.execute(
                    "UPDATE month_states SET repair_status='reopened',request_generation=request_generation+1 WHERE month=?",
                    (month,),
                )
            elif action == "execution":
                if not state["approved_id"] or state["repair_status"] != "approved":
                    raise Conflict("Chốt lịch repair trước khi chuyển sang thực hiện.")
                if expected_version != state["approved_id"]:
                    raise Conflict(
                        "Bản đã chốt thay đổi. Tải lại trước khi áp dụng thực hiện."
                    )
                if (
                    state["execution_id"]
                    and state["visible_kind"] == "execution"
                    and state["execution_id"] != state["approved_id"]
                ):
                    raise Conflict(
                        "Lịch thực hiện đã có đổi ca. Không áp dụng đè bằng bản chốt cũ; repair và chốt bản mới nếu cần."
                    )
                conn.execute(
                    "UPDATE month_states SET execution_id=approved_id,visible_id=approved_id,"
                    "visible_kind='execution',visible_status='executing' WHERE month=?",
                    (month,),
                )
                conn.execute(
                    "UPDATE years SET generation=generation+1 WHERE year=?",
                    (int(month[:4]),),
                )
            else:
                if state["repair_status"] == "approved":
                    raise Conflict(
                        "Tháng đã chốt. Mở lại và chạy repair mới trước khi công bố lại."
                    )
                if expected_job_id != state["draft_job_id"]:
                    raise Conflict(
                        "Đang xem một kết quả repair cũ. Mở kết quả repair mới nhất trước khi công bố/chốt."
                    )
                job = self.store.one(
                    conn, "SELECT * FROM jobs WHERE id=?", (state["draft_job_id"],)
                )
                if (
                    not job
                    or job["status"] != "succeeded"
                    or state["draft_id"] != job["result_id"]
                ):
                    raise ValueError("Cần có kết quả repair hợp lệ trước khi công bố.")
                if job["request_generation"] != state["request_generation"]:
                    raise Conflict(
                        "Đăng ký đã thay đổi. Hãy chạy repair lại trước khi công bố/chốt."
                    )
                _, _, before = self.store.compose(conn, int(month[:4]))
                candidate = {**before, **self.store.version(conn, state["draft_id"])[1]}
                raw = decode(year["context_json"])
                if not job["applied"]:
                    raw.update(decode(job["result_context_patch"]))
                next_ctx = restore_context(raw)
                self.protect_elapsed(
                    self.context(conn, int(month[:4])), before, candidate
                )
                checked = validate(next_ctx, candidate)
                if not checked.valid:
                    raise ValueError(
                        "Không công bố lịch không hợp lệ: "
                        + "; ".join(
                            v.message for v in (checked.errors + checked.blockers)[:3]
                        )
                    )
                if not job["applied"]:
                    if year["generation"] != job["source_generation"]:
                        raise Conflict("Lịch nguồn đã thay đổi. Hãy chạy repair lại.")
                    raw = decode(year["context_json"])
                    raw.update(decode(job["result_context_patch"]))
                    conn.execute(
                        "UPDATE years SET context_json=?,generation=generation+1 WHERE year=?",
                        (encode(raw), int(month[:4])),
                    )
                    conn.execute(
                        "UPDATE jobs SET applied=1,result_context_patch='{}' WHERE id=?",
                        (job["id"],),
                    )
                    conn.execute("DELETE FROM registrations WHERE month=?", (month,))
                status = "published" if action == "preview" else "approved"
                conn.execute(
                    "UPDATE month_states SET published_id=draft_id,visible_id=draft_id,"
                    "visible_kind='repair',visible_status=?,repair_status=? WHERE month=?",
                    (status, status, month),
                )
                if action == "approve":
                    conn.execute(
                        "UPDATE month_states SET approved_id=draft_id WHERE month=?",
                        (month,),
                    )
                    conn.execute(
                        "INSERT INTO month_records(month,kind,version_id,created_at,created_by) "
                        "VALUES(?,'approved',?,?,?)",
                        (month, state["draft_id"], now(), actor),
                    )
            self.store.event(
                conn,
                actor,
                {
                    "preview": "Công bố tạm",
                    "approve": "Chốt lịch",
                    "reopen": "Mở lại",
                    "execution": "Áp dụng thực hiện",
                }[action],
                month,
            )

    def propose_swap(self, month, first, second, day, user, expected_version):
        if user["role"] != "employee" or user["employee_id"] != first:
            raise PermissionError("Chỉ đề nghị đổi ca của chính mình.")
        if first == second or day[:7] != month or day < now()[:10]:
            raise ValueError("Kiểm tra ngày và người đổi ca.")
        with self.store.connection(write=True) as conn:
            state = self.store.state(conn, month)
            if (
                state["execution_id"] != expected_version
                or not expected_version
                or state["visible_id"] != expected_version
            ):
                raise Conflict("Tải lại lịch thực hiện mới nhất trước khi đề nghị đổi.")
            _, schedule = self.store.version(conn, expected_version)
            if first not in schedule.get(day, {}) or second not in schedule.get(
                day, {}
            ):
                raise ValueError("Nhân sự không tham gia ngày được chọn.")
            if conn.execute(
                "SELECT 1 FROM swap_requests WHERE month=? AND day=? AND first_employee=? AND second_employee=? AND status='pending'",
                (month, day, first, second),
            ).fetchone():
                raise Conflict("Đã có đề nghị đổi ca này đang chờ xử lý.")
            conn.execute(
                "INSERT INTO swap_requests(month,day,first_employee,second_employee,source_version_id,created_by,created_at) VALUES(?,?,?,?,?,?,?)",
                (month, day, first, second, expected_version, user["username"], now()),
            )
            self.store.event(
                conn,
                user["username"],
                "Đề nghị đổi ca",
                month,
                f"{day} · {first} ↔ {second}",
            )

    def swap(self, month, first, second, day, actor, expected_version, request_id=None):
        if first == second or day[:7] != month:
            raise ValueError("Chọn hai người khác nhau trong cùng ngày.")
        with self.store.connection(write=True) as conn:
            if request_id:
                proposal = self.store.one(
                    conn,
                    "SELECT * FROM swap_requests WHERE id=? AND status='pending'",
                    (request_id,),
                )
                if not proposal or (
                    proposal["month"],
                    proposal["day"],
                    proposal["first_employee"],
                    proposal["second_employee"],
                    proposal["source_version_id"],
                ) != (month, day, first, second, expected_version):
                    raise Conflict("Đề nghị đổi ca không còn phù hợp.")
            state = self.store.state(conn, month)
            if not state["execution_id"] or state["execution_id"] != expected_version:
                raise Conflict(
                    "Lịch thực hiện đã thay đổi hoặc chưa được áp dụng. Hãy tải lại."
                )
            if state["visible_id"] != state["execution_id"]:
                raise Conflict(
                    "Có lịch repair mới hơn. Áp dụng bản đã chốt trước khi đổi ca."
                )
            year, _, full = self.store.compose(conn, int(month[:4]))
            full.update(self.store.version(conn, state["execution_id"])[1])
            if first not in full.get(day, {}) or second not in full.get(day, {}):
                raise ValueError("Nhân sự không tham gia ngày này.")
            ctx = self.repair_context(conn, int(month[:4]), full)
            stamp = parse_as_of(now())
            for i in (first, second):
                if code_start(day, full[day][i], ctx.months[month]["rules"]) <= stamp:
                    raise ValueError("Không đổi ca đã bắt đầu hoặc ngày đã qua.")
                if full[day][i] not in ("1", "2", "3", "OFF"):
                    raise ValueError(
                        "Đổi ca không thay thế CT/ĐT/BKĐ. Dùng repair cho công đặc biệt."
                    )
            if full[day][first] == full[day][second]:
                raise ValueError("Hai ô giống nhau, không có thay đổi để lưu.")
            full[day][first], full[day][second] = full[day][second], full[day][first]
            checked = validate(ctx, full)
            if not checked.valid:
                raise ValueError(
                    "Đổi ca vi phạm quy tắc: "
                    + "; ".join(
                        v.message for v in (checked.errors + checked.blockers)[:4]
                    )
                )
            vid = self.store.save_month(conn, month, full, actor)
            conn.execute(
                "UPDATE month_states SET execution_id=?,visible_id=?,visible_kind='execution',"
                "visible_status='executing' WHERE month=?",
                (vid, vid, month),
            )
            conn.execute(
                "UPDATE years SET generation=generation+1 WHERE year=?",
                (int(month[:4]),),
            )
            if request_id:
                conn.execute(
                    "UPDATE swap_requests SET status='approved' WHERE id=?",
                    (request_id,),
                )
            self.store.event(
                conn, actor, "Đổi ca", month, f"{day} · {first} ↔ {second}"
            )

    def apply_year(self, job_id, actor):
        with self.store.connection(write=True) as conn:
            job = self.store.one(conn, "SELECT * FROM jobs WHERE id=?", (job_id,))
            if (
                not job
                or job["status"] != "succeeded"
                or job["workflow"] not in ("annual", "year_balance", "replan")
            ):
                raise ValueError("Không có phương án năm hợp lệ.")
            if job["applied"]:
                raise Conflict("Phương án này đã được áp dụng.")
            year = self.store.year(conn, job["year"])
            if year["generation"] != job["source_generation"]:
                raise Conflict(
                    "Lịch/dữ liệu đã thay đổi sau khi chạy. Cần chạy lại từ nguồn mới."
                )
            mapping = self.store.month_map(conn, job["result_id"])
            for month, vid in mapping.items():
                state = self.store.state(conn, month)
                if state["visible_id"] and state["visible_id"] != vid:
                    raise Conflict(
                        f"Phương án thay đổi tháng {month} đã công bố. Không tự ghi đè lịch vận hành; điều chỉnh phạm vi và chạy lại."
                    )
            raw = decode(year["context_json"])
            raw.update(decode(job["result_context_patch"]))
            _, _, before = self.store.compose(conn, job["year"])
            candidate = {}
            for version_id in mapping.values():
                candidate.update(self.store.version(conn, version_id)[1])
            self.protect_elapsed(self.context(conn, job["year"]), before, candidate)
            checked = validate(restore_context(raw), candidate)
            if not checked.valid:
                raise ValueError("Phương án không còn hợp lệ với dữ liệu hiện tại.")
            conn.execute(
                "UPDATE years SET current_revision_id=?,base_revision_id=coalesce(base_revision_id,?),"
                "context_json=?,generation=generation+1 WHERE year=?",
                (job["result_id"], job["result_id"], encode(raw), job["year"]),
            )
            conn.execute(
                "UPDATE jobs SET applied=1,result_context_patch='{}' WHERE id=?",
                (job_id,),
            )
            if job["workflow"] == "replan":
                conn.execute(
                    "UPDATE personnel_changes SET state='applied' WHERE year=? AND state='pending'",
                    (job["year"],),
                )
            self.store.event(
                conn,
                actor,
                "Áp dụng kế hoạch năm",
                detail=f"{job['year']} · #{job['result_id']}",
            )

    def clear_year(self, year, confirmation, actor):
        if confirmation != f"XOA {year}":
            raise ValueError(f"Nhập chính xác XOA {year} để xác nhận.")
        with self.store.connection(write=True) as conn:
            if conn.execute(
                "SELECT 1 FROM jobs WHERE year=? AND status IN ('queued','running')",
                (year,),
            ).fetchone():
                raise Conflict("Dừng tác vụ đang chạy trước khi xóa năm.")
            self.store.year(conn, year)
            conn.execute(
                "UPDATE years SET base_revision_id=NULL,current_revision_id=NULL,generation=generation+1 WHERE year=?",
                (year,),
            )
            conn.execute("DELETE FROM registrations WHERE month LIKE ?", (f"{year}-%",))
            conn.execute("DELETE FROM month_states WHERE month LIKE ?", (f"{year}-%",))
            conn.execute("DELETE FROM month_records WHERE month LIKE ?", (f"{year}-%",))
            conn.execute("DELETE FROM swap_requests WHERE month LIKE ?", (f"{year}-%",))
            conn.execute(
                "DELETE FROM revision_months WHERE month LIKE ?", (f"{year}-%",)
            )
            # Parents must be removed from the leaves first (foreign keys stay on).
            for row in conn.execute(
                "SELECT id FROM year_revisions WHERE year=? ORDER BY id DESC", (year,)
            ).fetchall():
                conn.execute("DELETE FROM year_revisions WHERE id=?", (row[0],))
            conn.execute(
                "DELETE FROM month_versions WHERE month LIKE ?", (f"{year}-%",)
            )
            conn.execute("DELETE FROM extra_tasks WHERE year=?", (year,))
            conn.execute("DELETE FROM personnel_changes WHERE year=?", (year,))
            conn.execute(
                "UPDATE jobs SET result_id=NULL,result_context_patch='{}' WHERE year=?",
                (year,),
            )
            raw = decode(self.store.year(conn, year)["context_json"])
            raw["requests"] = []
            raw["overtime_entries"] = []
            conn.execute(
                "UPDATE years SET context_json=? WHERE year=?", (encode(raw), year)
            )
            self.store.event(
                conn,
                actor,
                "Xóa lịch năm",
                detail=f"{year}; giữ cấu hình nhân sự/quy tắc và nhật ký chạy.",
            )
