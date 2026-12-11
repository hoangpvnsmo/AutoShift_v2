"""Independent arithmetic counterpart of solver.excess; no solver reads."""


def score_excess(annual, monthly):
    year = sum(max(0, a - s) for a, s in annual.values())
    month = sum(max(0, a - s) for a, s in monthly.values())
    return {"YEAR_EXCESS": year, "MONTH_EXCESS": month, "EXCESS": year + month}
