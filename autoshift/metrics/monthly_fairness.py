"""Shared exact monthly bands. Target policy belongs to each workflow.

Q uses minutes; the returned penalties use 1/scale workdays or shifts.
This module never chooses targets, changes assignments or consumes OT.
"""

from fractions import Fraction
from dataclasses import dataclass


@dataclass(frozen=True)
class MonthlyPolicy:
    work_band: Fraction = Fraction(1)
    night_band: Fraction = Fraction(1)
    mix_band: Fraction = Fraction(1)
    year_night_band: Fraction = Fraction(1)

    @classmethod
    def create(cls, work=1, night=1, mix=1, year_night=1):
        values = tuple(Fraction(str(v)) for v in (work, night, mix, year_night))
        if any(v < 0 for v in values):
            raise ValueError("Fairness tolerances must be finite and nonnegative")
        return cls(*values)


def ceil_fraction(value):
    return -(-value.numerator // value.denominator)


def monthly_band_values(
    work_delta,
    night_delta,
    morning,
    afternoon,
    morning_target,
    afternoon_target,
    scale,
    policy,
):
    denominator = morning_target + afternoon_target
    mix_error = (
        abs(afternoon_target * morning - morning_target * afternoon) / denominator
        if denominator
        else Fraction(0)
    )
    mix_scaled = ceil_fraction(mix_error * scale)
    outside = [
        ceil_fraction(
            Fraction(max(0, abs(work_delta) - int(policy.work_band * 480 * scale)), 480)
        ),
        max(0, abs(int(night_delta)) - int(policy.night_band * scale)),
        max(0, mix_scaled - int(policy.mix_band * scale)),
    ]
    return outside, mix_error, mix_scaled
