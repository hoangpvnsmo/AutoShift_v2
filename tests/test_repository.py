import sqlite3
import unittest
from autoshift.storage.database import connect, initialize
from autoshift.storage.demo import seed_demo
from autoshift.storage.repository import Repository


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        initialize(self.db)
        seed_demo(self.db)
        self.repo = Repository(self.db)

    def tearDown(self):
        self.db.close()

    def test_employee(self):
        self.repo.add_employee(22, "New")
        self.repo.rename_employee(22, "New name")
        self.assertEqual(self.repo.list_employees()[-1]["name"], "New name")
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.add_employee(22, "Duplicate")

    def test_staff_dates(self):
        for day, n in [
            ("2027-03-31", 3),
            ("2027-04-01", 5),
            ("2027-05-31", 5),
            ("2027-06-01", 3),
        ]:
            self.assertEqual(
                sum(p["admin_support"] for p in self.repo.staff_on(day)), n
            )

    def test_staff_change(self):
        self.repo.change_staff(
            7,
            "2027-07-01",
            role="ADMIN",
            can_night=False,
            can_morning=False,
            can_afternoon=False,
        )
        a, b = self.repo.staff_history(7)
        self.assertEqual(
            (a["role"], a["ends_before"], b["role"], b["starts_on"]),
            ("SHIFT", "2027-07-01", "ADMIN", "2027-07-01"),
        )

    def test_change_preserves_future(self):
        self.repo.change_staff(20, "2027-02-01", admin_support=True, can_morning=True)
        self.assertEqual(len(self.repo.staff_history(20)), 4)
        self.assertEqual(self.repo.staff_history(20)[-1]["admin_support"], 0)

    def test_change_rollback(self):
        before = self.repo.staff_history(7)
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.change_staff(7, "2027-07-01", role="ADMIN")
        self.assertEqual(self.repo.staff_history(7), before)

    def test_period_insert(self):
        self.repo.add_employee(22, "New")
        self.repo.add_staff_period(22, "2027-06-01", None, role="SHIFT", can_night=True)
        self.assertEqual(self.repo.staff_on("2027-06-01")[-1]["employee_id"], 22)
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.add_staff_period(22, "2027-06-02", None, role="SHIFT")

    def test_quota(self):
        self.assertEqual(self.repo.standard_work("2027-03", 5), 23)
        self.repo.set_quota("2027-03", 5, 20)
        self.assertEqual(self.repo.standard_work("2027-03", 5), 20)
        self.assertEqual(self.repo.standard_work("2027-03", 6), 23)
        self.repo.set_quota("2027-03", 6, 21)
        self.assertEqual(self.repo.standard_work("2027-03", 6), 21)

    def test_profile_month(self):
        pid = self.repo.add_rule_profile(
            "test", 1, {"default_min_staff": 4, "default_min_leaders": 1}
        )
        self.repo.set_month("2027-03", pid, 22)
        self.assertEqual(self.repo.month_config("2027-03")["profile_name"], "test")
        self.assertEqual(self.repo.standard_work("2027-03", 6), 22)
        self.assertEqual(self.repo.demand_on("2027-03-14", 2)["min_staff"], 4)

    def test_demand(self):
        self.assertEqual(self.repo.demand_on("2027-03-14", 2)["min_staff"], 3)
        self.assertEqual(self.repo.demand_on("2027-03-15", 2)["min_staff"], 4)
        self.repo.set_demand("2027-03-15", 2, 5, 2, 5)
        self.assertEqual(self.repo.demand_on("2027-03-15", 2)["exact_staff"], 5)

    def test_holidays(self):
        self.repo.set_holiday("2027-03-01", "Demo holiday")
        self.assertEqual(self.repo.holidays_in("2027-03")[0]["name"], "Demo holiday")

    def test_request(self):
        rid = self.repo.add_request(6, "2027-03-20", "PREFER", "OFF")
        self.assertEqual(len(self.repo.requests_in("2027-03", effective_only=True)), 3)
        self.repo.set_request_status(rid, "APPROVED")
        self.assertEqual(len(self.repo.requests_in("2027-03", effective_only=True)), 4)
        self.repo.set_request_status(rid, "CANCELLED")
        self.assertEqual(len(self.repo.requests_in("2027-03", effective_only=True)), 3)

    def test_invalid_dates(self):
        for day in ["2027-02-30", "20270301", "2027-3-1"]:
            with self.assertRaises(ValueError):
                self.repo.staff_on(day)
        with self.assertRaises(ValueError):
            self.repo.month_config("2027-13")

    def test_request_conflict(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.add_request(7, "2027-03-15", "FIXED", "CT")


if __name__ == "__main__":
    unittest.main()
