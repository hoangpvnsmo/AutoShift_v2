PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS web_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
 name TEXT NOT NULL, password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('admin','employee','viewer')),
 employee_id INTEGER, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
 csrf TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS years (
 year INTEGER PRIMARY KEY, context_json TEXT NOT NULL,
 base_revision_id INTEGER, current_revision_id INTEGER,
 generation INTEGER NOT NULL DEFAULT 0, demo INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS month_versions (
 id INTEGER PRIMARY KEY, month TEXT NOT NULL, digest TEXT NOT NULL,
 schedule_json TEXT NOT NULL, created_at TEXT NOT NULL, created_by TEXT NOT NULL,
 UNIQUE(month,digest)
);
CREATE TABLE IF NOT EXISTS month_records (
 id INTEGER PRIMARY KEY, month TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('approved','official')),
 version_id INTEGER NOT NULL REFERENCES month_versions(id),
 approved_version_id INTEGER REFERENCES month_versions(id),
 replaces_id INTEGER REFERENCES month_records(id),
 created_at TEXT NOT NULL, created_by TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
 filename TEXT, file_digest TEXT, file_data BLOB,
 display_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS month_records_month ON month_records(month,id);
CREATE TABLE IF NOT EXISTS year_revisions (
 id INTEGER PRIMARY KEY, year INTEGER NOT NULL REFERENCES years(year),
 parent_id INTEGER REFERENCES year_revisions(id), workflow TEXT NOT NULL,
 name TEXT NOT NULL, created_at TEXT NOT NULL, created_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revision_months (
 revision_id INTEGER NOT NULL REFERENCES year_revisions(id), month TEXT NOT NULL,
 version_id INTEGER NOT NULL REFERENCES month_versions(id), PRIMARY KEY(revision_id,month)
);
CREATE TABLE IF NOT EXISTS month_states (
 month TEXT PRIMARY KEY, draft_id INTEGER REFERENCES month_versions(id),
 draft_source_id INTEGER REFERENCES month_versions(id), draft_job_id INTEGER,
 published_id INTEGER REFERENCES month_versions(id), approved_id INTEGER REFERENCES month_versions(id),
 execution_id INTEGER REFERENCES month_versions(id), visible_id INTEGER REFERENCES month_versions(id),
 official_record_id INTEGER REFERENCES month_records(id),
 visible_kind TEXT NOT NULL DEFAULT 'year', visible_status TEXT NOT NULL DEFAULT 'planned',
 repair_status TEXT NOT NULL DEFAULT 'draft', request_generation INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS registrations (
 month TEXT NOT NULL, day TEXT NOT NULL, employee_id INTEGER NOT NULL,
 code TEXT CHECK(code IN ('BKD','CT','DT','OFF') OR code IS NULL),
 updated_by TEXT NOT NULL, PRIMARY KEY(day,employee_id)
);
CREATE TABLE IF NOT EXISTS jobs (
 id INTEGER PRIMARY KEY, workflow TEXT NOT NULL, year INTEGER NOT NULL, month TEXT,
 status TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
 finished_at TEXT, log TEXT NOT NULL DEFAULT '', request_json TEXT NOT NULL,
 source_generation INTEGER NOT NULL, request_generation INTEGER NOT NULL DEFAULT 0,
 source_months_json TEXT NOT NULL DEFAULT '{}',
 result_id INTEGER, result_context_patch TEXT NOT NULL DEFAULT '{}',
 report_json TEXT NOT NULL DEFAULT '{}', applied INTEGER NOT NULL DEFAULT 0, pid INTEGER
);
CREATE TABLE IF NOT EXISTS settings (workflow TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS personnel_changes (
 id INTEGER PRIMARY KEY, year INTEGER NOT NULL, effective_from TEXT NOT NULL,
 employee_id INTEGER NOT NULL, payload_json TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'pending', created_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS extra_tasks (
 id INTEGER PRIMARY KEY, year INTEGER NOT NULL, employee_id INTEGER NOT NULL,
 day TEXT NOT NULL, minutes INTEGER NOT NULL CHECK(minutes>0), description TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('draft','confirmed','cancelled')), created_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, actor TEXT NOT NULL,
 action TEXT NOT NULL, month TEXT, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS swap_requests (
 id INTEGER PRIMARY KEY, month TEXT NOT NULL, day TEXT NOT NULL,
 first_employee INTEGER NOT NULL, second_employee INTEGER NOT NULL,
 source_version_id INTEGER NOT NULL REFERENCES month_versions(id),
 status TEXT NOT NULL DEFAULT 'pending', created_by TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS immutable_month_update BEFORE UPDATE ON month_versions
 BEGIN SELECT RAISE(ABORT,'immutable month version'); END;
-- Deletion is reserved for the explicit, confirmed clear-year transaction.
CREATE TRIGGER IF NOT EXISTS immutable_revision_update BEFORE UPDATE ON year_revisions
 BEGIN SELECT RAISE(ABORT,'immutable year revision'); END;
CREATE TRIGGER IF NOT EXISTS immutable_month_record_update BEFORE UPDATE ON month_records
 BEGIN SELECT RAISE(ABORT,'immutable month record'); END;
