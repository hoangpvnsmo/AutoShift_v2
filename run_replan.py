"""VS Code Run — AutoShift 8.5 REPLAN. Edit settings.py first."""

from autoshift.app import run
import settings

if __name__ == "__main__":
    run(
        "replan",
        settings.REPLAN,
        data=settings.DATA,
        year=settings.YEAR,
        shift_count=settings.SHIFT_COUNT,
        database=settings.DATABASE,
    )
