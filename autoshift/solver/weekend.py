"""CP projection of metrics.weekend; no frozen-resource baseline."""

from autoshift.rules.definitions import SHIFTS
from autoshift.metrics.weekend import weekend_terms


def weekend_expression(model, x, ctx, scale, history=None):
    history = history or {}
    editable = {d for d, i, c in x}

    def count(d, i):
        return (
            sum(x.get((d, i, c), 0) for c in SHIFTS)
            if d in editable
            else int(history.get(d, {}).get(i) in SHIFTS)
        )

    parts = []
    for i, entries in weekend_terms(ctx, scale).items():
        v = model.NewIntVar(0, 10**12, f"weekend_error_{i}")
        model.AddAbsEquality(
            v,
            sum(
                scale * count(d, i) - a * sum(count(d, j) for j in pool)
                for d, pool, a in entries
            ),
        )
        parts.append(v)
    return sum(parts)
