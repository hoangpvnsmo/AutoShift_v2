"""AutoShift 8.5 — inputs here; priorities in autoshift/workflows/objective_policy.py.

Each run writes a new folder and never overwrites the source or approves a roster.
DATABASE=None uses the explicit synthetic 2027 fixture, not real shift hours.
"""

from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
YEAR = 2027
SHIFT_COUNT = 13  # Initial January pool. Change to 16 to generate a 16-person demo.
DATABASE = None  # Prepared SQLite database path; None = synthetic demonstration.

FRESH = dict(
    month="2027-01",
    time_limit=2880,
    stage_time_limit=120,
    workers=4,
    work_band=1,
    night_band=0,
)
ANNUAL = dict(
    month_time_limit=2880,
    stage_time_limit=120,
    workers=4,
    monthly_shift_relief=1,
    work_band=1,
    night_band=0,
    year_work_band=1,
    year_night_band=1,
    external_tasks=[],
)
# snapshot_path=None selects the newest annual_seed.json from DATA.
# Set an explicit path to continue from a year-balanced/replanned/repaired file.
YEAR_BALANCE = dict(
    snapshot_path=None,
    start_month=4,
    annual_band=1,
    work_band=1,
    month_night_band=1,
    year_night_band=1,
    allow_shift_reassignment=True,
    time_limit=6000,
    stage_seconds=120,
    seed_seconds=70,
    workers=4,
    external_tasks=[
    {'key': 'job-001', 'employee_id': 1, 'day': '2027-03-30', 'hours': 48},
    {'key': 'job-002', 'employee_id': 3, 'day': '2027-03-30', 'hours': 56},
    {'key': 'job-003', 'employee_id': 7, 'day': '2027-03-30', 'hours': 72},
    {'key': 'job-004', 'employee_id': 9, 'day': '2027-03-30', 'hours': 24},
    {'key': 'job-005', 'employee_id': 11, 'day': '2027-03-30', 'hours': 42},],
)
REPLAN = dict(
    snapshot_path=None,
    effective_from="2027-07-01",
    changes=[
        {
            "employee_id": 22,
            "name": "New",
            "role": "SHIFT",
            "leader": False,
            "can_night": True,
            "can_morning": True,
            "can_afternoon": True,
        }
    ],
    work_band=1,
    month_work_band=1,
    month_night_band=1,
    year_night_band=1,
    time_limit=600,
    stage_seconds=25,
    hard_seconds=60,
    warm_start_seconds=90,
    ot_seed_seconds=45,
    workers=4,
    external_tasks=[],
)
REPAIR = dict(
    snapshot_path=None,
    month="2027-03",
    as_of="2027-02-25T09:00:00+07:00",
    changes=[
        # ID 4
        {"day": "2027-03-01", "employee_id": 4, "code": "BKD"},
        {"day": "2027-03-02", "employee_id": 4, "code": "BKD"},
        {"day": "2027-03-03", "employee_id": 4, "code": "BKD"},
        {"day": "2027-03-26", "employee_id": 4, "code": "BKD"},
        {"day": "2027-03-27", "employee_id": 4, "code": "BKD"},

        # ID 6
        {"day": "2027-03-18", "employee_id": 6, "code": "BKD"},
        {"day": "2027-03-19", "employee_id": 6, "code": "BKD"},

        # ID 5
        {"day": "2027-03-06", "employee_id": 5, "code": "BKD"},
        {"day": "2027-03-11", "employee_id": 5, "code": "BKD"},
        {"day": "2027-03-12", "employee_id": 5, "code": "BKD"},
        {"day": "2027-03-13", "employee_id": 5, "code": "BKD"},

        # ID 13
        {"day": "2027-03-05", "employee_id": 13, "code": "BKD"},
        {"day": "2027-03-12", "employee_id": 13, "code": "BKD"},

        # ID 1
        {"day": "2027-03-04", "employee_id": 1, "code": "BKD"},
        {"day": "2027-03-05", "employee_id": 1, "code": "BKD"},

        # ID 11
        {"day": "2027-03-04", "employee_id": 11, "code": "BKD"},
        {"day": "2027-03-05", "employee_id": 11, "code": "BKD"},
        {"day": "2027-03-28", "employee_id": 11, "code": "BKD"},
        {"day": "2027-03-29", "employee_id": 11, "code": "BKD"},
        {"day": "2027-03-30", "employee_id": 11, "code": "BKD"},
        {"day": "2027-03-31", "employee_id": 11, "code": "BKD"},

        # ID 9
        {"day": "2027-03-04", "employee_id": 9, "code": "BKD"},
        {"day": "2027-03-05", "employee_id": 9, "code": "BKD"},
        {"day": "2027-03-26", "employee_id": 9, "code": "BKD"},
        {"day": "2027-03-27", "employee_id": 9, "code": "BKD"},
        {"day": "2027-03-28", "employee_id": 9, "code": "BKD"},
    ],
    extra_changes=2,
    preserve_work_budget=True,
    work_band=1,
    night_band=1,
    time_limit=300,
    stage_seconds=30,
    hard_seconds=60,
    workers=4,
)
TET_REPAIR = dict(
    snapshot_path=None,
    month="2027-02",
    as_of="2027-01-31T09:00:00+07:00",
    core_days=[
        "2027-02-04",
        "2027-02-05",
        "2027-02-06",
        "2027-02-07",
    ],
    changes=[],
    max_edits=None,
    preserve_work_budget=True,
    time_limit=300,
    stage_seconds=25,
    workers=4,
)
# External task format; stable key prevents duplication when snapshots are chained:
# {'key':'job-001','employee_id':1,'day':'2027-06-30','hours':120}
# AS_OF is explicit operational/simulation time with timezone; no automatic guess.
