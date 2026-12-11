"""VS Code Run — AutoShift 8.5 ANNUAL. Edit settings.py first."""

from autoshift.app import run
import settings

if __name__ == "__main__":
    run(
        "annual",
        settings.ANNUAL,
        data=settings.DATA,
        year=settings.YEAR,
        shift_count=settings.SHIFT_COUNT,
        database=settings.DATABASE,
    )
