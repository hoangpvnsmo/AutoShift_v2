"""Personnel, holiday calendar and extra-task input operations."""

from copy import deepcopy
from datetime import date
from autoshift.workflows.replan_inputs import apply_changes
from autoshift.rules import validate
from .store import encode, decode, now
from .service import Conflict


class Catalog:
    def __init__(self, service):
        self.service, self.store = service, service.store

    def personnel(self, year, month):
        with self.store.connection() as conn:
            ctx = self.service.context(conn, year)
            day = month + "-01"
            if day not in ctx.staff:
                raise ValueError("Tháng không thuộc năm.")
            people = [
                {**p, "id": i, "name": ctx.employees[i]}
                for i, p in ctx.staff[day].items()
            ]
            pending = self.store.all(
                conn,
                "SELECT * FROM personnel_changes WHERE year=? AND state='pending' ORDER BY effective_from,id",
                (year,),
            )
            for item in pending:
                item["person"] = decode(item.pop("payload_json"))
            accounts = self.store.all(
                conn,
                "SELECT id,username,name,role,employee_id,active FROM users ORDER BY id",
            )
            return {"people": people, "pending": pending, "accounts": accounts}

    def change_person(self, year, effective_from, payload, actor):
        if date.fromisoformat(effective_from).day != 1 or effective_from[:4] != str(
            year
        ):
            raise ValueError(
                "Thay đổi nhân sự có hiệu lực từ đầu tháng trong năm đã chọn."
            )
        if effective_from < now()[:8] + "01":
            raise ValueError("Không thay đổi nhân sự trong tháng đã qua.")
        # The core checks fields, permissions and supported new-person roles.
        with self.store.connection(write=True) as conn:
            ctx = self.service.context(conn, year)
            payload = {**payload, "effective_from": effective_from}
            check_ctx = deepcopy(ctx)
            if (
                payload["employee_id"] not in check_ctx.employees
                and payload["role"] == "ADMIN"
            ):
                i = payload["employee_id"]
                check_ctx.employees[i] = payload["name"]
                for day in check_ctx.days:
                    check_ctx.staff[day][i] = {
                        "employee_id": i,
                        "role": "INACTIVE",
                        "leader": False,
                        "can_night": False,
                        "can_morning": False,
                        "can_afternoon": False,
                        "admin_support": False,
                        "admin_holiday_support": False,
                        "starts_on": effective_from,
                        "ends_before": None,
                    }
            apply_changes(check_ctx, [payload], effective_from)
            existing = self.store.one(
                conn,
                "SELECT id FROM personnel_changes WHERE year=? AND employee_id=? AND effective_from=? AND state='pending'",
                (year, payload["employee_id"], effective_from),
            )
            if existing:
                conn.execute(
                    "UPDATE personnel_changes SET payload_json=?,created_by=? WHERE id=?",
                    (encode(payload), actor, existing["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO personnel_changes(year,effective_from,employee_id,payload_json,created_by) VALUES(?,?,?,?,?)",
                    (
                        year,
                        effective_from,
                        payload["employee_id"],
                        encode(payload),
                        actor,
                    ),
                )
            # Before the first annual, input changes can be used directly.
            current = self.store.year(conn, year)
            if not current["current_revision_id"]:
                next_ctx = apply_changes(check_ctx, [payload], effective_from)
                conn.execute(
                    "UPDATE years SET context_json=?,generation=generation+1 WHERE year=?",
                    (encode(next_ctx.to_dict()), year),
                )
                conn.execute(
                    "UPDATE personnel_changes SET state='applied' WHERE year=? AND employee_id=? AND effective_from=?",
                    (year, payload["employee_id"], effective_from),
                )
            else:
                conn.execute(
                    "UPDATE years SET generation=generation+1 WHERE year=?", (year,)
                )
            self.store.event(
                conn,
                actor,
                "Thay đổi nhân sự",
                detail=f"{year} · {payload['employee_id']} · hiệu lực {effective_from}",
            )

    def remove_pending(self, change_id, actor):
        with self.store.connection(write=True) as conn:
            row = self.store.one(
                conn,
                "SELECT * FROM personnel_changes WHERE id=? AND state='pending'",
                (change_id,),
            )
            if not row:
                raise ValueError("Không tìm thấy thay đổi chờ áp dụng.")
            conn.execute("DELETE FROM personnel_changes WHERE id=?", (change_id,))
            conn.execute(
                "UPDATE years SET generation=generation+1 WHERE year=?", (row["year"],)
            )
            self.store.event(conn, actor, "Hủy thay đổi nhân sự", detail=str(change_id))

    def calendar(self, year):
        with self.store.connection() as conn:
            ctx = self.service.context(conn, year)
            core = self.store.one(
                conn,
                "SELECT payload_json FROM settings WHERE workflow=?",
                (f"calendar:{year}",),
            )
            return {
                "holidays": [
                    {"day": d, "name": name} for d, name in sorted(ctx.holidays.items())
                ],
                "core_days": decode(core["payload_json"]) if core else [],
                "rules": deepcopy(ctx.months[f"{year}-01"]["rules"]),
            }

    def save_calendar(self, year, holidays, core_days, rules, actor):
        if len({v["day"] for v in holidays}) != len(holidays):
            raise ValueError("Ngày lễ bị trùng.")
        for row in holidays:
            if date.fromisoformat(row["day"]).year != year or not row["name"].strip():
                raise ValueError("Ngày lễ phải thuộc năm đã chọn và có tên.")
        if set(core_days) - {r["day"] for r in holidays}:
            raise ValueError("Ngày lõi phải là ngày lễ đã khai báo.")
        allowed = {
            "max_consecutive_nights",
            "max_consecutive_shift_days",
            "min_rest_hours",
        }
        if set(rules) != allowed:
            raise ValueError("Danh sách quy tắc không hợp lệ.")
        if any(
            type(rules[k]) is not int or not 1 <= rules[k] <= 31
            for k in allowed - {"min_rest_hours"}
        ):
            raise ValueError("Giới hạn chuỗi ca phải là số nguyên 1–31.")
        if (
            type(rules["min_rest_hours"]) not in (int, float)
            or not 8 <= rules["min_rest_hours"] <= 24
        ):
            raise ValueError("Nghỉ giữa ca cần từ 8 đến 24 giờ.")
        with self.store.connection(write=True) as conn:
            data, _, schedule = self.store.compose(conn, year)
            ctx = self.service.context(conn, year)
            ctx.holidays = {r["day"]: r["name"].strip() for r in holidays}
            for cfg in ctx.months.values():
                cfg["rules"].update(rules)
            if schedule:
                checked = validate(ctx, schedule)
                if not checked.valid:
                    raise ValueError(
                        "Quy tắc mới làm lịch đang dùng không hợp lệ: "
                        + "; ".join(
                            v.message for v in (checked.errors + checked.blockers)[:3]
                        )
                    )
            conn.execute(
                "UPDATE years SET context_json=?,generation=generation+1 WHERE year=?",
                (encode(ctx.to_dict()), year),
            )
            conn.execute(
                "INSERT INTO settings VALUES(?,?) ON CONFLICT(workflow) DO UPDATE SET payload_json=excluded.payload_json",
                (f"calendar:{year}", encode(sorted(set(core_days)))),
            )
            self.store.event(conn, actor, "Cập nhật lễ và quy tắc", detail=str(year))

    def tasks(self, year):
        with self.store.connection() as conn:
            rows = self.store.all(
                conn,
                "SELECT * FROM extra_tasks WHERE year=? ORDER BY day DESC,id DESC",
                (year,),
            )
            ctx = self.service.context(conn, year)
            for item in ctx.overtime_entries:
                if not str(item.get("external_key", "")).startswith("web-task-"):
                    rows.append(
                        {
                            "id": None,
                            "employee_id": item["employee_id"],
                            "day": item["day"],
                            "minutes": item["minutes"],
                            "description": item.get(
                                "description", item.get("external_key", "Nguồn Python")
                            ),
                            "status": "confirmed",
                            "created_by": "Python",
                        }
                    )
            return rows

    def save_task(self, year, employee_id, day, minutes, description, user):
        if user["role"] != "admin" and user["employee_id"] != employee_id:
            raise PermissionError("Chỉ nhập công việc của chính mình.")
        if (
            date.fromisoformat(day).year != year
            or not 1 <= minutes <= 100_000
            or not description.strip()
        ):
            raise ValueError("Kiểm tra ngày, thời lượng và nội dung công việc.")
        with self.store.connection(write=True) as conn:
            ctx = self.service.context(conn, year)
            if ctx.staff.get(day, {}).get(employee_id, {}).get("role") != "SHIFT":
                raise ValueError(
                    "Lõi hiện tính OT ngoài giờ cho nhân sự SHIFT có hiệu lực tại ngày đó."
                )
            conn.execute(
                "INSERT INTO extra_tasks(year,employee_id,day,minutes,description,status,created_by) VALUES(?,?,?,?,?,'draft',?)",
                (
                    year,
                    employee_id,
                    day,
                    minutes,
                    description.strip(),
                    user["username"],
                ),
            )
            self.store.event(
                conn,
                user["username"],
                "Nhập công việc ngoài giờ",
                day[:7],
                f"{employee_id} · {minutes} phút",
            )

    def task_status(self, task_id, status, actor):
        if status not in ("confirmed", "cancelled"):
            raise ValueError("Trạng thái không hợp lệ.")
        with self.store.connection(write=True) as conn:
            task = self.store.one(
                conn, "SELECT * FROM extra_tasks WHERE id=?", (task_id,)
            )
            if not task:
                raise ValueError("Không tìm thấy công việc.")
            ctx = self.service.context(conn, task["year"])
            key = f"web-task-{task_id}"
            ctx.overtime_entries = [
                t for t in ctx.overtime_entries if t.get("external_key") != key
            ]
            if status == "confirmed":
                ctx.overtime_entries.append(
                    {
                        "external_key": key,
                        "employee_id": task["employee_id"],
                        "day": task["day"],
                        "minutes": task["minutes"],
                        "status": "CONFIRMED",
                    }
                )
            conn.execute(
                "UPDATE extra_tasks SET status=? WHERE id=?", (status, task_id)
            )
            conn.execute(
                "UPDATE years SET context_json=?,generation=generation+1 WHERE year=?",
                (encode(ctx.to_dict()), task["year"]),
            )
            self.store.event(
                conn,
                actor,
                "Xác nhận OT" if status == "confirmed" else "Hủy OT",
                task["day"][:7],
                str(task_id),
            )
