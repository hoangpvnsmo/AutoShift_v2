"""Explicit monthly staffing changes and immutable edit references."""

from copy import deepcopy
from datetime import date
from autoshift.rules.definitions import active_staff


def apply_changes(ctx, changes, effective_from):
    if date.fromisoformat(effective_from).day != 1 or effective_from not in ctx.days:
        raise ValueError(
            "First REPLAN supports changes at the start of a context month only"
        )
    if not changes:
        raise ValueError("Declare staffing changes explicitly")
    out = deepcopy(ctx)
    seen = set()
    for event in changes:
        allowed = {
            "employee_id",
            "effective_from",
            "name",
            "role",
            "leader",
            "admin_support",
            "admin_holiday_support",
            "can_night",
            "can_morning",
            "can_afternoon",
        }
        if set(event) - allowed:
            raise ValueError("Unknown change fields")
        i = event.get("employee_id")
        start = event.get("effective_from", effective_from)
        if (
            type(i) is not int
            or i < 1
            or start not in ctx.days
            or start < effective_from
            or date.fromisoformat(start).day != 1
        ):
            raise ValueError("Invalid ID or effective month")
        if (i, start) in seen:
            raise ValueError("Conflicting duplicate change")
        seen.add((i, start))
        role = event.get("role")
        if role is not None and role not in ("SHIFT", "ADMIN", "INACTIVE"):
            raise ValueError("Invalid role")
        for key in (
            "leader",
            "admin_support",
            "admin_holiday_support",
            "can_night",
            "can_morning",
            "can_afternoon",
        ):
            if key in event and type(event[key]) is not bool:
                raise ValueError("Permissions must be explicit booleans")
    for event in sorted(changes, key=lambda e: e.get("effective_from", effective_from)):
        i = event["employee_id"]
        start = event.get("effective_from", effective_from)
        existing = i in out.employees
        if not existing:
            required = {
                "name",
                "role",
                "leader",
                "can_night",
                "can_morning",
                "can_afternoon",
            }
            if not required <= event.keys() or event["role"] != "SHIFT":
                raise ValueError(
                    "New SHIFT requires name, role, leader and all shift permissions"
                )
            out.employees[i] = event["name"]
        elif "name" in event:
            out.employees[i] = event["name"]
        for d in out.days:
            if d < start:
                continue
            old = out.staff[d].get(
                i,
                {
                    "employee_id": i,
                    "role": "INACTIVE",
                    "leader": False,
                    "admin_support": False,
                    "can_night": False,
                    "can_morning": False,
                    "can_afternoon": False,
                    "starts_on": start,
                    "ends_before": None,
                },
            )
            person = {
                **old,
                **{
                    k: v
                    for k, v in event.items()
                    if k not in ("name", "effective_from")
                },
            }
            if (
                event.get("role") == "ADMIN"
                and old["role"] != "ADMIN"
                and "admin_support" not in event
            ):
                person["admin_support"] = False
            out.staff[d][i] = person
            if person["role"] != "INACTIVE":
                out.standard_work[d[:7]].setdefault(
                    i, out.months[d[:7]]["standard_work"]
                )
    return out


def cell_changes(old_ctx, ctx, reference, days):
    """Removed OFF rows are structural, not edits; new SHIFT baseline is OFF."""
    ref = {}
    for d in days:
        row = {}
        for i, p in active_staff(ctx.staff[d]).items():
            row[i] = reference[d].get(i, "OFF")
        for i, c in reference[d].items():
            if i not in row and c != "OFF":
                row[i] = c
        ref[d] = row
    return ref
