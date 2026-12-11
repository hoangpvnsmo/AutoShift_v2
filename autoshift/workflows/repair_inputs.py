"""Explicit request overlay and immutable reference/physical-time protection.

This workflow changes requests, never employees, quotas, roles or permissions.
An event with code=None cancels a non-lock fixed request/special duty. Its old
code is released, not forcibly replaced by OFF. Locked requests stay absolute.
"""

from copy import deepcopy
from datetime import date, datetime, time, timezone, timedelta

from autoshift.rules.definitions import SHIFTS, active_staff, shift_interval
from .annual import month_context

LOCAL_TZ = timezone(timedelta(hours=7))
SPECIAL = ("CT", "DT", "BKD")


class RequestConflict(ValueError):
    def __init__(self, conflicts):
        self.conflicts = conflicts
        super().__init__("Request conflicts with protected cells")


def parse_as_of(value):
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if (
        not isinstance(result, datetime)
        or result.tzinfo is None
        or result.utcoffset() is None
    ):
        raise ValueError(
            "as_of requires an explicit timezone, e.g. 2027-07-20T09:00:00+07:00"
        )
    return result.astimezone(LOCAL_TZ)


def code_start(day, code, rules):
    if code in SHIFTS:
        return shift_interval(day, code, rules)[0].replace(tzinfo=LOCAL_TZ)
    # Unknown non-shift hours: protect conservatively from local midnight.
    return datetime.combine(date.fromisoformat(day), time(), LOCAL_TZ)


def prepare_repair(
    ctx,
    reference,
    month,
    events,
    as_of,
    locked_cells=None,
    allowed_from=None,
    allowed_until=None,
    announced_days=(),
):
    if not isinstance(month, str) or len(month) != 7:
        raise ValueError("month must be YYYY-MM")
    first = date.fromisoformat(month + "-01")
    if first.strftime("%Y-%m") != month or month not in ctx.months:
        raise ValueError("Month outside context")
    selected = [d for d in ctx.days if d[:7] == month]
    config = ctx.months[month]
    if config.get("v1_approved_at") or config.get("v2_id") is not None:
        raise RequestConflict(
            [
                {
                    "month": month,
                    "reason": "approved month requires explicit business reopening; this snapshot runner does not reopen it",
                }
            ]
        )
    from calendar import monthrange

    if len(selected) != monthrange(first.year, first.month)[1]:
        raise ValueError("REPAIR requires a complete month")
    announced = set(announced_days)
    if announced - set(selected):
        raise ValueError("Announced dates outside REPAIR month")
    for value in (allowed_from, allowed_until):
        if value is not None and (
            date.fromisoformat(value).isoformat() != value or value not in selected
        ):
            raise ValueError("Allowed date outside REPAIR month")
    if allowed_from and allowed_until and allowed_from > allowed_until:
        raise ValueError("Inverted allowed date range")
    allowed = {
        d
        for d in selected
        if (allowed_from is None or d >= allowed_from)
        and (allowed_until is None or d <= allowed_until)
    }
    new = deepcopy(ctx)
    next_request_id = (
        min([0, *[r["id"] for r in new.requests if type(r.get("id")) is int]]) - 1
    )

    def add_fixed(d, i, code):
        nonlocal next_request_id
        new.requests.append(
            dict(
                id=next_request_id,
                day=d,
                employee_id=i,
                code=code,
                kind="FIXED",
                status="APPROVED",
            )
        )
        next_request_id -= 1

    explicit = dict(locked_cells or {})
    for key, code in explicit.items():
        if (
            key[0] not in selected
            or key[1] not in reference[key[0]]
            or code != reference[key[0]][key[1]]
        ):
            raise ValueError(
                "Locks must name original cells/codes in the selected month"
            )
    edits = {}
    for event in events:
        if set(event) != {"day", "employee_id", "code"}:
            raise ValueError("Each change requires exactly day, employee_id, code")
        d, i, code = event["day"], event["employee_id"], event["code"]
        if (
            d not in selected
            or type(i) is not int
            or i not in active_staff(ctx.staff[d])
        ):
            raise ValueError("Invalid request day/employee")
        if code is not None and code not in (*SPECIAL, "OFF"):
            raise ValueError("Request code must be CT, DT, BKD, OFF or None to cancel")
        if (d, i) in edits:
            raise ValueError("Duplicate request changes; use one final value per cell")
        edits[d, i] = code
    conflicts = []
    # Physical protection is based on the ORIGINAL assignment, never the overlay.
    protected = dict(explicit)
    for d in selected:
        rules = ctx.months[month]["rules"]
        for i, code in reference[d].items():
            # OFF/BKD are not started work. They may supply a FUTURE shift
            # today, unless a request/lock still fixes them. All past days stay
            # immutable. CT/DT/T with unknown work hours lock at midnight.
            elapsed = d < as_of.date().isoformat() or (
                code not in ("OFF", "BKD") and code_start(d, code, rules) <= as_of
            )
            if d not in allowed or elapsed:
                protected[d, i] = code
    immutable_requests = {
        (r["day"], r["employee_id"]): r["code"]
        for r in ctx.requests
        if r["kind"] == "LOCK" and r["status"] in ("APPROVED", "APPLIED")
    }
    protected.update({k: v for k, v in immutable_requests.items() if k[0] in selected})
    for key, code in edits.items():
        if (
            code in ("CT", "DT")
            and code != reference[key[0]][key[1]]
            and code_start(key[0], code, ctx.months[month]["rules"]) <= as_of
        ):
            conflicts.append(
                {
                    "day": key[0],
                    "employee_id": key[1],
                    "before": reference[key[0]][key[1]],
                    "requested": code,
                    "reason": "new non-shift work has no declared hours and is protected from midnight",
                }
            )
        if key in protected and (code is None or code != protected[key]):
            conflicts.append(
                {
                    "day": key[0],
                    "employee_id": key[1],
                    "before": reference[key[0]][key[1]],
                    "requested": code,
                    "reason": "locked, elapsed or outside allowed dates",
                }
            )
        if code is None:
            cancellable = reference[key[0]][key[1]] in SPECIAL or any(
                (r["day"], r["employee_id"]) == key
                and r["kind"] == "FIXED"
                and r["status"] in ("APPROVED", "APPLIED")
                for r in ctx.requests
            )
            if not cancellable:
                raise ValueError("No fixed request/special duty to cancel at this cell")
    if conflicts:
        raise RequestConflict(conflicts)
    new.requests = [
        r
        for r in new.requests
        if not ((r["day"], r["employee_id"]) in edits and r["kind"] == "FIXED")
    ]
    fixed = {
        (r["day"], r["employee_id"]): r["code"]
        for r in new.requests
        if r["kind"] in ("FIXED", "LOCK") and r["status"] in ("APPROVED", "APPLIED")
    }
    # Snapshot special duties may have no separate request row: preserve them.
    for d in selected:
        for i, code in reference[d].items():
            if code in SPECIAL and (d, i) not in edits and (d, i) not in fixed:
                add_fixed(d, i, code)
    for (d, i), code in edits.items():
        if code is not None:
            add_fixed(d, i, code)
    local = month_context(new, month, reference, include_future=True)
    # Membership changes belong to REPLAN; availability changes belong here.
    initial = {
        i: p["role"] for i, p in active_staff(local.staff[local.days[0]]).items()
    }
    if any(
        {i: p["role"] for i, p in active_staff(local.staff[d]).items()} != initial
        for d in local.days
    ):
        raise ValueError(
            "Mid-month membership/role changes require an explicit quota policy; use REPLAN"
        )
    return new, local, protected, edits, announced, allowed
