export type Page =
  | "schedule"
  | "monthly"
  | "annual"
  | "personnel"
  | "settings"
  | "overtime"
  | "history";
export type Workflow =
  | "annual"
  | "year_balance"
  | "replan"
  | "repair"
  | "tet_repair";
export type Code = "1" | "2" | "3" | "T" | "CT" | "DT" | "BKD" | "OFF";
export type Roster = Record<string, Record<string, Code>>;
export interface User {
  id: number;
  username: string;
  name: string;
  role: "admin" | "employee" | "viewer";
  employee_id: number | null;
}
export interface Person {
  id: number;
  employee_id?: number;
  name: string;
  role: "SHIFT" | "ADMIN" | "INACTIVE";
  leader: boolean;
  can_night: boolean;
  can_morning: boolean;
  can_afternoon: boolean;
  admin_support: boolean;
  admin_holiday_support: boolean;
  starts_on?: string;
  ends_before?: string | null;
}
export interface Registration {
  day: string;
  employee_id: number;
  code: Code | null;
}
export interface MonthState {
  month: string;
  draft_id: number | null;
  draft_source_id: number | null;
  draft_job_id: number | null;
  published_id: number | null;
  approved_id: number | null;
  execution_id: number | null;
  official_record_id: number | null;
  visible_id: number | null;
  visible_kind: string;
  visible_status: string;
  repair_status: string;
  request_generation: number;
  planned?: boolean;
  registration_count?: number;
}
export interface Statistics {
  month?: string;
  employee_id: number;
  name: string;
  basic_work: number;
  standard_work: number | null;
  holiday_work: number;
  past_work: number;
  future_work: number;
  counts: Record<string, number>;
  shift_ot_minutes: number;
  task_ot_minutes: number;
  q: number;
  quota_complete?: boolean;
}
export interface MonthView {
  official?: MonthRecord & { based_on_current_approved: boolean };
  display_fallback?: boolean;
  draft_ready: boolean;
  year: number;
  month: string;
  version_id: number | null;
  kind: string;
  status: string;
  demo: boolean;
  days: {
    date: string;
    day: number;
    weekday: number;
    holiday: string | null;
  }[];
  employees: Person[];
  schedule: Roster;
  before: Roster;
  registrations: Registration[];
  statistics: Statistics[];
  state: MonthState;
  generation: number;
  statistics_warning?: string;
}
export interface MonthRecord {
  id: number;
  kind: "approved" | "official";
  version_id: number;
  approved_version_id: number | null;
  created_at: string;
  created_by: string;
  filename: string | null;
  note: string;
  current: boolean;
}
export interface OfficialPreview extends MonthView {
  filename: string;
  source_approved_id: number;
  expected_record_id: number | null;
  changed_cells: number;
}
export interface Revision {
  id: number;
  year: number;
  workflow: string;
  name: string;
  created_at: string;
  created_by: string;
}
export interface YearSummary {
  year: number;
  demo: boolean;
  generation: number;
  base_revision_id: number | null;
  current_revision_id: number | null;
  months: MonthState[];
  revisions: Revision[];
}
export interface Job {
  id: number;
  workflow: Workflow;
  year: number;
  month: string | null;
  status: string;
  actor: string;
  created_at: string;
  finished_at: string | null;
  result_id: number | null;
  applied: boolean;
  log?: string;
  report?: {
    validation?: { valid: boolean };
    changed_cells?: number;
    changed_months?: string[];
    solver_status?: string;
    message?: string;
    objective_order?: string[];
  };
}
export interface PersonnelData {
  people: Person[];
  pending: {
    id: number;
    effective_from: string;
    person: Person & { employee_id: number };
  }[];
  accounts: (User & { active: number })[];
}
export interface ExtraTask {
  id: number | null;
  employee_id: number;
  day: string;
  minutes: number;
  description: string;
  status: string;
  created_by: string;
}
export interface WorkflowConfig {
  parameters: Record<string, number | boolean>;
  order: string[];
  available: { id: string; name: string; description: string }[];
  limits: Record<string, [number, number] | null>;
}
export interface CalendarConfig {
  holidays: { day: string; name: string }[];
  core_days: string[];
  rules: Record<string, unknown>;
}
