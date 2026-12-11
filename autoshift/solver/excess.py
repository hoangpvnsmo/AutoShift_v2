"""One definition of annual/monthly positive excess, in minutes."""


def compile_excess(model, annual, monthly):
    def positive(rows, prefix):
        terms = []
        for key, (actual, standard, bound) in rows.items():
            v = model.NewIntVar(0, bound, f"{prefix}_{key}")
            model.AddMaxEquality(v, [0, actual - standard])
            terms.append(v)
        return sum(terms)

    year = positive(annual, "excess_year")
    month = positive(monthly, "excess_month")
    return {"YEAR_EXCESS": year, "MONTH_EXCESS": month, "EXCESS": year + month}
