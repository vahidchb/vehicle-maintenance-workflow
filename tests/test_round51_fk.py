"""راوند ۵۱ — فارن‌کی equipment_id به‌جای کپی متن پلاک.

نقد وحید (۲۰۲۶-۱۲-۱۴): رابطه ارزیابی و تجهیز باید فارن‌کی آیدی تجهیز
باشد، نه اینکه پلاک دوباره روی ارزیابی (و خرابی/درخواست/حکم کار)
ذخیره شود. همان کپی متنی ریشه باگ راوند ۵۰ بود.

این تست‌ها:
- اسکیمای تازه: ستون plate در فرزندها نیست، equipment_id فارن‌کی است.
- ارزیابی با equipment_id ذخیره می‌شود و DTO پلاک را از JOIN می‌گیرد.
- تغییر پلاک تاریخچه را نمی‌شکند (تک‌ردیفی، بدون cascade).
- مهاجرت دیتابیس قدیمی: شکل‌های پلاک (ارقام فارسی، «ایران NN»،
  بی‌خط) به تجهیز وصل می‌شوند؛ ردیف بی‌تجهیز می‌ماند
  (equipment_id=NULL) و پلاکش در legacy_plate_orphans حفظ و قابل
  پیدا کردن است؛ شکل مبهم (همتای بی‌خط+خط‌دار) حدس زده نمی‌شود.
- مهاجرت idempotent است (اجرای دوباره بی‌ضرر).

اجرا:
    python -m unittest discover -s tests -v
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import db, store, vehicle_context, workflow

CHILD_TABLES = ("evaluations", "inspections", "faults",
                "repair_requests", "work_orders", "pending_confirmations")


def _columns(table: str) -> set[str]:
    with db.connect() as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


class FkSchemaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_plate_column_on_children(self):
        for table in CHILD_TABLES + ("vehicle_context",):
            self.assertNotIn("plate", _columns(table), table)
        self.assertIn("plate", _columns("equipment"))
        for table in ("evaluations", "inspections",
                      "pending_confirmations", "vehicle_context"):
            self.assertIn("equipment_id", _columns(table), table)

    def test_equipment_id_is_foreign_key(self):
        with db.connect() as conn:
            fks = conn.execute(
                "PRAGMA foreign_key_list(evaluations)").fetchall()
        targets = {(row[2], row[3], row[4]) for row in fks}
        self.assertIn(("equipment", "equipment_id", "tracking"), targets)

    def test_evaluation_stored_with_equipment_id(self):
        vehicle = store.add_vehicle("45ن445-ایران 41", "سمند LX",
                                    unit="یگان تست")
        ev = store.add_evaluation("۴۵ن۴۴۵-۴۱", "", "ارزیابی")
        self.assertEqual(ev["equipment_id"], vehicle["tracking"])
        self.assertEqual(ev["plate"], "45ن445-41")
        stored = store.get_evaluation(ev["tracking"])
        self.assertEqual(stored["equipment_id"], vehicle["tracking"])
        self.assertEqual(stored["plate"], "45ن445-41")

    def test_plate_change_keeps_history(self):
        vehicle = store.add_vehicle("123", "سمند LX", unit="یگان تست")
        ev = store.add_evaluation("123", "موتور", "ارزیابی")
        fault = store.add_fault(ev["tracking"], "گیربکس خرابه",
                                severity="غیر عملیاتی", impact=60)
        pending = store.add_pending_confirmation(
            "123", "سمند LX", ev["tracking"], fault["tracking"],
            "گیربکس خرابه", fault_ids=[fault["tracking"]])
        vehicle_context.refresh_vehicle_context("123")
        vehicle_context.set_prompt_override("123", "دستور خاص")

        result = store.update_equipment_plate("123", "12ب345-11")
        self.assertTrue(result["ok"], result)

        # همه DTOها پلاک تازه را نشان می‌دهند، بدون cascade.
        self.assertEqual(store.get_evaluation(ev["tracking"])["plate"],
                         "12ب345-11")
        self.assertEqual(store.get_fault(fault["tracking"])["plate"],
                         "12ب345-11")
        self.assertEqual(
            store.get_pending_confirmation(
                pending["confirmation_id"])["plate"], "12ب345-11")
        history = store.vehicle_history("12ب345-11")
        self.assertEqual([e["tracking"] for e in history["evaluations"]],
                         [ev["tracking"]])
        self.assertEqual([f["tracking"] for f in history["faults"]],
                         [fault["tracking"]])
        ctx = vehicle_context.load_vehicle_context("12ب345-11")
        self.assertEqual(ctx["equipment_id"], vehicle["tracking"])
        self.assertEqual(ctx["prompt_override"], "دستور خاص")
        # مرحله با پلاک تازه پیدا می‌شود (خرابی در تاییدیه است، پس
        # قدم بعدی ثبت خرابی تازه/ارزیابی است — نه «ثبت تجهیز»).
        stage = workflow.current_stage("12ب345-11")
        self.assertEqual(stage["stage_key"], "evaluation")

    def test_unknown_vehicle_evaluation_kept_reachable(self):
        ev = store.add_evaluation("99ز999-99", "", "بدون تجهیز")
        self.assertIsNone(ev["equipment_id"])
        stored = store.get_evaluation(ev["tracking"])
        self.assertEqual(stored["plate"], "99ز999-99")
        found = store.evaluations_for_plate("99ز999-99")
        self.assertEqual([e["tracking"] for e in found], [ev["tracking"]])


OLD_SCHEMA = """
CREATE TABLE equipment (
    tracking TEXT PRIMARY KEY, plate TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '',
    unit_code TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '',
    extra_data TEXT NOT NULL DEFAULT '{}');
