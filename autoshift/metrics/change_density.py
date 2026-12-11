"""Position-neutral change density. All cells are counted, not just ADMIN.

Windows are calendar-contiguous and may cross a month boundary. No early/late
date penalty. A lower density must never manufacture extra changes silently.
"""


def score_density(reference, schedule, days, width=7):
    if type(width) is not int or width < 1:
        raise ValueError("Positive integer density window required")
    daily = {d: sum(c != schedule[d][i] for i, c in reference[d].items()) for d in days}
    width = min(width, len(days)) if days else width
    windows = [
        {
            "start": days[j],
            "end": days[j + width - 1],
            "changes": sum(daily[d] for d in days[j : j + width]),
        }
        for j in range(max(0, len(days) - width + 1))
    ]
    return {
        "EDIT_COUNT": sum(daily.values()),
        "EDIT_CLUSTER": max((w["changes"] for w in windows), default=0),
        "EDIT_DAILY": sum(v * v for v in daily.values()),
        "daily": daily,
        "windows": windows,
        "window_days": width,
    }
