"""8.5: edit ORDER here to experiment. Earlier goals protect their achieved score.

STABILITY expands into three ordered substeps (count, cluster, daily). These are
not weighted sums. Work and night tolerances are arguments to each runner.
Core/month and year scopes remain separate so users can reorder them.
"""

FRESH_ORDER = (
    "HOLIDAY_FAIR",
    "NIGHT_MONTH",
    "O01",
    "WORK_MONTH",
    "ADMIN_USE",
    "ADMIN_FAIR",
)
ANNUAL_ORDER = (
    "HOLIDAY_FAIR",
    "NIGHT_YEAR",
    "NIGHT_MONTH",
    "O01",
    "OT_PLAN_EXCESS",
    "WORK_YEAR",
    "WORK_MONTH",
    "ADMIN_USE",
    "ADMIN_FAIR",
    "REST_ISOLATED",
    "REST_WEEKEND",
    "ROTATION",
    "WEEKEND_FAIR",
)
YEAR_BALANCE_ORDER = (
    "HOLIDAY_FAIR",
    "NIGHT_YEAR",
    "NIGHT_MONTH",
    "EXCESS",
    "WORK_YEAR",
    "WORK_MONTH",
    "ADMIN_USE",
    "ADMIN_FAIR",
    "STABILITY",
)
REPLAN_ORDER = (
    "HOLIDAY_FAIR",
    "NIGHT_YEAR",
    "NIGHT_MONTH",
    "EXCESS",
    "WORK_YEAR",
    "WORK_MONTH",
    "ADMIN_USE",
    "ADMIN_FAIR",
    "STABILITY",
)
REPAIR_ORDER = (
    "HOLIDAY_KEEP",
    "NIGHT_MONTH",
    "WORK_MONTH",
    "ADMIN_USE",
    "STABILITY",
    "ADMIN_FAIR",
)
TET_REPAIR_ORDER = (
    "TET_CORE_FAIR",
    "HOLIDAY_FAIR",
    "NIGHT_MONTH",
    "WORK_MONTH",
    "ADMIN_USE",
    "STABILITY",
    "ADMIN_FAIR",
)
# Warm starts generate hints only. Their bounds never enter the main model.
REPLAN_SEED_ORDER = ("NIGHT_YEAR", "NIGHT_MONTH", "WORK_YEAR", "WORK_MONTH")

STABILITY_STEPS = ("EDIT_COUNT", "EDIT_CLUSTER", "EDIT_DAILY")


def expand_order(order):
    """Expand an explicit composite while keeping a single public ORDER."""
    if len(set(order)) != len(order):
        raise ValueError("ORDER contains duplicate goals")
    result = tuple(
        step
        for name in order
        for step in (STABILITY_STEPS if name == "STABILITY" else (name,))
    )
    if len(set(result)) != len(result):
        raise ValueError("ORDER repeats a STABILITY component")
    return result


def fairness_scales(names, scale):
    work = {"WORK_YEAR", "WORK_YEAR_ERROR"}
    counts = {
        "NIGHT_YEAR",
        "NIGHT_YEAR_ERROR",
        "NIGHT_MONTH",
        "NIGHT_MONTH_ERROR",
        "WORK_MONTH",
        "MIX_YEAR",
        "MIX_MONTH",
        "MONTH_BAND_PEAK",
        "MONTH_BAND_TOTAL",
    }
    return {
        n: 1000
        if n == "ADMIN_FAIR"
        else 480 * scale
        if n in work
        else scale
        if n in counts
        else 480
        if n in {"EXCESS", "YEAR_EXCESS", "MONTH_EXCESS", "OT_CARRY"}
        else 1
        for n in names
    }
