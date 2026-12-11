"""Resource snapshots used for diagnostics and OT-neutral entitlement gates.

Fractions keep targets exact. Targets apply to SHIFT only. Equal weights within
an eligible pool; short CT/DT do not remove eligibility. No automatic long-term
absence weighting. The workflow must preserve historical targets separately.
"""

from collections import Counter
from autoshift.rules.definitions import SHIFTS, can_assign_shift
from .credit import check_cells

KEYS = ("work", "night", "morning", "afternoon", "holiday", "weekend")
SHIFT_KEY = dict(zip(SHIFTS, KEYS[1:4]))


def resource_counts(ctx, baseline, *, require_exact=False):
    """Freeze SHIFT/ADMIN counts from a selected resource-stage roster.

    Require exact declared demand, or minimum when no exact is declared. No
    surplus staffing for fairness. Baseline hard-rule validation is the caller's
    responsibility; this function checks cell structure, demand and permissions.
    """
    check_cells(ctx, baseline)
    resources = {}
    for d in ctx.days:
        shift, admin = Counter(), Counter()
        ct_dt = 0
        for i, c in baseline[d].items():
            p = ctx.staff[d][i]
            if c in SHIFTS:
                if not can_assign_shift(p, c, d, ctx.months[d[:7]]["rules"]):
                    raise ValueError(f"{d}/{i}: invalid baseline shift permission.")
                (shift if p["role"] == "SHIFT" else admin)[c] += 1
            elif p["role"] == "SHIFT" and c in ("CT", "DT"):
                ct_dt += 1
        for c in SHIFTS:
            demand = ctx.demands[d][int(c)]
            target = (
                demand["exact_staff"]
                if demand["exact_staff"] is not None
                else demand["min_staff"]
            )
            if require_exact and shift[c] + admin[c] != target:
                raise ValueError(
                    f"{d}/Ca{c}: baseline must match declared demand exactly."
                )
        resources[d] = {
            "shift": {c: shift[c] for c in SHIFTS},
            "admin": {c: admin[c] for c in SHIFTS},
            "ct_dt": ct_dt,
        }
    return resources


def freeze_resources(ctx, baseline):
    """Capture a selected resource-stage roster with no surplus staffing."""
    return resource_counts(ctx, baseline, require_exact=True)
