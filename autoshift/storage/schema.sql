PRAGMA foreign_keys = ON;
-- Step 01: fresh database only. One code per person/day is a provisional assumption.
CREATE TABLE IF NOT EXISTS employees (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL CHECK(length(trim(name))>0)
);
CREATE TABLE IF NOT EXISTS staff_periods (
 id INTEGER PRIMARY KEY, employee_id INTEGER NOT NULL REFERENCES employees(id),
 starts_on TEXT NOT NULL, ends_before TEXT, role TEXT NOT NULL CHECK(role IN ('SHIFT','ADMIN','INACTIVE')),
 leader INTEGER NOT NULL DEFAULT 0 CHECK(leader IN (0,1)),
 can_night INTEGER NOT NULL DEFAULT 0 CHECK(can_night IN (0,1)),
 can_morning INTEGER NOT NULL DEFAULT 0 CHECK(can_morning IN (0,1)),
 can_afternoon INTEGER NOT NULL DEFAULT 0 CHECK(can_afternoon IN (0,1)),
 admin_holiday_support INTEGER NOT NULL DEFAULT 0 CHECK(admin_holiday_support IN (0,1)),
 admin_support INTEGER NOT NULL DEFAULT 0 CHECK(admin_support IN (0,1)),
 CHECK(ends_before IS NULL OR ends_before>starts_on),
 CHECK(role='ADMIN' OR admin_support=0),
 CHECK(role<>'ADMIN' OR admin_support=1 OR (can_night=0 AND can_morning=0 AND can_afternoon=0)),
 CHECK(role<>'INACTIVE' OR (leader=0 AND can_night=0 AND can_morning=0 AND can_afternoon=0)),
 UNIQUE(employee_id,starts_on)
);
CREATE TRIGGER IF NOT EXISTS staff_no_overlap_insert BEFORE INSERT ON staff_periods
WHEN EXISTS(SELECT 1 FROM staff_periods p WHERE p.employee_id=NEW.employee_id
 AND p.starts_on<coalesce(NEW.ends_before,'9999-12-31') AND NEW.starts_on<coalesce(p.ends_before,'9999-12-31'))
BEGIN SELECT RAISE(ABORT,'overlapping staff periods'); END;
CREATE TRIGGER IF NOT EXISTS staff_no_overlap_update BEFORE UPDATE ON staff_periods
WHEN EXISTS(SELECT 1 FROM staff_periods p WHERE p.employee_id=NEW.employee_id AND p.id<>OLD.id
 AND p.starts_on<coalesce(NEW.ends_before,'9999-12-31') AND NEW.starts_on<coalesce(p.ends_before,'9999-12-31'))
