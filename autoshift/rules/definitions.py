"""Shared business vocabulary. Solver will reuse these in a later step."""

from datetime import date, datetime, time, timedelta

SHIFTS = ("1", "2", "3")
CODES = frozenset((*SHIFTS, "CT", "DT", "BKD", "OFF", "T"))
PERMISSIONS = {"1": "can_night", "2": "can_morning", "3": "can_afternoon"}


def active_staff(staff):
    return {i: p for i, p in staff.items() if p["role"] != "INACTIVE"}


def can_work_shift(person, code):
    return bool(
        person
        and person["role"] in ("SHIFT", "ADMIN")
        and (person["role"] != "ADMIN" or person["admin_support"])
        and person[PERMISSIONS[code]]
    )


def can_assign_shift(person, code, day, rules):
    """Permissions plus date-specific hard ADMIN restrictions."""
    from .admin_policy import admin_shift_allowed

    if person and person["role"] == "ADMIN" and day in rules.get("holiday_days", ()):
        stamp = rules.get("holiday_policy_effective_at")
        if stamp:
            activated = datetime.fromisoformat(stamp)
            start, _ = shift_interval(day, code, rules)
            if start.replace(tzinfo=activated.tzinfo) <= activated:
                return can_work_shift(person, code) and admin_shift_allowed(
                    day, code, rules
                )
        allowed = rules.get("admin_holiday_allowed_shifts", ("2", "3"))
        stamp = rules.get("holiday_shift_policy_effective_at")
        if stamp:
            activated = datetime.fromisoformat(stamp)
            start, _ = shift_interval(day, code, rules)
            if start.replace(tzinfo=activated.tzinfo) <= activated:
                allowed = (
                    "2",
                    "3",
                )  # Preserve elapsed assignments under the old policy.
        return bool(person.get("admin_holiday_support", False) and code in allowed)
    return can_work_shift(person, code) and (
        person["role"] != "ADMIN" or admin_shift_allowed(day, code, rules)
    )


def shift_interval(day, code, rules):
    """Explicit date offsets avoid ambiguity for overnight shifts.

    Example: 22:00 day -1 to 06:00 day 0. No default hours.
    """
    item = rules["shift_hours"][code]
    d = date.fromisoformat(day)
    times = []
    for key in ("start", "end"):
        raw = item[key]
        offset = item[key + "_day_offset"]
        if type(offset) is not int or offset not in (-1, 0, 1):
            raise ValueError("Invalid day offset")
        t = time.fromisoformat(raw)
        if t.tzinfo is not None or t.second or t.microsecond:
            raise ValueError("Use local hours/minutes")
        times.append(datetime.combine(d + timedelta(days=offset), t))
    if not timedelta(0) < times[1] - times[0] <= timedelta(days=1):
        raise ValueError("Invalid shift duration")
    return tuple(times)
