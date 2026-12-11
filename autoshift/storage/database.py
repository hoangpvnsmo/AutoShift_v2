"""Connection, initialization and transaction management only."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")
EXPECTED_TABLES = frozenset(
    """employees staff_periods rule_profiles months monthly_quotas
staffing_demands holidays requests overtime_entries boundary_seeds input_snapshots
solver_runs schedule_versions assignments annual_revisions revision_months audit_events""".split()
)


def connect(path: str | Path) -> sqlite3.Connection:
    """Enable FK checks on every connection (SQLite does not do so by default)."""
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def table_names(conn):
    return {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def require_schema(conn):
    # Do not initialize/alter a legacy or earlier prototype DB by accident.
    columns = {r[1] for r in conn.execute("PRAGMA table_info(staff_periods)")}
    if (
        table_names(conn) != EXPECTED_TABLES
        or conn.execute("PRAGMA user_version").fetchone()[0] != 1
        or not {"can_night", "can_morning", "can_afternoon"} <= columns
    ):
        raise ValueError(
            "Not a Step 01 database. Use a new DB file; no migration is provided."
        )


def initialize(conn):
    if table_names(conn):
        require_schema(conn)
        with conn:
            if "admin_holiday_support" not in {
                v[1] for v in conn.execute("PRAGMA table_info(staff_periods)")
            }:
                conn.execute(
                    "ALTER TABLE staff_periods ADD COLUMN admin_holiday_support INTEGER NOT NULL DEFAULT 0 CHECK(admin_holiday_support IN (0,1))"
                )
            if "holiday_group" not in {
                v[1] for v in conn.execute("PRAGMA table_info(holidays)")
            }:
                conn.execute("ALTER TABLE holidays ADD COLUMN holiday_group TEXT")
        return
    try:
        conn.executescript(
            "BEGIN;\n" + SCHEMA.read_text(encoding="utf-8") + "\nCOMMIT;"
        )
    except Exception:
        conn.rollback()
        raise
    require_schema(conn)


@contextmanager
def transaction(conn):
    """Commit all changes together, or roll them all back on failure."""
    with conn:
        yield conn
