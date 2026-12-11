"""Validated snapshot I/O and explicit external OT. No database mutations."""

from pathlib import Path
from dataclasses import asdict, is_dataclass
from fractions import Fraction
from copy import deepcopy
import json
from .context import SchedulingContext
from .rules import validate


def json_default(value):
    if isinstance(value, Fraction):
        return float(value)
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, (set, tuple)):
        return sorted(value)
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def restore_context(data):
    data = deepcopy(data)
    data["employees"] = {int(i): v for i, v in data["employees"].items()}
    for key in (
        "staff",
        "boundary_staff",
        "boundary",
        "reference",
        "standard_work",
        "demands",
    ):
        data[key] = {
            d: {int(i): v for i, v in row.items()} for d, row in data[key].items()
        }
    return SchedulingContext(**data)


def load_snapshot(path, *, year=None, expected_shift=None, full_year=True):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not raw.get("schedule") or not raw.get("validation", {}).get("valid"):
        raise ValueError(
            "Select a completed, validated JSON snapshot; failed/partial runs are not inputs"
        )
    ctx = restore_context(raw["context"])
    roster = {
        d: {int(i): v for i, v in row.items()} for d, row in raw["schedule"].items()
    }
    y = year if year is not None else int(ctx.start[:4])
    if full_year and (
        ctx.start != f"{y}-01-01" or ctx.end != f"{y}-12-31" or len(ctx.months) != 12
    ):
        raise ValueError("A complete calendar-year snapshot is required")
    if (
        expected_shift is not None
        and sum(p["role"] == "SHIFT" for p in ctx.staff[ctx.start].values())
        != expected_shift
    ):
        raise ValueError("Initial January SHIFT count differs from EXPECTED_SHIFT")
    checked = validate(ctx, roster)
    if not checked.valid:
        raise ValueError("Snapshot independently rejected: " + str(checked.to_dict()))
    if set(roster) != set(ctx.days):
        raise ValueError("Snapshot is incomplete")
    return ctx, roster


def save_snapshot(result, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(
        result, ensure_ascii=False, indent=2, default=json_default, allow_nan=False
    )
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(data, encoding="utf-8")
    temp.replace(path)
    return path


def latest_snapshot(data, pattern):
    candidates = list(Path(data).glob(pattern))
    if not candidates:
        raise FileNotFoundError(
            "No matching snapshot; run ANNUAL first or set SNAPSHOT_PATH explicitly"
        )
    return max(candidates, key=lambda p: p.stat().st_mtime)


def add_external_tasks(ctx, tasks):
    """Explicit dated tasks with stable keys. Reusing the same key never doubles OT."""
    new = deepcopy(ctx)
    existing = {
        e.get("external_key"): e for e in new.overtime_entries if e.get("external_key")
    }
    for task in tasks:
        if set(task) != {"key", "employee_id", "day", "hours"}:
            raise ValueError("Each external task needs key, employee_id, day, hours")
        key = task["key"]
        d = task["day"]
        i = task["employee_id"]
        v = Fraction(str(task["hours"])) * 60
        if (
            not isinstance(key, str)
            or not key
            or type(i) is not int
            or d not in new.staff
            or new.staff[d].get(i, {}).get("role") != "SHIFT"
            or v < 0
            or v.denominator != 1
        ):
            raise ValueError("Invalid external task key/date/SHIFT/hours")
        row = {
            "external_key": key,
            "employee_id": i,
            "day": d,
            "minutes": int(v),
            "status": "CONFIRMED",
        }
        if key in existing:
            if any(existing[key].get(k) != row[k] for k in row):
                raise ValueError(
                    "External task key already exists with different values: " + key
                )
            continue
        new.overtime_entries.append(row)
        existing[key] = row
    return new
