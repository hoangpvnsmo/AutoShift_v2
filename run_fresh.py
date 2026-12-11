"""VS Code Run — AutoShift 8.5 FRESH. Edit settings.py first."""

from autoshift.app import run
import settings

if __name__ == "__main__":
    run(
        "fresh",
        settings.FRESH,
        data=settings.DATA,
        year=settings.YEAR,
        shift_count=settings.SHIFT_COUNT,
        database=settings.DATABASE,
    )
