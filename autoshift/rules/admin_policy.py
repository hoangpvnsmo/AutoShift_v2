"""Versioned ADMIN policy, applied to editable months by each workflow.

Old snapshots retain their recorded policy. Activation returns a copy, never
rewrites historical profiles, quotas or the caller's context.
"""

from copy import deepcopy
from calendar import monthrange
from datetime import date, datetime

STRICT_ADMIN = "WEEKDAY_DAY_SHIFT_EXACT_QUOTA_V1"
ADMIN_WORK = frozenset(("1", "2", "3", "T", "CT", "DT"))


def activate_admin_policy(ctx, first, last=None, *, effective_at=None):
    new = deepcopy(ctx)
    for month, config in new.months.items():
        if month >= first[:7] and (last is None or month <= last[:7]):
            rules = config["rules"]
            was_strict = strict_admin(rules)
            had_holiday_policy = "holiday_days" in rules
            had_holiday_shifts = "admin_holiday_allowed_shifts" in rules
            if effective_at is not None and not had_holiday_shifts:
                stamp = datetime.fromisoformat(effective_at)
                if stamp.tzinfo is None or stamp.utcoffset() is None:
                    raise ValueError(
                        "Holiday shift activation requires operational timezone"
                    )
                rules["holiday_shift_policy_effective_at"] = stamp.isoformat()
            if effective_at is None:
                rules.pop("holiday_shift_policy_effective_at", None)
            # Explicit event support overrides ordinary ADMIN shift flags.
            # Old snapshots without this key retain their recorded day-only policy.
            rules.setdefault("admin_holiday_allowed_shifts", ["1", "2", "3"])
            codes = rules["admin_holiday_allowed_shifts"]
            if (
                not isinstance(codes, (list, tuple))
                or not codes
                or any(c not in ("1", "2", "3") for c in codes)
                or len(set(codes)) != len(codes)
            ):
                raise ValueError(
                    "admin_holiday_allowed_shifts must contain unique shift codes"
                )
            if effective_at is not None and not had_holiday_policy:
                stamp = datetime.fromisoformat(effective_at)
                if stamp.tzinfo is None or stamp.utcoffset() is None:
                    raise ValueError("Holiday activation requires operational timezone")
                rules["holiday_policy_effective_at"] = stamp.isoformat()
            if effective_at is None:
                rules.pop("holiday_policy_effective_at", None)
            rules["admin_policy"] = STRICT_ADMIN
            rules["holiday_days"] = sorted(d for d in ctx.holidays if d[:7] == month)
            if effective_at is None:
                # Whole-month planning activates from the selected month;
                # a previous mid-month repair marker cannot weaken that scope.
                rules.pop("admin_policy_effective_at", None)
            # REPAIR preserves elapsed original cells; do not weaken an
            # existing strict policy by activating a later one.
            if effective_at is not None and not was_strict:
                stamp = datetime.fromisoformat(effective_at)
                if stamp.tzinfo is None or stamp.utcoffset() is None:
                    raise ValueError("ADMIN activation requires operational timezone")
                rules["admin_policy_effective_at"] = stamp.isoformat()
    return new


def strict_admin(rules):
    return rules.get("admin_policy") == STRICT_ADMIN


def admin_months(ctx):
    """Yield complete, stable-role ADMIN months with explicit personal quota.

    Partial or mixed-role months require a separately approved quota policy;
    this implementation refuses to invent one by prorating a monthly quota.
    """
    for month, cfg in ctx.months.items():
        if not strict_admin(cfg["rules"]):
            continue
        days = [d for d in ctx.days if d[:7] == month]
        year, number = map(int, month.split("-"))
        admins = {
            i for d in days for i, p in ctx.staff[d].items() if p["role"] == "ADMIN"
        }
        if not admins:
            continue
        if len(days) != monthrange(year, number)[1]:
            raise ValueError(f"{month}: ADMIN exact quota requires a complete month")
        for i in sorted(admins):
            if any(ctx.staff[d].get(i, {}).get("role") != "ADMIN" for d in days):
                raise ValueError(
                    f"{month}/{i}: mixed/partial ADMIN role requires an explicit quota policy"
                )
            quota = ctx.standard_work.get(month, {}).get(i)
            if type(quota) is not int or not 0 <= quota <= len(days):
                raise ValueError(f"{month}/{i}: missing or invalid ADMIN monthly quota")
            yield month, i, days, quota


def admin_shift_allowed(day, code, rules):
    if not strict_admin(rules):
        return True
    stamp = rules.get("admin_policy_effective_at")
    if stamp:
        from .definitions import shift_interval

        activated = datetime.fromisoformat(stamp)
        start, _ = shift_interval(day, code, rules)
        if start.replace(tzinfo=activated.tzinfo) <= activated:
            return True  # REPAIR independently locks elapsed original cells.
    return code != "1" and date.fromisoformat(day).weekday() < 5
