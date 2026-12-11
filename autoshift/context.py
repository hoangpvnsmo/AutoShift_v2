"""Assemble input data once. No optimization, publication or SQL here."""

from dataclasses import dataclass, asdict
from datetime import date, timedelta
import json


@dataclass
class SchedulingContext:
    start: str
    end: str  # inclusive
    days: list[str]
    employees: dict
    staff: dict  # day -> employee_id -> effective role/permissions
    months: dict  # month -> rules, quota default, version pointers
    standard_work: dict  # month -> employee_id -> quota
    demands: dict  # day -> shift -> demand
    holidays: dict  # day -> name
    requests: list
    overtime_entries: list  # confirmed only; no conversion performed
    reference: dict  # day -> employee_id -> code
    reference_versions: dict
    boundary: dict  # day -> employee_id -> code
    boundary_staff: dict  # effective staff on surrounding dates
    boundary_months: dict  # configuration on surrounding dates, if available
    boundary_sources: dict  # day -> source (version ID, seed or missing)
    warnings: list[str]

    def to_dict(self):
        return asdict(self)

    def to_json(self):
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, allow_nan=False)


def _date(value):
    result = date.fromisoformat(value)
    if result.isoformat() != value:
        raise ValueError("Use YYYY-MM-DD")
    return result


def _days(start, end):
    return [
        (start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)
    ]


def build_context(
    repo, start, end, *, reference_versions=None, history_days=6, future_days=6
):
    """Inclusive date scope. References must be explicitly selected by workflow.

    Boundary selection: approved V2, otherwise V0, otherwise explicit seeds.
    Never use draft V1 as operational history. Missing data is reported, not OFF.
    Boundary seed rows are used only if there is no authoritative version.
    The context is not proof of feasibility; unresolved configuration stays visible.
    """
    first, last = _date(start), _date(end)
    if first > last:
        raise ValueError("Start must not be after end")
    if any(type(n) is not int or n < 0 for n in (history_days, future_days)):
        raise ValueError("Boundary length must be a non-negative integer")
    days = _days(first, last)
    month_keys = sorted({d[:7] for d in days})
    selected = dict(reference_versions or {})
    if set(selected) - set(month_keys):
        raise ValueError("Reference month outside context")
    warnings = []
    with repo.read_snapshot():
        employees = {r["id"]: r["name"] for r in repo.list_employees()}
        months = {m: repo.month_config(m) for m in month_keys}
        staff = {d: {p["employee_id"]: p for p in repo.staff_on(d)} for d in days}
        quotas, demands, holidays, requests, overtime = {}, {}, {}, [], []
        for m in month_keys:
            ids = {
                i
                for d in days
                if d[:7] == m
                for i, p in staff[d].items()
                if p["role"] != "INACTIVE"
            }
            quotas[m] = {i: repo.standard_work(m, i) for i in sorted(ids)}
            holidays.update(
                {
                    r["day"]: (r.get("holiday_group") or r["name"])
                    for r in repo.holidays_in(m)
                    if start <= r["day"] <= end
                }
            )
            requests.extend(
                r
                for r in repo.requests_in(m, effective_only=True)
                if start <= r["day"] <= end
            )
            overtime.extend(
                r for r in repo.confirmed_overtime_in(m) if start <= r["day"] <= end
            )
            if not months[m]["rules"].get("shift_hours"):
                warnings.append(
                    f"{m}: shift_hours chưa khai báo; chưa thể kiểm tra nghỉ theo giờ."
                )
        for d in days:
            demands[d] = {s: repo.demand_on(d, s) for s in (1, 2, 3)}
            if not any(p["role"] == "SHIFT" for p in staff[d].values()):
                warnings.append(f"{d}: không có nhân sự SHIFT có hiệu lực.")
        for r in requests:
            p = staff[r["day"]].get(r["employee_id"])
            if p is None or p["role"] == "INACTIVE":
                warnings.append(
                    f"Yêu cầu {r['id']}: nhân sự không có hiệu lực tại ngày yêu cầu."
                )
        # Reference data is independent of boundary data and not implicitly locked.
        reference = {}
        cache = {}

        def version_data(vid):
            if vid not in cache:
                version, rows = repo.version_assignments(vid)
                grouped = {}
                for r in rows:
                    grouped.setdefault(r["day"], {})[r["employee_id"]] = r["code"]
                cache[vid] = version, grouped
            return cache[vid]

        for m, vid in sorted(selected.items()):
            version, grouped = version_data(vid)
            if version["month"] != m:
                raise ValueError("Reference version belongs to another month")
            reference.update(
                {d: codes.copy() for d, codes in grouped.items() if start <= d <= end}
            )
            missing = sum(
                1
                for d in days
                if d[:7] == m
                for i, p in staff[d].items()
                if p["role"] != "INACTIVE" and i not in reference.get(d, {})
            )
            if missing:
                warnings.append(
                    f"{m}: lịch tham chiếu {vid} thiếu {missing} ô của nhân sự có hiệu lực."
                )
        before = (
            _days(first - timedelta(days=history_days), first - timedelta(days=1))
            if history_days
            else []
        )
        after = (
            _days(last + timedelta(days=1), last + timedelta(days=future_days))
            if future_days
            else []
        )
        boundary, sources, boundary_staff = {}, {}, {}
        config_cache = dict(months)
        missing_before = 0
        missing_after = 0
        for d in before + after:
            m = d[:7]
            if m not in config_cache:
                try:
                    config_cache[m] = repo.month_config(m)
                except ValueError as exc:
                    if str(exc) != "Month not configured":
                        raise
                    config_cache[m] = None
            cfg = config_cache[m]
            vid = None
            if cfg:
                vid = (
                    cfg["v2_id"]
                    if cfg["v1_approved_at"]
                    else selected.get(m, cfg["v0_id"])
                )
            if vid is not None:
                version, grouped = version_data(vid)
                codes = grouped.get(d, {}).copy()
                source = f"{version['kind']}:{vid}"
            else:
                codes = {r["employee_id"]: r["code"] for r in repo.boundary_on(d)}
                source = "SEED" if codes else "MISSING"
            boundary[d], sources[d] = codes, source
            boundary_staff[d] = {p["employee_id"]: p for p in repo.staff_on(d)}
            active = {
                i for i, p in boundary_staff[d].items() if p["role"] != "INACTIVE"
            }
            # An unconfigured past day is not evidence that staff were absent.
            if d in before and not active and not codes:
                missing_before += 1
            elif d in before and (not codes or active - set(codes)):
                missing_before += 1
            elif (
                d in after
                and source != "MISSING"
                and (not codes or active - set(codes))
            ):
                missing_after += 1
        if missing_before:
            warnings.append(
                f"Biên trước: {missing_before}/{len(before)} ngày thiếu lịch hoặc thiếu ô; không mặc định OFF."
            )
        if missing_after:
            warnings.append(
                f"Biên sau: {missing_after} ngày có nguồn lịch nhưng thiếu ô."
            )
        if any(sources[d] == "MISSING" for d in after):
            warnings.append(
                "Biên sau có ngày chưa có lịch; phải kiểm tra lại khi nối với lịch tháng tiếp theo."
            )
        return SchedulingContext(
            start,
            end,
            days,
            employees,
            staff,
            months,
            quotas,
            demands,
            holidays,
            requests,
            overtime,
            reference,
            selected,
            boundary,
            boundary_staff,
            {m: config_cache[m] for m in sorted({d[:7] for d in before + after})},
            sources,
            warnings,
        )
