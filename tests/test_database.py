import sqlite3
import unittest
from autoshift.storage.database import (
    connect,
    initialize,
    transaction,
    table_names,
    EXPECTED_TABLES,
)
from autoshift.storage.demo import seed_demo


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        initialize(self.db)
        seed_demo(self.db)

    def tearDown(self):
        self.db.close()

    def test_schema(self):
        self.assertEqual(table_names(self.db), EXPECTED_TABLES)
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        initialize(self.db)

    def test_demo_staff(self):
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM employees").fetchone()[0], 21
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM months").fetchone()[0], 12
        )
        for day, expected in [
            ("2027-03-31", 3),
            ("2027-04-01", 5),
            ("2027-05-31", 5),
            ("2027-06-01", 3),
        ]:
            n = self.db.execute(
                """SELECT count(*) FROM staff_periods WHERE role='ADMIN'
                AND admin_support=1 AND starts_on<=? AND (ends_before IS NULL OR ends_before>?)""",
                (day, day),
            ).fetchone()[0]
            self.assertEqual(n, expected)

    def test_overlap(self):
        with self.assertRaises(sqlite3.IntegrityError), transaction(self.db):
            self.db.execute(
                "INSERT INTO staff_periods(employee_id,starts_on,role) VALUES(1,'2027-05-01','SHIFT')"
            )

    def test_invalid_admin_permission(self):
        with self.assertRaises(sqlite3.IntegrityError), transaction(self.db):
            self.db.execute(
                "UPDATE staff_periods SET can_night=1 WHERE employee_id=20 AND admin_support=0"
            )

    def test_foreign_key(self):
        with self.assertRaises(sqlite3.IntegrityError), transaction(self.db):
            self.db.execute("INSERT INTO monthly_quotas VALUES('2027-01',999,20)")

    def test_rollback(self):
        with self.assertRaises(sqlite3.IntegrityError), transaction(self.db):
            self.db.execute("INSERT INTO employees VALUES(99,'test')")
            self.db.execute("INSERT INTO employees VALUES(99,'duplicate')")
        self.assertIsNone(
            self.db.execute("SELECT id FROM employees WHERE id=99").fetchone()
        )

    def test_demo_no_overwrite(self):
        with self.assertRaises(ValueError):
            seed_demo(self.db)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM employees").fetchone()[0], 21
        )

    def test_snapshot_immutable(self):
        with transaction(self.db):
            self.db.execute(
                "INSERT INTO input_snapshots(digest,payload_json) VALUES('test','{}')"
            )
        with self.assertRaises(sqlite3.IntegrityError), transaction(self.db):
            self.db.execute("UPDATE input_snapshots SET payload_json='[]'")

    def test_version_guard(self):
        # Minimal storage fixture, deliberately not a valid roster.
        with transaction(self.db):
            self.db.execute(
                "INSERT INTO input_snapshots(digest,payload_json) VALUES('test','{}')"
            )
            self.db.execute(
                "INSERT INTO schedule_versions(id,month,kind,snapshot_id,report_json) VALUES(1,'2027-01','V0',1,'{}')"
            )
            self.db.execute("INSERT INTO assignments VALUES(1,1,'2027-01-01','OFF')")
            self.db.execute("UPDATE schedule_versions SET sealed=1 WHERE id=1")
        with self.assertRaises(sqlite3.IntegrityError), transaction(self.db):
            self.db.execute("INSERT INTO assignments VALUES(1,2,'2027-01-01','OFF')")
        with self.assertRaises(sqlite3.IntegrityError), transaction(self.db):
            self.db.execute("UPDATE months SET v1_id=1 WHERE month='2027-01'")

    def test_approved_v1_guard(self):
        # Test the pointer only; full roster validation is a later stage.
        with transaction(self.db):
            self.db.execute(
                "INSERT INTO input_snapshots(digest,payload_json) VALUES('test','{}')"
            )
            for i, kind in [(1, "V0"), (2, "V1"), (3, "V2")]:
                self.db.execute(
                    "INSERT INTO schedule_versions(id,month,kind,snapshot_id,report_json) VALUES(?,'2027-01',?,1,'{}')",
                    (i, kind),
                )
                self.db.execute(
                    "UPDATE schedule_versions SET sealed=1 WHERE id=?", (i,)
                )
            self.db.execute(
                "UPDATE months SET v0_id=1,v1_id=2,v2_id=3,v1_approved_at='test',v1_approved_by='test' WHERE month='2027-01'"
            )
        with self.assertRaises(sqlite3.IntegrityError), transaction(self.db):
            self.db.execute(
                "UPDATE months SET v1_id=NULL,v2_id=NULL,v1_approved_at=NULL,v1_approved_by=NULL WHERE month='2027-01'"
            )

    def test_refuses_legacy(self):
        db = connect(":memory:")
        try:
            db.execute("CREATE TABLE legacy(id INTEGER)")
            with self.assertRaises(ValueError):
                initialize(db)
            self.assertEqual(table_names(db), {"legacy"})
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
