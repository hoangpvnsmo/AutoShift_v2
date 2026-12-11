"""Check a candidate roster against SchedulingContext, without a DB or Solver.

Schedule format: {ISO date: {employee_id: code}}; one code/day (provisional).
A missing input is different from a violated rule. Both block a PASS.
"""

from .admin_policy import admin_months, ADMIN_WORK
from dataclasses import dataclass, field, asdict
from datetime import date, timedelta
from .definitions import SHIFTS, CODES, active_staff, can_assign_shift, shift_interval


@dataclass(frozen=True)
class Violation:
    rule: str
    message: str
    day: str | None = None
    employee_id: int | None = None
    shift: int | None = None


@dataclass
class ValidationResult:
    errors: list[Violation] = field(default_factory=list)
    blockers: list[Violation] = field(default_factory=list)
    warnings: list[Violation] = field(default_factory=list)

    @property
    def status(self):
        return "FAIL" if self.errors else ("INCOMPLETE" if self.blockers else "PASS")

    @property
    def valid(self):
        return self.status == "PASS"

    def to_dict(self):
        return {"status": self.status, "valid": self.valid, **asdict(self)}


def _offset(day, delta):
    return (date.fromisoformat(day) + timedelta(days=delta)).isoformat()


def validate(
    ctx, schedule, *, locked_cells=None, require_future=False, continuity_codes=SHIFTS
):
    """Check the current Step 04 rule set; not authorization to publish.

    R2 uses actual shift codes by default (proposed interpretation).
    CT/DT interrupt consecutive shift days. Rest currently covers shifts only.
    locked_cells is supplied by the workflow: {(day, employee_id): code}.
    Missing past history or shift hours block a PASS. A not-yet-created future
    schedule is allowed unless require_future=True; known future rows are checked.
    """
    result = ValidationResult()
    scope = set(ctx.days)

    def error(rule, msg, day=None, employee_id=None, shift=None):
        result.errors.append(Violation(rule, msg, day, employee_id, shift))

    def block(rule, msg, day=None, employee_id=None, shift=None):
        result.blockers.append(Violation(rule, msg, day, employee_id, shift))

    def warn(rule, msg, day=None, employee_id=None, shift=None):
        result.warnings.append(Violation(rule, msg, day, employee_id, shift))

    if not scope:
        block("R10", "Empty validation scope.")
        return result

    # Rules can vary by month. Do not infer a missing boundary profile.
    configs = {**ctx.boundary_months, **ctx.months}
    profiles = {}
    for m, config in configs.items():
        if config is None:
            continue
        rules = config.get("rules", {})
        try:
            for k in ("max_consecutive_nights", "max_consecutive_shift_days"):
                if type(rules[k]) is not int or rules[k] < 1:
                    raise ValueError(k)
            if (
                type(rules["min_rest_hours"]) not in (int, float)
                or not 8 <= rules["min_rest_hours"] <= 24
            ):
                raise ValueError("min_rest_hours")
            transitions = rules["forbidden_transitions"]
            if not isinstance(transitions, list) or any(
                not isinstance(p, list)
                or len(p) != 2
                or any(str(x) not in SHIFTS for x in p)
                for p in transitions
            ):
                raise ValueError("forbidden_transitions")
            if type(rules["admin_holiday_work"]) is not bool:
                raise ValueError("admin_holiday_work")
            profiles[m] = rules
        except (KeyError, TypeError, ValueError):
            continue
    for m in sorted({d[:7] for d in scope}):
        if m not in profiles:
            block("CONFIG", f"{m}: missing or invalid hard-rule configuration.")
    history = max(
        [
            1,
            *(
                max(p["max_consecutive_nights"], p["max_consecutive_shift_days"])
                for p in profiles.values()
            ),
        ]
    )
    past = [_offset(ctx.start, -i) for i in range(history, 0, -1)]
    future = sorted(d for d in ctx.boundary if d > ctx.end)
    needed_future = [_offset(ctx.end, i) for i in range(1, history + 1)]
    known_future = [
        d
        for d in future
        if ctx.boundary_sources.get(d) not in (None, "MISSING") or ctx.boundary.get(d)
    ]
    if require_future:
        known_future = sorted(set(known_future) | set(needed_future))
    elif not known_future:
        warn(
            "BOUNDARY", "No future roster yet; recheck when the next roster is created."
        )
    elif any(d not in known_future for d in needed_future):
        warn(
            "BOUNDARY",
            "Future roster is only partially available; recheck when remaining days exist.",
        )
    # If a later known day exists, a gap before it is not a safe OFF.
    if known_future:
        known_future = sorted(
            set(known_future) | {d for d in needed_future if d <= max(known_future)}
        )
    all_rows = {d: dict(ctx.boundary.get(d, {})) for d in past + known_future}
    all_rows.update({d: schedule.get(d, {}) for d in ctx.days})
    staff_by_day = {**ctx.boundary_staff, **ctx.staff}
    complete = {}
    for d in sorted(all_rows):
        rows = all_rows[d]
        people = active_staff(staff_by_day.get(d, {}))
        missing = set(people) - set(rows)
        bad = {i for i, c in rows.items() if not isinstance(c, str) or c not in CODES}
        extra = set(rows) - set(people)
        if d in scope:
            if d not in schedule:
                error("R10", "Missing roster day.", d)
            for i in sorted(missing):
                error("R10", "Missing assignment; not implicitly OFF.", d, i)
            for i in sorted(bad):
                error("R0/R7", "Invalid code or multiple codes in a day.", d, i)
            for i in sorted(extra):
                error("R8", "Employee not active on this date.", d, i)
        elif (
            (not rows and not people)
            or missing
            or bad
            or extra
            or ctx.boundary_sources.get(d) in (None, "MISSING")
        ):
            block("BOUNDARY", "Missing/incomplete boundary roster or staff data.", d)
        complete[d] = not (missing or bad or extra) and (
            d in scope
            and d in schedule
            or d not in scope
            and bool(rows or people)
            and ctx.boundary_sources.get(d) not in (None, "MISSING")
        )
    for d in sorted(set(schedule) - scope):
        error("R10", "Assignment outside validation scope.", d)

    # Daily rules (R0, R1, R7, R8, R9, R10).
    for d in ctx.days:
        rows = all_rows[d]
        people = active_staff(ctx.staff[d])
        rules = profiles.get(d[:7])
        for i, c in rows.items():
            if not isinstance(c, str) or c not in CODES or i not in people:
                continue
            p = people[i]
            if c in SHIFTS and not can_assign_shift(p, c, d, rules or {}):
                error(
                    "R8",
                    "Employee has no permission for this shift/date (ADMIN ordinary weekdays/day shifts; holidays require explicit support).",
                    d,
                    i,
                    int(c),
                )
            if c == "T" and p["role"] != "ADMIN":
                error("R8", "T is reserved for ADMIN.", d, i)
            if (
                c == "T"
                and d in ctx.holidays
                and rules
                and not rules["admin_holiday_work"]
            ):
                error("R8", "Administrative T is not allowed on a holiday.", d, i)
        for s in (1, 2, 3):
            demand = ctx.demands.get(d, {}).get(s)
            if demand is None:
                block("R1", "Missing staffing demand.", d, shift=s)
                continue
            assigned = [
                i
                for i, c in rows.items()
                if c == str(s)
                and can_assign_shift(people.get(i), str(s), d, rules or {})
            ]
            if len(assigned) < demand["min_staff"]:
                error(
                    "R1",
                    f"Shift staffing {len(assigned)} < {demand['min_staff']}.",
                    d,
                    shift=s,
                )
            if (
                demand["exact_staff"] is not None
                and len(assigned) != demand["exact_staff"]
            ):
                error(
                    "R1",
                    f"Shift staffing {len(assigned)} != exact {demand['exact_staff']}.",
                    d,
                    shift=s,
                )
            leaders = sum(bool(people[i]["leader"]) for i in assigned)
            if leaders < demand["min_leaders"]:
                error(
                    "R1",
                    f"Qualified leaders {leaders} < {demand['min_leaders']}.",
                    d,
                    shift=s,
                )
    try:
        for month, i, days, quota in admin_months(ctx):
            actual = sum(all_rows[d].get(i) in ADMIN_WORK for d in days)
            if actual != quota:
                error(
                    "ADMIN_QUOTA",
                    f"{month}: basic work {actual} != standard {quota} (T + shifts + CT/DT).",
                    employee_id=i,
                )
    except ValueError as exc:
        block("ADMIN_QUOTA_POLICY", str(exc))
    for r in ctx.requests:
        if r["kind"] in ("FIXED", "LOCK") and r["status"] in ("APPROVED", "APPLIED"):
            d, i = r["day"], r["employee_id"]
            if all_rows.get(d, {}).get(i) != r["code"]:
                error("R9", f"Request {r['id']}: required {r['code']}.", d, i)
    for (d, i), c in (locked_cells or {}).items():
        if d not in scope:
            block(
                "R10",
                "Protected cell outside scope; workflow must supply correct scope.",
                d,
                i,
            )
        elif all_rows[d].get(i) != c:
            error("R10", f"Protected cell must remain {c}.", d, i)

    # R2: every shift must overlap with at least one previous-day worker.
    # At the right boundary only check shifts that actually exist in the known roster.
    for d in sorted(scope | set(known_future)):
        prev = _offset(d, -1)
        if d not in scope and prev not in scope:
            continue
        if not complete.get(prev) or not complete.get(d):
            continue
        for s in SHIFTS:
            current = [i for i, c in all_rows[d].items() if c == s]
            if (d in scope or current) and not any(
                all_rows[prev].get(i) in continuity_codes for i in current
            ):
                error("R2", "No previous-day worker in this shift.", d, shift=int(s))

    # R3/R6: examine windows ending on scope dates or touching the right boundary.
    # Unknown cells are never silently treated as OFF.
    for d in sorted(scope | set(known_future)):
        rules = profiles.get(d[:7])
        if not rules:
            if d not in scope:
                block("CONFIG", "Missing boundary rule profile.", d)
            continue
        for rule, key, codes in [
            ("R3", "max_consecutive_nights", ("1",)),
            ("R6", "max_consecutive_shift_days", SHIFTS),
        ]:
            cap = rules[key]
            window = [_offset(d, -j) for j in range(cap, -1, -1)]
            if not scope.intersection(window) or not all(
                complete.get(w) for w in window
            ):
                continue
            for i, c in all_rows[d].items():
                if c in codes and all(all_rows[w].get(i) in codes for w in window):
                    error(
                        rule,
                        f"More than {cap} consecutive {'nights' if rule == 'R3' else 'shift days'}.",
                        d,
                        i,
                    )
        prev = _offset(d, -1)
        if (d in scope or prev in scope) and complete.get(prev) and complete.get(d):
            forbidden = {
                (str(a), str(b)) for a, b in rules["forbidden_transitions"]
            } | {("3", "1")}
            for i, c in all_rows[d].items():
                old = all_rows[prev].get(i)
                if (
                    isinstance(c, str)
                    and isinstance(old, str)
                    and (old, c) in forbidden
                ):
                    error("R4", f"Forbidden transition {old} -> {c}.", d, i)

    # R6 rest: compare actual datetimes, not just codes. Skip non-shift duties
    # until their hours and rest policy are confirmed. Scope profile determines
    # the rule for incoming shift; boundary profile determines its actual hours.
    intervals = {}
    bad_hours = set()
    for d, rows in sorted(all_rows.items()):
        for i, c in rows.items():
            if c not in SHIFTS:
                continue
            try:
                start, end = shift_interval(d, c, profiles[d[:7]])
            except (KeyError, TypeError, ValueError, OverflowError):
                bad_hours.add(d[:7])
                continue
            intervals.setdefault(i, []).append((d, start, end))
    for m in sorted(bad_hours):
        block("R6", f"{m}: missing/invalid actual shift hours; rest not fully checked.")
    for i, items in intervals.items():
        # Day order is the roster order; a negative gap catches reversed or overlapping duties.
        for (d1, s1, e1), (d2, s2, e2) in zip(items, items[1:]):
            if d1 not in scope and d2 not in scope:
                continue
            rules = profiles.get(d2[:7])
            if rules and (s2 - e1).total_seconds() < rules["min_rest_hours"] * 3600:
                error(
                    "R6",
                    f"Rest {(s2 - e1).total_seconds() / 3600:g}h < {rules['min_rest_hours']}h after {d1}.",
                    d2,
                    i,
                )
    warn(
        "POLICY",
        "Provisional: one code/day; R2 uses shifts only; CT/DT break shift-day streak; rest covers shift-to-shift only. Not production approval.",
    )
    return result
