"""Display-only Excel imports. No solver validation and no business-source writes."""

from calendar import monthrange
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
import re
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook

from .service import Conflict
from .store import encode, now

MAX_FILE_BYTES = 5 * 1024 * 1024


def read_schedule(content, filename, month, reference):
    """Read IDs/dates/codes only; staffing, rest, permissions and quotas are not checked."""
    if not filename.lower().endswith(".xlsx"):
        raise ValueError("Chọn file .xlsx đã xuất từ web.")
    if not content or len(content) > MAX_FILE_BYTES:
        raise ValueError("File Excel phải có dung lượng tối đa 5 MB.")
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(e.file_size for e in archive.infolist()) > 30 * 1024 * 1024:
                raise ValueError("File Excel quá lớn để đọc.")
        book = load_workbook(BytesIO(content), read_only=True, data_only=False)
    except (BadZipFile, KeyError, OSError, ValueError) as exc:
        raise ValueError("Không đọc được file Excel .xlsx.") from exc
    try:
        candidates = [s for s in book if s.title == month or month in str(s.cell(1, 1).value)]
        if len(candidates) != 1:
            raise ValueError(f"File cần có đúng một bảng lịch tháng {month}.")
        sheet = candidates[0]
        if sheet.max_row > 2000 or sheet.max_column > 200:
            raise ValueError("Bảng lịch quá lớn hoặc không đúng mẫu xuất từ web.")
        header = next((row for row in sheet.iter_rows(max_row=5)
                       if str(row[0].value).strip().upper() == "ID"), None)
        if header is None:
            raise ValueError("Không tìm thấy cột ID trong file Excel.")
        header_row = header[0].row
        year, number = map(int, month.split("-"))
        count = monthrange(year, number)[1]
        columns = {}
        for col, cell in enumerate(header[2:], start=3):
            value = cell.value
            if isinstance(value, (date, datetime)):
                if value.strftime("%Y-%m") != month:
                    raise ValueError("Cột ngày trong file không thuộc tháng đã chọn.")
                day = value.day
            else:
                text = str(value or "").strip().split("\n")[0]
                if not re.fullmatch(r"\d{1,2}", text):
                    continue
                day = int(text)
            if not 1 <= day <= count or day in columns:
                raise ValueError("Cột ngày bị trùng hoặc không đúng tháng.")
            columns[day] = col
        if set(columns) != set(range(1, count + 1)):
            raise ValueError("File cần có đủ các cột ngày của tháng.")
        expected = {i for row in reference.values() for i in row}
        seen = set()
        schedule = {d: {} for d in reference}
        for row in sheet.iter_rows(min_row=header_row + 1):
            value = row[0].value
            if value is None or str(value).strip() == "":
                continue  # Check rows and notes are not schedule rows.
            try:
                if isinstance(value, bool) or float(value) != int(value):
                    raise ValueError()
                employee = int(value)
            except (ValueError, TypeError, OverflowError) as exc:
                raise ValueError(f"ID tại dòng {row[0].row} không hợp lệ.") from exc
            if employee not in expected or employee in seen:
                raise ValueError(f"ID {employee} bị trùng hoặc không có trong lịch chốt.")
            seen.add(employee)
            for day, col in columns.items():
                cell = row[col - 1]
                if cell.data_type == "f":
                    raise ValueError(f"Ô {cell.coordinate} cần là mã ca, không dùng công thức.")
                code = cell.value
                if code is None or str(code).strip() == "":
                    code = "OFF"
                elif not isinstance(code, bool) and code in (1, 2, 3):
                    code = str(int(code))
                else:
                    code = str(code).strip().upper().replace("Đ", "D")
                if code not in ("1", "2", "3", "T", "CT", "DT", "BKD", "OFF"):
                    raise ValueError(f"Mã ca tại ô {cell.coordinate} không đọc được.")
                d = f"{month}-{day:02}"
                if employee in reference[d]:
                    schedule[d][employee] = code
                elif code != "OFF":
                    raise ValueError(f"ID {employee} không có ô lịch ngày {d} trong bản chốt.")
        if seen != expected:
            raise ValueError("File thiếu dòng nhân sự so với lịch chốt.")
        return schedule
    finally:
        book.close()


class OfficialSchedules:
    def __init__(self, service):
        self.service, self.store = service, service.store

    def preview(self, month, content, filename):
        base = self.service.month_view(int(month[:4]), month, view="approved", admin=True)
        if not base["state"]["approved_id"]:
            raise Conflict("Chốt lịch repair trước khi nhập lịch chính thức.")
        schedule = read_schedule(content, filename, month, base["schedule"])
        changes = sum(code != base["schedule"][d][i] for d, row in schedule.items() for i, code in row.items())
        return {
            **base,
            "kind": "official", "status": "preview", "schedule": schedule,
            "before": base["schedule"], "statistics": [], "official": None,
            "filename": PurePosixPath(filename.replace("\\", "/")).name[:255],
            "source_approved_id": base["state"]["approved_id"],
            "expected_record_id": base["state"]["official_record_id"],
            "changed_cells": changes,
        }

    def apply(self, month, content, filename, actor, expected_approved_id, expected_record_id):
        preview = self.preview(month, content, filename)
        with self.store.connection(write=True) as conn:
            state = self.store.state(conn, month)
            if state["approved_id"] != expected_approved_id or preview["source_approved_id"] != expected_approved_id:
                raise Conflict("Bản chốt đã thay đổi. Chọn lại file để xem trước từ bản chốt mới.")
            if state["official_record_id"] != expected_record_id:
                raise Conflict("Lịch chính thức đã có bản mới. Tải lại trước khi nhập tiếp.")
            vid = self.store.save_month(conn, month, preview["schedule"], actor)
            rid = conn.execute(
                "INSERT INTO month_records(month,kind,version_id,approved_version_id,replaces_id,"
                "created_at,created_by,filename,file_digest,file_data,display_json) "
                "VALUES(?,'official',?,?,?,?,?,?,?,?,?)",
                (month, vid, expected_approved_id, expected_record_id, now(), actor,
                 preview["filename"], sha256(content).hexdigest(), content,
                 encode({"days": preview["days"], "employees": preview["employees"]})),
            ).lastrowid
            conn.execute("UPDATE month_states SET official_record_id=? WHERE month=?", (rid, month))
            self.store.event(conn, actor, "Nhập lịch chính thức", month, f"Bản #{rid} · lịch chốt #{expected_approved_id}")
        return {"id": rid, "version_id": vid}

    def history(self, month):
        with self.store.connection() as conn:
            state = self.store.state(conn, month)
            rows = self.store.all(
                conn, "SELECT id,kind,version_id,approved_version_id,replaces_id,created_at,created_by,filename,note "
                "FROM month_records WHERE month=? ORDER BY id DESC", (month,),
            )
        return [{**r, "current": r["id"] == state["official_record_id"]} for r in rows]
