"""Synthetic data only. No actual roster or official holiday calendar."""

from pathlib import Path
import calendar
import json
from datetime import date
from .database import require_schema, transaction


def seed_demo(conn):
    require_schema(conn)
    with transaction(conn):
        if any(
            conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            for table in (
                "employees",
                "months",
                "rule_profiles",
                "holidays",
                "staffing_demands",
            )
        ):
            raise ValueError(
                "Demo requires an empty database. Choose a different --db path."
            )
        conn.executemany(
            "INSERT INTO employees(id,name) VALUES (?,?)",
            [(i, f"Demo {i:02d}") for i in range(1, 22)],
        )
        periods = []
        for i in range(1, 22):
            if i <= 16:
                periods.append(
                    (i, "2027-01-01", None, "SHIFT", int(i <= 6), 1, 1, 1, 0)
                )
            elif i <= 19:
                periods.append((i, "2027-01-01", None, "ADMIN", 0, 1, 1, 1, 1))
            else:
                # Two additional ADMIN can help during April and May only.
                periods.extend(
                    [
                        (i, "2027-01-01", "2027-04-01", "ADMIN", 0, 0, 0, 0, 0),
                        (i, "2027-04-01", "2027-06-01", "ADMIN", 0, 1, 1, 1, 1),
                        (i, "2027-06-01", None, "ADMIN", 0, 0, 0, 0, 0),
                    ]
                )
        conn.executemany(
            """INSERT INTO staff_periods(employee_id,starts_on,ends_before,role,
            leader,can_night,can_morning,can_afternoon,admin_support) VALUES (?,?,?,?,?,?,?,?,?)""",
            periods,
        )
        config = {
            "status": "DEMO_NOT_FINAL",
            "max_consecutive_nights": 3,
            "max_consecutive_shift_days": 5,
            "min_rest_hours": 8,
            "forbidden_transitions": [[3, 1]],
            "admin_holiday_work": False,
            "default_min_staff": 3,
            "default_min_leaders": 1,
            "default_exact_staff": None,
            "shift_hours": None,
        }
        profile = conn.execute(
            "INSERT INTO rule_profiles(name,revision,config_json) VALUES(?,?,?)",
            ("demo", 1, json.dumps(config)),
        ).lastrowid
        # Illustrative weekday count only; no official holidays subtracted.
        for m in range(1, 13):
            quota = sum(
                date(2027, m, d).weekday() < 5
                for d in range(1, calendar.monthrange(2027, m)[1] + 1)
            )
            conn.execute(
                "INSERT INTO months(month,rule_profile_id,standard_work) VALUES(?,?,?)",
                (f"2027-{m:02d}", profile, quota),
            )
        conn.execute(
            "INSERT INTO staffing_demands VALUES(?,?,?,?,?)",
            ("2027-03-15", 2, 4, 1, None),
        )
        conn.executemany(
            "INSERT INTO requests(employee_id,day,kind,code,status,reason) VALUES(?,?,?,?,?,?)",
            [
                (7, "2027-03-15", "FIXED", "DT", "APPROVED", "Demo"),
                (8, "2027-03-16", "FIXED", "CT", "APPROVED", "Demo"),
                (9, "2027-03-17", "FIXED", "BKD", "APPROVED", "Demo"),
            ],
        )


def seed_holidays_2027(conn):
    from .holiday_calendar import import_calendar

    ids = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT employee_id FROM staff_periods WHERE role='ADMIN'"
        )
    ]
    import_calendar(
        conn,
        Path(__file__).resolve().parents[2] / "config/holidays_2027.json",
        admin_ids=ids,
        recalculate_standards=True,
    )