CREATE TABLE inspections (
    tracking TEXT PRIMARY KEY, plate TEXT NOT NULL,
    subsystem TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
    extra_data TEXT NOT NULL DEFAULT '{}');
CREATE TABLE evaluations (
    tracking TEXT PRIMARY KEY, plate TEXT NOT NULL,
    inspection_id TEXT REFERENCES inspections(tracking),
    subsystem TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL DEFAULT '', created_by TEXT NOT NULL DEFAULT 'شما',
    readiness INTEGER NOT NULL DEFAULT 100,
    status TEXT NOT NULL DEFAULT 'عملیاتی', summary TEXT NOT NULL,
    extra_data TEXT NOT NULL DEFAULT '{}');
CREATE TABLE faults (
    tracking TEXT PRIMARY KEY,
    evaluation_id TEXT NOT NULL REFERENCES evaluations(tracking),
    plate TEXT NOT NULL, description TEXT NOT NULL,
    subsystem TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'باز',
    severity TEXT NOT NULL DEFAULT 'عملیاتی',
    impact INTEGER NOT NULL DEFAULT 5, bank_id TEXT NOT NULL DEFAULT '',
    extra_data TEXT NOT NULL DEFAULT '{}');
CREATE TABLE repair_requests (
    tracking TEXT PRIMARY KEY,
    evaluation_id TEXT NOT NULL REFERENCES evaluations(tracking),
    fault_id TEXT NOT NULL DEFAULT '', plate TEXT NOT NULL,
    description TEXT NOT NULL, status TEXT NOT NULL,
    date TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'شما',
    extra_data TEXT NOT NULL DEFAULT '{}');
CREATE TABLE work_orders (
    tracking TEXT PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES repair_requests(tracking),
    plate TEXT NOT NULL, shop TEXT NOT NULL, parts TEXT NOT NULL,
    status TEXT NOT NULL, garage_id TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL DEFAULT '', end_date TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'شما',
    extra_data TEXT NOT NULL DEFAULT '{}');
CREATE TABLE pending_confirmations (
    confirmation_id TEXT PRIMARY KEY, plate TEXT NOT NULL,
    equipment TEXT NOT NULL,
    evaluation_id TEXT NOT NULL REFERENCES evaluations(tracking),
    fault_id TEXT NOT NULL DEFAULT '', fault TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '', inspection_json TEXT,
    fault_ids TEXT NOT NULL DEFAULT '[]',
    extra_data TEXT NOT NULL DEFAULT '{}');
CREATE TABLE vehicle_context (
    plate TEXT PRIMARY KEY, stage TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '', open_items TEXT NOT NULL DEFAULT '[]',
    prompt_override TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '');
