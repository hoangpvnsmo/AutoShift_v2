"""python -m autoshift annual|fresh|year_balance|replan|repair|tet_repair"""

import sys
from .app import run
import settings

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in (
        "annual",
        "fresh",
        "year_balance",
        "replan",
        "repair",
        "tet_repair",
    ):
        raise SystemExit(
            "Choose: annual, fresh, year_balance, replan, repair, tet_repair"
        )
    name = sys.argv[1]
    run(
        name,
        getattr(settings, name.upper()),
        data=settings.DATA,
        year=settings.YEAR,
        shift_count=settings.SHIFT_COUNT,
        database=settings.DATABASE,
    )
