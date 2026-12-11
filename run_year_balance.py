"""VS Code Run — AutoShift 8.5 YEAR_BALANCE. Edit settings.py first."""

from autoshift.app import run
import settings

if __name__ == "__main__":
    run(
        "year_balance",
        settings.YEAR_BALANCE,
        data=settings.DATA,
        year=settings.YEAR,
        shift_count=settings.SHIFT_COUNT,
        database=settings.DATABASE,
    )