"""


class FkMigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "old.db")
        conn = sqlite3.connect(self.path)
        conn.executescript(OLD_SCHEMA)
        conn.executemany(
            "INSERT INTO equipment (tracking, plate, name) VALUES (?, ?, ?)",
            [("EQ-1", "45ن445-41", "سمند LX"),
             ("EQ-2", "12ب34511", "پژو بی‌خط"),
             ("EQ-3", "12ب345-11", "پژو خط‌دار")])
        conn.executemany(
            "INSERT INTO evaluations (tracking, plate, summary)"
            " VALUES (?, ?, 'قدیمی')",
            [("EV-1", "۴۵ن۴۴۵-۴۱"),          # ارقام فارسی
             ("EV-2", "45ن445-ایران 41"),     # شکل ایران
             ("EV-3", "99ز999-99"),           # بی‌تجهیز
             ("EV-4", "12ب345ایران 11"),      # مبهم: دو همتا
             ("EV-5", "12ب34511")])           # دقیق: همتای بی‌خط
        conn.execute(
            "INSERT INTO faults (tracking, evaluation_id, plate,"
            " description) VALUES ('FLT-1', 'EV-1', '۴۵ن۴۴۵-۴۱', 'گیربکس')")
        conn.execute(
            "INSERT INTO repair_requests (tracking, evaluation_id, plate,"
            " description, status) VALUES ('REQ-1', 'EV-1', '45ن44541',"
            " 'تعمیر', 'تایید شده')")
        conn.execute(
            "INSERT INTO work_orders (tracking, request_id, plate, shop,"
            " parts, status) VALUES ('WO-1', 'REQ-1', '45ن445-41',"
            " 'تعمیرگاه', '', 'باز')")
        conn.execute(
            "INSERT INTO inspections (tracking, plate, subsystem)"
            " VALUES ('INSP-1', '45ن44541', 'موتور')")
        conn.execute(
            "INSERT INTO pending_confirmations (confirmation_id, plate,"
            " equipment, evaluation_id) VALUES ('CONF-1', '۴۵ن۴۴۵-۴۱',"
            " 'سمند LX', 'EV-2')")
        conn.executemany(
            "INSERT INTO vehicle_context (plate, prompt_override)"
            " VALUES (?, ?)",
            [("45ن44541", "دستور خاص"), ("77x", "دستور یتیم")])
        conn.commit()
        conn.close()
        store.set_db_path(self.path)
        store.init_db()  # مهاجرت موقع استارت

    def tearDown(self):
        self.tmp.cleanup()

    def test_variant_plates_backfilled(self):
        self.assertEqual(store.get_evaluation("EV-1")["equipment_id"], "EQ-1")
        self.assertEqual(store.get_evaluation("EV-2")["equipment_id"], "EQ-1")
        self.assertEqual(store.get_evaluation("EV-1")["plate"], "45ن445-41")
        self.assertEqual(store.get_inspection("INSP-1")["equipment_id"],
                         "EQ-1")
        self.assertEqual(store.get_fault("FLT-1")["plate"], "45ن445-41")
        self.assertEqual(store.get_request("REQ-1")["plate"], "45ن445-41")
        self.assertEqual(store.get_work_order("WO-1")["plate"], "45ن445-41")
        pending = store.get_pending_confirmation("CONF-1")
        self.assertEqual(pending["equipment_id"], "EQ-1")
        self.assertEqual(pending["plate"], "45ن445-41")
        for table in CHILD_TABLES + ("vehicle_context",):
            self.assertNotIn("plate", _columns(table), table)

    def test_exact_twin_wins_ambiguous_not_guessed(self):
        self.assertEqual(store.get_evaluation("EV-5")["equipment_id"], "EQ-2")
        ambiguous = store.get_evaluation("EV-4")
        self.assertIsNone(ambiguous["equipment_id"])
        self.assertEqual(ambiguous["plate"], "12ب345ایران 11")

    def test_unmatched_row_preserved_and_reachable(self):
        orphan = store.get_evaluation("EV-3")
        self.assertIsNone(orphan["equipment_id"])
        self.assertEqual(orphan["plate"], "99ز999-99")
        found = store.evaluations_for_plate("99ز999-99")
        self.assertEqual([e["tracking"] for e in found], ["EV-3"])
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT table_name, tracking, plate"
                " FROM legacy_plate_orphans"
                " WHERE table_name = 'evaluations'"
                " ORDER BY tracking").fetchall()
        self.assertEqual([(r[1], r[2]) for r in rows],
                         [("EV-3", "99ز999-99"),
                          ("EV-4", "12ب345ایران 11")])

    def test_vehicle_context_migrated(self):
        ctx = vehicle_context.load_vehicle_context("45ن445-41")
        self.assertEqual(ctx["equipment_id"], "EQ-1")
        self.assertEqual(ctx["prompt_override"], "دستور خاص")
        with db.connect() as conn:
            row = conn.execute(
                "SELECT plate, detail FROM legacy_plate_orphans"
                " WHERE table_name = 'vehicle_context'").fetchone()
        self.assertEqual(row[0], "77x")
        self.assertIn("دستور یتیم", row[1])

    def test_migration_idempotent(self):
        with db.connect() as conn:
            before = conn.execute(
                "SELECT COUNT(*) FROM legacy_plate_orphans").fetchone()[0]
            db.migrate(conn)
            db.migrate(conn)
            after = conn.execute(
                "SELECT COUNT(*) FROM legacy_plate_orphans").fetchone()[0]
        self.assertEqual(before, after)
        self.assertEqual(store.get_evaluation("EV-1")["equipment_id"], "EQ-1")


if __name__ == "__main__":
    unittest.main()
