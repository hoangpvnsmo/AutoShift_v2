"""Small SQLite persistence layer. No FastAPI and no scheduling rules."""

from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from pathlib import Path
import json
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
LOCAL_TZ = timezone(timedelta(hours=7))


def now():
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")


def encode(value):
    from autoshift.snapshots import json_default

    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=json_default,
        allow_nan=False,
    )


def decode(value):
    return json.loads(value)


def roster(value):
    return {d: {int(i): c for i, c in row.items()} for d, row in value.items()}


class Store:
    def __init__(self, path):
        self.path = Path(path).resolve()

    @contextmanager
    def connection(self, *, write=False):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(
                Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
            )
            columns = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
            if "source_months_json" not in columns:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN source_months_json TEXT NOT NULL DEFAULT '{}'"
                )
            state_columns = {r[1] for r in conn.execute("PRAGMA table_info(month_states)")}
            if "official_record_id" not in state_columns:
                conn.execute(
                    "ALTER TABLE month_states ADD COLUMN official_record_id INTEGER REFERENCES month_records(id)"
                )
            old = conn.execute(
                "SELECT value FROM web_meta WHERE key='schema_version'"
            ).fetchone()
            if old and old[0] not in ("1", "2"):
                raise ValueError("Unsupported web database version")
            conn.execute(
                "INSERT INTO web_meta VALUES('schema_version','2') "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
            )
            conn.execute(
                "INSERT INTO month_records(month,kind,version_id,created_at,created_by,note) "
                "SELECT s.month,'approved',s.approved_id,?,'system',? FROM month_states s "
                "WHERE s.approved_id IS NOT NULL AND NOT EXISTS "
                "(SELECT 1 FROM month_records r WHERE r.month=s.month AND r.kind='approved' AND r.version_id=s.approved_id)",
                (now(), "Bản chốt có sẵn trước khi bổ sung lịch sử"),
            )

    @staticmethod
    def one(conn, sql, args=()):
        row = conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    @staticmethod
    def all(conn, sql, args=()):
        return [dict(r) for r in conn.execute(sql, args)]

    def year(self, conn, year):
        result = self.one(conn, "SELECT * FROM years WHERE year=?", (year,))
        if not result:
            raise ValueError("Năm này chưa được khởi tạo.")
        return result

    def state(self, conn, month):
        return self.one(conn, "SELECT * FROM month_states WHERE month=?", (month,)) or {
            "month": month,
            "draft_id": None,
            "draft_source_id": None,
            "draft_job_id": None,
            "published_id": None,
            "approved_id": None,
            "execution_id": None,
            "official_record_id": None,
            "visible_id": None,
            "visible_kind": "year",
            "visible_status": "planned",
            "repair_status": "draft",
            "request_generation": 0,
        }

    def month_map(self, conn, revision_id):
        if not revision_id:
            return {}
        return {
            r["month"]: r["version_id"]
            for r in self.all(
                conn,
                "SELECT month,version_id FROM revision_months WHERE revision_id=?",
                (revision_id,),
            )
        }

    def version(self, conn, version_id):
        row = self.one(conn, "SELECT * FROM month_versions WHERE id=?", (version_id,))
        if not row:
            raise ValueError("Chưa có lịch cho tháng được chọn.")
        return row, roster(decode(row["schedule_json"]))

    def record(self, conn, record_id, *, include_file=False):
        columns = (
            "id,month,kind,version_id,approved_version_id,replaces_id,"
            "created_at,created_by,note,filename,file_digest,display_json"
        )
        if include_file:
            columns += ",file_data"
        row = self.one(conn, f"SELECT {columns} FROM month_records WHERE id=?", (record_id,))
        if not row:
            raise ValueError("Không tìm thấy bản lịch đã lưu.")
        return row

    def save_month(self, conn, month, schedule, actor):
        content = encode({d: r for d, r in schedule.items() if d[:7] == month})
        digest = sha256(content.encode()).hexdigest()
        conn.execute(
            "INSERT OR IGNORE INTO month_versions(month,digest,schedule_json,created_at,created_by) "
            "VALUES(?,?,?,?,?)",
            (month, digest, content, now(), actor),
        )
        return conn.execute(
            "SELECT id FROM month_versions WHERE month=? AND digest=?", (month, digest)
        ).fetchone()[0]

    def save_year(self, conn, year, schedule, actor, workflow, name, parent_id=None):
        months = sorted({d[:7] for d in schedule})
        if months != [f"{year}-{m:02}" for m in range(1, 13)]:
            raise ValueError("Lịch năm phải có đủ 12 tháng.")
        rid = conn.execute(
            "INSERT INTO year_revisions(year,parent_id,workflow,name,created_at,created_by) "
            "VALUES(?,?,?,?,?,?)",
            (year, parent_id, workflow, name, now(), actor),
        ).lastrowid
        for month in months:
            vid = self.save_month(conn, month, schedule, actor)
            conn.execute("INSERT INTO revision_months VALUES(?,?,?)", (rid, month, vid))
        return rid

    def compose(self, conn, year, *, operational=True):
        """Compose business input only; display-only schedules never enter here."""
        data = self.year(conn, year)
        mapping = self.month_map(conn, data["current_revision_id"])
        if operational:
            for month in list(mapping):
                state = self.state(conn, month)
                source = state["approved_id"] or state["published_id"]
                if source:
                    mapping[month] = source
        schedule = {}
        for vid in mapping.values():
            schedule.update(self.version(conn, vid)[1])
        return data, mapping, schedule

    def event(self, conn, actor, action, month=None, detail=""):
        conn.execute(
            "INSERT INTO events(created_at,actor,action,month,detail) VALUES(?,?,?,?,?)",
            (now(), actor, action, month, detail),
        )
