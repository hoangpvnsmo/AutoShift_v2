"""VS Code Run — AutoShift 8.5 TET_REPAIR. Edit settings.py first."""

from autoshift.app import run
import settings

if __name__ == "__main__":
    run(
        "tet_repair",
        settings.TET_REPAIR,
        data=settings.DATA,
        year=settings.YEAR,
        shift_count=settings.SHIFT_COUNT,
        database=settings.DATABASE,
    )
