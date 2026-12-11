"""Incremental monthly statistics for validated same-day seed transfers.

A same-code SHIFT transfer preserves every daily resource target. Therefore
only the two owners' actual quantities change; independent scoring rechecks the
complete result before it is used. This is a hint, never a locked allocation.
"""

from fractions import Fraction
from autoshift.metrics.participation import person_observations
from autoshift.metrics.monthly_fairness import ceil_fraction


class TransferState:
    def __init__(self, ctx, roster, tasks, spec, scale, policy, edit_ref, max_edits):
        self.scale, self.policy = scale, policy
        self.edit_ref, self.max_edits = edit_ref, max_edits
        self.edits = sum(
            roster[d].get(i) != c for d, row in edit_ref.items() for i, c in row.items()
        )
        self.values = {}
        for month, people in spec["groups"].items():
            for i, entries in people.items():
                a, t, counts, shares = person_observations(
                    ctx, roster, tasks, i, entries, scale
                )
                correction = spec["corrections"][month][i]
                self.values[month, i] = [
                    (a - t) * scale - correction["work"],
                    counts["1"] * scale - shares["1"] * scale - correction["night"],
                    counts["2"],
                    counts["3"],
                    shares["2"],
                    shares["3"],
                ]
        self.penalties = {k: self.penalty(v) for k, v in self.values.items()}
        self.rank_cache = {}

    def penalty(self, v):
        work, night, morning, afternoon, mt, at = v
        mix = (
            ceil_fraction(abs(at * morning - mt * afternoon) * self.scale / (mt + at))
            if mt + at
            else 0
        )
        return (
            ceil_fraction(
                Fraction(
                    max(0, abs(work) - int(self.policy.work_band * 480 * self.scale)),
                    480,
                )
            ),
            max(0, abs(int(night)) - int(self.policy.night_band * self.scale)),
            max(0, mix - int(self.policy.mix_band * self.scale)),
        )

    def moved(self, key, code, amount, sign):
        value = list(self.values[key])
        value[0] += sign * amount
        value[1] += sign * self.scale * (code == "1")
        value[2] += sign * (code == "2")
        value[3] += sign * (code == "3")
        return value

    def rank(self, d, donor, receiver, code, amount, edit_delta):
        if self.max_edits is not None and self.edits + edit_delta > self.max_edits:
            return None
        cache_key = (d[:7], donor, receiver, code, amount)
        if cache_key in self.rank_cache:
            return self.rank_cache[cache_key]
        keys = [(d[:7], donor), (d[:7], receiver)]
        new = [
            self.penalty(self.moved(k, code, amount, sign))
            for k, sign in zip(keys, (-1, 1))
        ]
        old = [self.penalties[k] for k in keys]
        # A peak over the affected pair is deliberately local for seed ranking.
        # The subsequent joint CP objective uses the true global monthly peak.
        result = (
            max(v for row in new for v in row) - max(v for row in old for v in row),
            sum(map(sum, new)) - sum(map(sum, old)),
        )
        self.rank_cache[cache_key] = result
        return result

    def accept(self, d, donor, receiver, code, amount, edit_delta):
        for i, sign in ((donor, -1), (receiver, 1)):
            key = (d[:7], i)
            self.values[key] = self.moved(key, code, amount, sign)
            self.penalties[key] = self.penalty(self.values[key])
        self.edits += edit_delta
        self.rank_cache.clear()
