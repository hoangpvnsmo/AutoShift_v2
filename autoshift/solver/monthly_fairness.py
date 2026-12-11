"""Shared CP monthly-band expressions for REPLAN and REPAIR.

Inputs are projections of actual day variables with workflow-specific targets.
Independent counterparts live in metrics.monthly_fairness.
"""


def monthly_band_expressions(
    model,
    work_delta,
    night_delta,
    morning,
    afternoon,
    mt,
    at,
    *,
    length,
    people_count,
    scale,
    policy,
    label,
    include_mix=True,
):
    bound = 10**13

    def absolute(value, name):
        v = model.NewIntVar(0, bound, name + label)
        model.AddAbsEquality(v, value)
        return v

    work_error = absolute(work_delta, "month_work_")
    night_error = absolute(night_delta, "month_night_")
    work_out = model.NewIntVar(0, bound, "month_work_out_" + label)
    model.AddMaxEquality(
        work_out, [0, work_error - int(policy.work_band * 480 * scale)]
    )
    work_units = model.NewIntVar(0, bound, "month_work_units_" + label)
    model.AddDivisionEquality(work_units, work_out + 479, 480)
    night_out = model.NewIntVar(0, bound, "month_night_out_" + label)
    model.AddMaxEquality(night_out, [0, night_error - int(policy.night_band * scale)])
    if not include_mix:
        return [work_units, night_out], night_error, 0
    mix_error = mix_expression(
        model,
        morning,
        afternoon,
        mt,
        at,
        length=length,
        people_count=people_count,
        scale=scale,
        label=label,
    )
    mix_out = model.NewIntVar(0, length * scale, "month_mix_out_" + label)
    model.AddMaxEquality(mix_out, [0, mix_error - int(policy.mix_band * scale)])
    return [work_units, night_out, mix_out], night_error, mix_error


def mix_expression(
    model, morning, afternoon, mt, at, *, length, people_count, scale, label
):
    """Ceiling of normalized cross-product error; targets already scaled."""
    target_bound = length * people_count * scale
    m_target = model.NewIntVar(0, target_bound, "month_m_target_" + label)
    a_target = model.NewIntVar(0, target_bound, "month_a_target_" + label)
    model.Add(m_target == mt)
    model.Add(a_target == at)
    m_count = model.NewIntVar(0, length, "month_m_count_" + label)
    a_count = model.NewIntVar(0, length, "month_a_count_" + label)
    model.Add(m_count == morning)
    model.Add(a_count == afternoon)
    ma = model.NewIntVar(0, length * target_bound, "month_ma_" + label)
    am = model.NewIntVar(0, length * target_bound, "month_am_" + label)
    model.AddMultiplicationEquality(ma, [a_target, m_count])
    model.AddMultiplicationEquality(am, [m_target, a_count])
    cross = model.NewIntVar(0, length * target_bound, "month_mix_cross_" + label)
    model.AddAbsEquality(cross, ma - am)
    denominator = model.NewIntVar(
        1, 2 * target_bound + 1, "month_mix_denominator_" + label
    )
    model.AddMaxEquality(denominator, [1, m_target + a_target])
    mix_error = model.NewIntVar(0, length * scale, "month_mix_error_" + label)
    numerator = model.NewIntVar(
        0,
        length * target_bound * scale + 2 * target_bound,
        "month_mix_numerator_" + label,
    )
    model.Add(numerator == cross * scale + denominator - 1)
    model.AddDivisionEquality(mix_error, numerator, denominator)
    return mix_error
