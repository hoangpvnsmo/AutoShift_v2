import json
import unittest
from autoshift.context import build_context
from autoshift.storage.database import connect, initialize, transaction
from autoshift.storage.demo import seed_demo
from autoshift.storage.repository import Repository


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        initialize(self.db)
        seed_demo(self.db)
        self.repo = Repository(self.db)

    def tearDown(self):
        self.db.close()

    def context(self, start="2027-03-01", end="2027-03-31", **kwargs):
        return build_context(self.repo, start, end, **kwargs)

    def version(self, month, kind, rows):
        # Storage-only test fixture: not a validated roster.
        with transaction(self.db):
            self.db.execute(
                "INSERT OR IGNORE INTO input_snapshots(digest,payload_json) VALUES('test','{}')"
            )
            vid = self.db.execute(
                "INSERT INTO schedule_versions(month,kind,snapshot_id,report_json) VALUES(?,?,(SELECT id FROM input_snapshots WHERE digest='test'),'{}')",
                (month, kind),
            ).lastrowid
            self.db.executemany(
                "INSERT INTO assignments VALUES(?,?,?,?)", [(vid, *r) for r in rows]
            )
            self.db.execute("UPDATE schedule_versions SET sealed=1 WHERE id=?", (vid,))
        return vid

    def test_month(self):
        c = self.context()
        self.assertEqual(len(c.days), 31)
        self.assertEqual(len(c.employees), 21)
        self.assertEqual(sum(map(len, c.demands.values())), 93)
        self.assertEqual(c.standard_work["2027-03"][5], 23)
        self.assertEqual(c.standard_work["2027-03"][6], 23)
        self.assertEqual(c.demands["2027-03-15"][2]["min_staff"], 4)
        self.assertEqual(c.demands["2027-03-14"][2]["min_staff"], 3)

    def test_annual_permissions(self):
        c = self.context("2027-01-01", "2027-12-31")
        self.assertEqual(len(c.days), 365)
        self.assertEqual(len(c.months), 12)
        for day, n in [("2027-03-31", 3), ("2027-04-01", 5), ("2027-06-01", 3)]:
            self.assertEqual(sum(p["admin_support"] for p in c.staff[day].values()), n)

    def test_partial_range(self):
        self.repo.set_holiday("2027-03-15", "Synthetic holiday")
        c = self.context("2027-03-15", "2027-03-16")
        self.assertEqual(len(c.days), 2)
        self.assertEqual([r["code"] for r in c.requests], ["DT", "CT"])
        self.assertEqual(c.holidays, {"2027-03-15": "Synthetic holiday"})
        self.assertEqual(c.standard_work["2027-03"][6], 23)  # no implicit proration

    def test_effective_requests(self):
        self.repo.add_request(1, "2027-03-05", "PREFER", "OFF")
        self.repo.add_request(1, "2027-03-06", "PREFER", "OFF", status="APPROVED")
        c = self.context()
        self.assertEqual(len(c.requests), 4)
        self.assertTrue(all(r["status"] in ("APPROVED", "APPLIED") for r in c.requests))

    def test_missing_boundary_not_off(self):
        c = self.context()
        self.assertEqual(len(c.boundary), 12)
        self.assertEqual(c.boundary["2027-02-28"], {})
        self.assertEqual(c.boundary_sources["2027-02-28"], "MISSING")
        self.assertTrue(any("Biên trước" in x for x in c.warnings))
        self.assertTrue(any("shift_hours" in x for x in c.warnings))

    def test_seed_boundary(self):
        with transaction(self.db):
            self.db.execute("INSERT INTO boundary_seeds VALUES(1,'2027-02-28','1')")
        c = self.context()
        self.assertEqual(c.boundary["2027-02-28"], {1: "1"})
        self.assertEqual(c.boundary_sources["2027-02-28"], "SEED")
        self.assertTrue(any("Biên trước" in x for x in c.warnings))

    def test_reference_explicit(self):
        vid = self.version("2027-03", "V0", [(1, "2027-03-01", "2")])
        c = self.context(reference_versions={"2027-03": vid})
        self.assertEqual(c.reference["2027-03-01"], {1: "2"})
        self.assertTrue(any("lịch tham chiếu" in w for w in c.warnings))
        self.assertEqual(self.context().reference, {})
        with self.assertRaises(ValueError):
            self.context(
                reference_versions={"2027-03": self.version("2027-02", "V0", [])}
            )

    def test_approved_v2_boundary_over_v0(self):
        v0, v1, v2 = [
            self.version("2027-02", kind, [(1, "2027-02-28", code)])
            for kind, code in [("V0", "2"), ("V1", "3"), ("V2", "1")]
        ]
        with transaction(self.db):
            self.db.execute(
                "UPDATE months SET v0_id=?,v1_id=?,v2_id=?,v1_approved_at='test',v1_approved_by='test' WHERE month='2027-02'",
                (v0, v1, v2),
            )
        c = self.context()
        self.assertEqual(c.boundary["2027-02-28"], {1: "1"})
        self.assertEqual(c.boundary_sources["2027-02-28"], f"V2:{v2}")

    def test_v0_future_boundary(self):
        vid = self.version("2027-04", "V0", [(1, "2027-04-01", "3")])
        with transaction(self.db):
            self.db.execute("UPDATE months SET v0_id=? WHERE month='2027-04'", (vid,))
        c = self.context()
        self.assertEqual(c.boundary["2027-04-01"], {1: "3"})
        self.assertEqual(c.boundary_sources["2027-04-01"], f"V0:{vid}")

    def test_json_and_read_only(self):
        before = self.db.total_changes
        c = self.context()
        self.assertEqual(self.db.total_changes, before)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(
            json.loads(c.to_json())["staff"]["2027-03-01"]["1"]["role"], "SHIFT"
        )

    def test_invalid_range(self):
        for start, end in [
            ("2027-03-31", "2027-03-01"),
            ("2027-02-30", "2027-03-01"),
            ("2028-01-01", "2028-01-31"),
        ]:
            with self.assertRaises(ValueError):
                self.context(start, end)
        with self.assertRaises(ValueError):
            self.context(history_days=-1)

    def test_confirmed_overtime_only(self):
        with transaction(self.db):
            self.db.execute(
                "INSERT INTO overtime_entries(employee_id,day,minutes,description,status) VALUES(1,'2027-03-01',60,'demo','DRAFT')"
            )
            self.db.execute(
                "INSERT INTO overtime_entries(employee_id,day,minutes,description,status,confirmed_by,confirmed_at) VALUES(1,'2027-03-02',60,'demo','CONFIRMED','test','test')"
            )
        self.assertEqual(len(self.context().overtime_entries), 1)