BEGIN SELECT RAISE(ABORT,'overlapping staff periods'); END;
CREATE TABLE IF NOT EXISTS rule_profiles (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
 config_json TEXT NOT NULL CHECK(json_valid(config_json)), UNIQUE(name,revision)
);
CREATE TABLE IF NOT EXISTS months (
 month TEXT PRIMARY KEY CHECK(length(month)=7 AND substr(month,6,2) BETWEEN '01' AND '12'),
 rule_profile_id INTEGER NOT NULL REFERENCES rule_profiles(id), standard_work INTEGER NOT NULL CHECK(standard_work>=0),
 v0_id INTEGER, v1_id INTEGER, v2_id INTEGER,
 v1_approved_at TEXT, v1_approved_by TEXT,
 FOREIGN KEY(v0_id,month) REFERENCES schedule_versions(id,month),
 FOREIGN KEY(v1_id,month) REFERENCES schedule_versions(id,month),
 FOREIGN KEY(v2_id,month) REFERENCES schedule_versions(id,month),
 CHECK((v1_approved_at IS NULL AND v1_approved_by IS NULL AND v2_id IS NULL) OR (v1_approved_at IS NOT NULL AND v1_approved_by IS NOT NULL AND v1_id IS NOT NULL AND v2_id IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS monthly_quotas (
 month TEXT NOT NULL REFERENCES months(month), employee_id INTEGER NOT NULL REFERENCES employees(id),
 standard_work INTEGER NOT NULL CHECK(standard_work>=0), PRIMARY KEY(month,employee_id)
);
CREATE TABLE IF NOT EXISTS staffing_demands (
 day TEXT NOT NULL, shift INTEGER NOT NULL CHECK(shift BETWEEN 1 AND 3),
 min_staff INTEGER NOT NULL CHECK(min_staff>=1), min_leaders INTEGER NOT NULL CHECK(min_leaders BETWEEN 0 AND min_staff),
 exact_staff INTEGER CHECK(exact_staff IS NULL OR exact_staff>=min_staff), PRIMARY KEY(day,shift)
);
CREATE TABLE IF NOT EXISTS holidays (day TEXT PRIMARY KEY, name TEXT NOT NULL, holiday_group TEXT);
CREATE TABLE IF NOT EXISTS requests (
 id INTEGER PRIMARY KEY, employee_id INTEGER NOT NULL REFERENCES employees(id), day TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('FIXED','LOCK','PREFER','AVOID')),
 code TEXT NOT NULL CHECK(code IN ('1','2','3','CT','DT','BKD','OFF','T','WORK')),
 weight INTEGER NOT NULL DEFAULT 1 CHECK(weight BETWEEN 1 AND 10),
 status TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN ('DRAFT','SUBMITTED','APPROVED','APPLIED','REJECTED','CANCELLED')),
 reason TEXT NOT NULL DEFAULT '', CHECK(kind NOT IN ('FIXED','LOCK') OR code<>'WORK')
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_hard_request ON requests(employee_id,day) WHERE kind IN ('FIXED','LOCK') AND status NOT IN ('REJECTED','CANCELLED');
CREATE INDEX IF NOT EXISTS requests_day ON requests(day);
CREATE TABLE IF NOT EXISTS overtime_entries (
 id INTEGER PRIMARY KEY, employee_id INTEGER NOT NULL REFERENCES employees(id), day TEXT NOT NULL,
 minutes INTEGER NOT NULL CHECK(minutes>0), description TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('DRAFT','CONFIRMED','CANCELLED')),
 confirmed_by TEXT, confirmed_at TEXT,
 CHECK(status<>'CONFIRMED' OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS boundary_seeds (
 employee_id INTEGER NOT NULL REFERENCES employees(id), day TEXT NOT NULL,
 code TEXT NOT NULL CHECK(code IN ('1','2','3','CT','DT','BKD','OFF','T')), PRIMARY KEY(employee_id,day)
);
CREATE TABLE IF NOT EXISTS input_snapshots (
 id INTEGER PRIMARY KEY, digest TEXT NOT NULL UNIQUE, payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS solver_runs (
 id INTEGER PRIMARY KEY, mode TEXT NOT NULL CHECK(mode IN ('FRESH','ANNUAL','REPAIR','ROLLING','REPLAN','SWAP')),
 snapshot_id INTEGER NOT NULL REFERENCES input_snapshots(id), status TEXT NOT NULL CHECK(status IN ('QUEUED','RUNNING','FEASIBLE','OPTIMAL','FAILED','CANCELLED','UNKNOWN','INFEASIBLE','MODEL_INVALID')),
 policy_json TEXT NOT NULL CHECK(json_valid(policy_json)), result_json TEXT CHECK(result_json IS NULL OR json_valid(result_json)),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS schedule_versions (
 id INTEGER PRIMARY KEY, month TEXT NOT NULL REFERENCES months(month),
 kind TEXT NOT NULL CHECK(kind IN ('V0','V1','V2')), parent_id INTEGER,
 snapshot_id INTEGER NOT NULL REFERENCES input_snapshots(id), run_id INTEGER REFERENCES solver_runs(id),
 sealed INTEGER NOT NULL DEFAULT 0 CHECK(sealed IN (0,1)),
 report_json TEXT NOT NULL CHECK(json_valid(report_json)), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(id,month), FOREIGN KEY(parent_id,month) REFERENCES schedule_versions(id,month)
);
CREATE TABLE IF NOT EXISTS assignments (
 version_id INTEGER NOT NULL REFERENCES schedule_versions(id), employee_id INTEGER NOT NULL REFERENCES employees(id),
 day TEXT NOT NULL, code TEXT NOT NULL CHECK(code IN ('1','2','3','CT','DT','BKD','OFF','T')),
 PRIMARY KEY(version_id,employee_id,day)
);
CREATE TABLE IF NOT EXISTS annual_revisions (
 id INTEGER PRIMARY KEY, year INTEGER NOT NULL, number INTEGER NOT NULL CHECK(number>=0),
 parent_id INTEGER REFERENCES annual_revisions(id), run_id INTEGER REFERENCES solver_runs(id),
 effective_on TEXT NOT NULL, reason TEXT NOT NULL, approved_by TEXT NOT NULL,
 sealed INTEGER NOT NULL DEFAULT 0 CHECK(sealed IN (0,1)), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(year,number)
);
CREATE TABLE IF NOT EXISTS revision_months (
 revision_id INTEGER NOT NULL REFERENCES annual_revisions(id), month TEXT NOT NULL REFERENCES months(month), version_id INTEGER NOT NULL,
 PRIMARY KEY(revision_id,month), FOREIGN KEY(version_id,month) REFERENCES schedule_versions(id,month)
);
CREATE TABLE IF NOT EXISTS audit_events (
 id INTEGER PRIMARY KEY, action TEXT NOT NULL, actor TEXT NOT NULL, entity_type TEXT NOT NULL, entity_id TEXT NOT NULL,
 payload_json TEXT NOT NULL CHECK(json_valid(payload_json)), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- Immutable evidence and published grids. All writes must also pass application validation.
CREATE TRIGGER IF NOT EXISTS no_update_snapshot BEFORE UPDATE ON input_snapshots BEGIN SELECT RAISE(ABORT,'immutable snapshot'); END;
CREATE TRIGGER IF NOT EXISTS no_delete_snapshot BEFORE DELETE ON input_snapshots BEGIN SELECT RAISE(ABORT,'immutable snapshot'); END;
CREATE TRIGGER IF NOT EXISTS no_update_rules BEFORE UPDATE ON rule_profiles BEGIN SELECT RAISE(ABORT,'immutable rule profile'); END;
CREATE TRIGGER IF NOT EXISTS no_delete_rules BEFORE DELETE ON rule_profiles BEGIN SELECT RAISE(ABORT,'immutable rule profile'); END;
CREATE TRIGGER IF NOT EXISTS version_seal_only BEFORE UPDATE ON schedule_versions
WHEN OLD.sealed=1 OR NEW.sealed<>1 OR NEW.id<>OLD.id OR NEW.month<>OLD.month OR NEW.kind<>OLD.kind OR NEW.parent_id IS NOT OLD.parent_id OR NEW.snapshot_id<>OLD.snapshot_id OR NEW.run_id IS NOT OLD.run_id OR NEW.report_json<>OLD.report_json OR NEW.created_at<>OLD.created_at
BEGIN SELECT RAISE(ABORT,'immutable schedule version'); END;
CREATE TRIGGER IF NOT EXISTS version_no_delete BEFORE DELETE ON schedule_versions BEGIN SELECT RAISE(ABORT,'immutable schedule version'); END;
CREATE TRIGGER IF NOT EXISTS assignment_insert_guard BEFORE INSERT ON assignments
WHEN NOT EXISTS(SELECT 1 FROM schedule_versions v WHERE v.id=NEW.version_id AND v.sealed=0 AND v.month=substr(NEW.day,1,7))
BEGIN SELECT RAISE(ABORT,'sealed version or wrong month'); END;
CREATE TRIGGER IF NOT EXISTS assignment_no_update BEFORE UPDATE ON assignments BEGIN SELECT RAISE(ABORT,'immutable assignment'); END;
CREATE TRIGGER IF NOT EXISTS assignment_no_delete BEFORE DELETE ON assignments BEGIN SELECT RAISE(ABORT,'immutable assignment'); END;
CREATE TRIGGER IF NOT EXISTS month_pointer_guard BEFORE UPDATE OF v0_id,v1_id,v2_id ON months
WHEN (NEW.v0_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM schedule_versions WHERE id=NEW.v0_id AND month=NEW.month AND kind='V0' AND sealed=1))
 OR (NEW.v1_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM schedule_versions WHERE id=NEW.v1_id AND month=NEW.month AND kind='V1' AND sealed=1))
 OR (NEW.v2_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM schedule_versions WHERE id=NEW.v2_id AND month=NEW.month AND kind='V2' AND sealed=1))
BEGIN SELECT RAISE(ABORT,'wrong version pointer'); END;
CREATE TRIGGER IF NOT EXISTS month_empty_insert BEFORE INSERT ON months WHEN NEW.v0_id IS NOT NULL OR NEW.v1_id IS NOT NULL OR NEW.v2_id IS NOT NULL BEGIN SELECT RAISE(ABORT,'initialize month without pointers'); END;
CREATE TRIGGER IF NOT EXISTS revision_insert_guard BEFORE INSERT ON revision_months
WHEN NOT EXISTS(SELECT 1 FROM annual_revisions r JOIN schedule_versions v ON v.id=NEW.version_id WHERE r.id=NEW.revision_id AND r.sealed=0 AND CAST(substr(NEW.month,1,4) AS INTEGER)=r.year AND v.kind='V0' AND v.sealed=1 AND v.month=NEW.month)
BEGIN SELECT RAISE(ABORT,'invalid revision member'); END;
CREATE TRIGGER IF NOT EXISTS revision_seal_only BEFORE UPDATE ON annual_revisions
WHEN OLD.sealed=1 OR NEW.sealed<>1 OR NEW.id<>OLD.id OR NEW.year<>OLD.year OR NEW.number<>OLD.number OR NEW.parent_id IS NOT OLD.parent_id OR NEW.run_id IS NOT OLD.run_id OR NEW.effective_on<>OLD.effective_on OR NEW.reason<>OLD.reason OR NEW.approved_by<>OLD.approved_by OR NEW.created_at<>OLD.created_at OR (SELECT count(*) FROM revision_months WHERE revision_id=OLD.id)<>12
BEGIN SELECT RAISE(ABORT,'immutable or incomplete annual revision'); END;
CREATE TRIGGER IF NOT EXISTS revision_no_delete BEFORE DELETE ON annual_revisions BEGIN SELECT RAISE(ABORT,'immutable revision'); END;
CREATE TRIGGER IF NOT EXISTS revision_member_no_update BEFORE UPDATE ON revision_months BEGIN SELECT RAISE(ABORT,'immutable revision member'); END;
CREATE TRIGGER IF NOT EXISTS revision_member_no_delete BEFORE DELETE ON revision_months BEGIN SELECT RAISE(ABORT,'immutable revision member'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
-- V1 approved is frozen. An explicit reopen workflow is not implemented in step 01.
CREATE TRIGGER IF NOT EXISTS approved_v1_guard BEFORE UPDATE ON months
WHEN OLD.v1_approved_at IS NOT NULL AND (
 NEW.v1_id IS NOT OLD.v1_id OR NEW.v1_approved_at IS NOT OLD.v1_approved_at
 OR NEW.v1_approved_by IS NOT OLD.v1_approved_by OR NEW.v0_id IS NOT OLD.v0_id)
BEGIN SELECT RAISE(ABORT,'approved month is frozen'); END;
CREATE TRIGGER IF NOT EXISTS month_no_delete_approved BEFORE DELETE ON months
WHEN OLD.v1_approved_at IS NOT NULL
BEGIN SELECT RAISE(ABORT,'approved month is frozen'); END;
CREATE TRIGGER IF NOT EXISTS version_start_unsealed BEFORE INSERT ON schedule_versions
WHEN NEW.sealed<>0 BEGIN SELECT RAISE(ABORT,'new version must be unsealed'); END;
CREATE TRIGGER IF NOT EXISTS revision_start_unsealed BEFORE INSERT ON annual_revisions
WHEN NEW.sealed<>0 BEGIN SELECT RAISE(ABORT,'new revision must be unsealed'); END;
PRAGMA user_version=1;
