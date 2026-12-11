"""Validated import of the operator's single-category holiday calendar."""

from calendar import monthrange
from datetime import date, timedelta
import json
from pathlib import Path
from .database import require_schema, transaction


def import_calendar(conn, path, *, admin_ids=(), recalculate_standards=False):
    """Upsert dates, preserving unrelated dates and personal quota overrides.

    Month standards change only when explicitly requested. Holiday permissions
    are independent of ordinary support permissions; omitted ADMIN stay unchanged.
    Call initialize first to add the holiday support columns to an existing clean database.
    """
    require_schema(conn)
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    year = data["year"]
    rows = {}
    groups = set()
    if type(year) is not int:
        raise ValueError("Calendar year must be an integer")
    for group in data["groups"]:
        key = group["id"]
        name = group["name"]
        start = date.fromisoformat(group["start"])
        end = date.fromisoformat(group["end"])
        if (
            not key
            or key in groups
            or not name
            or start > end
            or start.year != year
            or end.year != year
        ):
            raise ValueError("Invalid/duplicate holiday group or dates outside year")
        groups.add(key)
        while start <= end:
            day = start.isoformat()
            if day in rows:
                raise ValueError("Overlapping holiday groups: " + day)
            rows[day] = (day, name, key)
            start += timedelta(days=1)
    if not rows:
        raise ValueError("Empty holiday calendar")
    ids = tuple(admin_ids)
    if any(
        type(i) is not int
        or not conn.execute(
            "SELECT 1 FROM staff_periods WHERE employee_id=? AND role='ADMIN'", (i,)
        ).fetchone()
        for i in ids
    ):
        raise ValueError("Each admin_ids entry must identify an existing ADMIN period")
    with transaction(conn):
        conn.executemany(
            "INSERT INTO holidays(day,name,holiday_group) VALUES(?,?,?) ON CONFLICT(day) DO UPDATE SET name=excluded.name,holiday_group=excluded.holiday_group",
            rows.values(),
        )
        conn.executemany(
            "UPDATE staff_periods SET admin_holiday_support=1 WHERE employee_id=? AND role='ADMIN'",
            [(i,) for i in ids],
        )
        if recalculate_standards:
            for month in range(1, 13):
                quota = sum(
                    date(year, month, d).weekday() < 5
                    and not conn.execute(
                        "SELECT 1 FROM holidays WHERE day=?",
                        (date(year, month, d).isoformat(),),
                    ).fetchone()
                    for d in range(1, monthrange(year, month)[1] + 1)
                )
                conn.execute(
                    "UPDATE months SET standard_work=? WHERE month=?",
                    (quota, f"{year}-{month:02d}"),
                )
    return {
        "dates": len(rows),
        "groups": len(groups),
        "admin_ids": list(ids),
        "recalculated_standards": recalculate_standards,
    }
