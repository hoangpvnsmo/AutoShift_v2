"""Read/write input data. No solver or schedule publication logic here.
Each write is one transaction; call methods outside other write transactions.
"""

import json
from contextlib import contextmanager
from datetime import date
from .database import require_schema, transaction


def _day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Use date YYYY-MM-DD")
    return value


def _month(value):
    _day(value + "-01")
    return value


def _integer(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"Expected integer >= {minimum}")
    return value


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Text cannot be empty")
    return value.strip()


class Repository:
    def __init__(self, conn):
        require_schema(conn)
        self.conn = conn

    def _one(self, sql, args=()):
        row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row is not None else None

    def _all(self, sql, args=()):
        return [dict(row) for row in self.conn.execute(sql, args)]

    def _write(self, sql, args=()):
        with transaction(self.conn):
            return self.conn.execute(sql, args).lastrowid

    def _update_one(self, sql, args=()):
        with transaction(self.conn):
            if self.conn.execute(sql, args).rowcount != 1:
                raise ValueError("Record not found or update not permitted")

    # 1. Employees and effective-dated permissions
    def add_employee(self, employee_id, name):
        self._write(
            "INSERT INTO employees(id,name) VALUES (?,?)",
            (_integer(employee_id, 1), _text(name)),
        )

    def rename_employee(self, employee_id, name):
        self._update_one(
            "UPDATE employees SET name=? WHERE id=?", (_text(name), employee_id)
        )

    def list_employees(self):
        return self._all("SELECT * FROM employees ORDER BY id")

    def add_staff_period(
        self,
        employee_id,
        starts_on,
        ends_before,
        *,
        role,
        leader=False,
        can_night=False,
        can_morning=False,
        can_afternoon=False,
        admin_support=False,
    ):
        values = (leader, can_night, can_morning, can_afternoon, admin_support)
        if not all(type(v) is bool for v in values):
            raise ValueError("Permissions must be boolean")
        return self._write(
            """INSERT INTO staff_periods
            (employee_id,starts_on,ends_before,role,leader,can_night,can_morning,
             can_afternoon,admin_support) VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                employee_id,
                _day(starts_on),
                _day(ends_before) if ends_before is not None else None,
                role,
                *map(int, values),
            ),
        )

    def set_admin_holiday_support(self, employee_id, enabled):
        """Set holiday permission on configured ADMIN periods; ordinary permission unchanged."""
        if type(enabled) is not bool:
            raise ValueError("Explicit boolean required")
        return self._write(
            "UPDATE staff_periods SET admin_holiday_support=? WHERE employee_id=? AND role='ADMIN'",
            (int(enabled), employee_id),
        )

    def staff_on(self, day):
        day = _day(day)
        return self._all(
            """SELECT p.*, e.name FROM staff_periods p
            JOIN employees e ON e.id=p.employee_id
            WHERE p.starts_on<=? AND (p.ends_before IS NULL OR p.ends_before>?)
            ORDER BY p.employee_id""",
            (day, day),
        )

    def staff_history(self, employee_id):
        return self._all(
            "SELECT * FROM staff_periods WHERE employee_id=? ORDER BY starts_on",
            (employee_id,),
        )

    def change_staff(self, employee_id, effective_on, **changes):
        """Change within an existing period; retain all subsequent periods.
        A change on the first day updates that period; otherwise split it.
        Historical schedule snapshots are not modified. Not a REPLAN workflow.
        """
        day = _day(effective_on)
        fields = (
            "role",
            "leader",
            "can_night",
            "can_morning",
            "can_afternoon",
            "admin_support",
        )
        if not changes or set(changes) - set(fields):
            raise ValueError("Invalid staff change fields")
        if any(type(v) is not bool for k, v in changes.items() if k != "role"):
            raise ValueError("Permissions must be boolean")
        with transaction(self.conn):
            # Acquire SQLite writer lock before reading the period.
            self.conn.execute("BEGIN IMMEDIATE")
            old = self._one(
                """SELECT * FROM staff_periods WHERE employee_id=?
                AND starts_on<=? AND (ends_before IS NULL OR ends_before>?)""",
                (employee_id, day, day),
            )
            if old is None:
                raise ValueError("No staff period on effective date")
            values = tuple(changes.get(k, old[k]) for k in fields)
            if day == old["starts_on"]:
                self.conn.execute(
                    """UPDATE staff_periods SET role=?,leader=?,can_night=?,
                    can_morning=?,can_afternoon=?,admin_support=? WHERE id=?""",
                    (*values, old["id"]),
                )
            else:
                self.conn.execute(
                    "UPDATE staff_periods SET ends_before=? WHERE id=?",
                    (day, old["id"]),
                )
                self.conn.execute(
                    """INSERT INTO staff_periods(employee_id,starts_on,ends_before,
                    role,leader,can_night,can_morning,can_afternoon,admin_support)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (employee_id, day, old["ends_before"], *values),
                )

    # 2. Rule profiles, month configuration, standard work
    def add_rule_profile(self, name, revision, config):
        if not isinstance(config, dict):
            raise ValueError("Rule config must be a dictionary")
        return self._write(
            "INSERT INTO rule_profiles(name,revision,config_json) VALUES(?,?,?)",
            (
                _text(name),
                _integer(revision, 1),
                json.dumps(config, ensure_ascii=False, allow_nan=False),
            ),
        )

    def set_month(self, month, rule_profile_id, standard_work):
        month = _month(month)
        with transaction(self.conn):
            cursor = self.conn.execute(
                """INSERT INTO months(month,rule_profile_id,standard_work)
                VALUES(?,?,?) ON CONFLICT(month) DO UPDATE SET
                rule_profile_id=excluded.rule_profile_id,standard_work=excluded.standard_work
                WHERE months.v1_approved_at IS NULL""",
                (month, rule_profile_id, _integer(standard_work)),
            )
            if cursor.rowcount != 1:
                raise ValueError("Approved month cannot be reconfigured")

    def month_config(self, month):
        result = self._one(
            """SELECT m.*,r.name AS profile_name,r.revision AS profile_revision,
            r.config_json FROM months m JOIN rule_profiles r ON r.id=m.rule_profile_id
            WHERE m.month=?""",
            (_month(month),),
        )
        if result is None:
            raise ValueError("Month not configured")
        result["rules"] = json.loads(result.pop("config_json"))
        return result

    def set_quota(self, month, employee_id, standard_work):
        month = _month(month)
        with transaction(self.conn):
            self.conn.execute("BEGIN IMMEDIATE")
            if self.month_config(month)["v1_approved_at"] is not None:
                raise ValueError("Approved month cannot be reconfigured")
            self.conn.execute(
                """INSERT INTO monthly_quotas VALUES(?,?,?)
                ON CONFLICT(month,employee_id) DO UPDATE SET standard_work=excluded.standard_work""",
                (month, employee_id, _integer(standard_work)),
            )

    def standard_work(self, month, employee_id):
        row = self._one(
            """SELECT coalesce(q.standard_work,m.standard_work) AS standard_work
            FROM months m CROSS JOIN employees e LEFT JOIN monthly_quotas q
            ON q.month=m.month AND q.employee_id=e.id WHERE m.month=? AND e.id=?""",
            (_month(month), employee_id),
        )
        if row is None:
            raise ValueError("Unknown month or employee")
        return row["standard_work"]

    # 3. Staffing exceptions and holidays
    def set_demand(self, day, shift, min_staff, min_leaders, exact_staff=None):
        self._write(
            """INSERT INTO staffing_demands VALUES(?,?,?,?,?)
            ON CONFLICT(day,shift) DO UPDATE SET min_staff=excluded.min_staff,
            min_leaders=excluded.min_leaders,exact_staff=excluded.exact_staff""",
            (
                _day(day),
                _integer(shift, 1),
                _integer(min_staff, 1),
                _integer(min_leaders),
                None if exact_staff is None else _integer(exact_staff, 1),
            ),
        )

    def demand_on(self, day, shift):
        day = _day(day)
        if type(shift) is not int or shift not in (1, 2, 3):
            raise ValueError("Shift must be 1, 2 or 3")
        row = self._one(
            "SELECT * FROM staffing_demands WHERE day=? AND shift=?", (day, shift)
        )
        if row is not None:
            return row
        config = self.month_config(day[:7])["rules"]
        return {
            "day": day,
            "shift": shift,
            "min_staff": config["default_min_staff"],
            "min_leaders": config["default_min_leaders"],
            "exact_staff": config.get("default_exact_staff"),
        }

    def set_holiday(self, day, name, holiday_group=None):
        self._write(
            "INSERT INTO holidays(day,name,holiday_group) VALUES(?,?,?) ON CONFLICT(day) DO UPDATE SET name=excluded.name,holiday_group=excluded.holiday_group",
            (_day(day), _text(name), holiday_group),
        )

    def holidays_in(self, month):
        return self._all(
            "SELECT * FROM holidays WHERE substr(day,1,7)=? ORDER BY day",
            (_month(month),),
        )

    # 4. Requests: data entry only; approval workflow will be added later.
    def add_request(
        self, employee_id, day, kind, code, *, weight=1, status="DRAFT", reason=""
    ):
        return self._write(
            """INSERT INTO requests(employee_id,day,kind,code,weight,status,reason)
            VALUES(?,?,?,?,?,?,?)""",
            (employee_id, _day(day), kind, code, _integer(weight, 1), status, reason),
        )

    def set_request_status(self, request_id, status):
        self._update_one(
            "UPDATE requests SET status=? WHERE id=?", (status, request_id)
        )

    def requests_in(self, month, *, effective_only=False):
        sql = "SELECT * FROM requests WHERE substr(day,1,7)=?"
        if effective_only:
            sql += " AND status IN ('APPROVED','APPLIED')"
        return self._all(sql + " ORDER BY day,employee_id,id", (_month(month),))

    @contextmanager
    def read_snapshot(self):
        """Read a consistent view, without committing a caller's transaction."""
        own = not self.conn.in_transaction
        if own:
            self.conn.execute("BEGIN")
        try:
            yield
        finally:
            if own:
                self.conn.rollback()

    # 5. Read-only schedule and boundary access (no publication logic).
    def month_version(self, month, kind):
        if kind not in ("V0", "V1", "V2"):
            raise ValueError("Expected V0, V1 or V2")
        return self.month_config(month)[kind.lower() + "_id"]

    def version_assignments(self, version_id):
        version = self._one(
            "SELECT * FROM schedule_versions WHERE id=? AND sealed=1", (version_id,)
        )
        if version is None:
            raise ValueError("Schedule version not found or not sealed")
        return version, self._all(
            "SELECT employee_id,day,code FROM assignments WHERE version_id=? ORDER BY day,employee_id",
            (version_id,),
        )

    def boundary_on(self, day):
        """Return seed rows; never invent OFF for missing history."""
        return self._all(
            "SELECT employee_id,day,code FROM boundary_seeds WHERE day=? ORDER BY employee_id",
            (_day(day),),
        )

    def confirmed_overtime_in(self, month):
        return self._all(
            "SELECT * FROM overtime_entries WHERE substr(day,1,7)=? AND status='CONFIRMED' ORDER BY day,employee_id,id",
            (_month(month),),
        )
