"""تست‌های کانتکس هر خودرو (راوند ۱۵) — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

هر تست یک دیتابیس موقت تازه می‌سازد (VEHICLE_DB_PATH عوض نمی‌شود؛
set_db_path صدا زده می‌شود)، پس دیتابیس واقعی دست نمی‌خورد و
هیچ فراخوانی به مدل (LLM) نمی‌شود — همه‌چیز قطعی است.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import db, store, vehicle_context, workflow
from maintenance.seed import seed_demo_data


class VehicleContextTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_refresh_creates_row_for_seeded_samand(self):
        """بعد از seed، سمند (۱۲۳) ردیف کانتکس دارد؛ مرحله‌اش درخواست است."""
        self.assertTrue(seed_demo_data())
        row = vehicle_context.refresh_vehicle_context("123")
        self.assertIsNotNone(row)
        self.assertEqual(row["stage"], "تایید درخواست")
        self.assertIn("سمند LX", row["summary"])
        kinds = {(i["kind"], i["tracking"]) for i in row["open_items"]}
        # خرابی سیلندر بدون درخواست + درخواست در انتظار تایید
        self.assertIn(("fault", "FLT-001"), kinds)
        self.assertIn(("request", "REQ-001"), kinds)

    def test_block_contains_plate_stage_and_open_items(self):
        """بلوک پلاک، نام و مرحله و موارد باز را دارد و کوتاه است."""
        seed_demo_data()
        vehicle_context.refresh_vehicle_context("123")
        block = vehicle_context.build_vehicle_block("123")
        self.assertIn("123", block)
        self.assertIn("سمند LX", block)
        self.assertIn("تایید درخواست", block)
        self.assertIn("REQ-001", block)
        self.assertLess(len(block), 600, "بلوک باید کوتاه بماند")

    def test_system_prompt_unchanged_without_plate(self):
        """بدون پلاک یا با پلاک ناشناس، پرامپت سراسری عیناً برمی‌گردد."""
        seed_demo_data()
        base = "پرامپت سراسری"
        self.assertEqual(vehicle_context.system_prompt_for_plate(base, ""), base)
        self.assertEqual(vehicle_context.system_prompt_for_plate(base, None), base)
        self.assertEqual(vehicle_context.system_prompt_for_plate(base, "999"), base)

    def test_system_prompt_gets_block_for_known_plate(self):
        """با پلاک ثبت‌شده، بلوک به انتهای پرامپت سراسری اضافه می‌شود."""
        seed_demo_data()
        vehicle_context.refresh_vehicle_context("456")
        prompt = vehicle_context.system_prompt_for_plate("پرامپت سراسری", "456")
        self.assertTrue(prompt.startswith("پرامپت سراسری"))
        self.assertIn("[اطلاعات خودروی فعال]", prompt)
        self.assertIn("پژو", prompt)

    def test_refresh_after_approve_and_work_order_changes_stage(self):
        """ثبت حکم کار روی درخواست تاییدشده، مرحله جدول را عوض می‌کند."""
        seed_demo_data()
        vehicle_context.refresh_vehicle_context("123")
        # درخواست سمند با تایید مودال از قبل تایید شده است (راوند ۵۲)
        row = vehicle_context.refresh_vehicle_context("123")
        self.assertEqual(row["stage"], "تایید درخواست")
        self.assertTrue(workflow.register_work_order_step(
            "REQ-001", "تعمیرگاه تست", "قطعه تست")["ok"])
        row = vehicle_context.refresh_vehicle_context("123")
        self.assertEqual(row["stage"], "ثبت حکم کار")
        # راوند ۵۴: درخواست «در حال انجام» تا اتمام همه حکم‌هایش
        # مورد باز است و حکم بازش در متن می‌آید
        kinds = {(i["kind"], i["tracking"]) for i in row["open_items"]}
        self.assertIn(("request", "REQ-001"), kinds)
        item = next(i for i in row["open_items"]
                    if i["tracking"] == "REQ-001")
        self.assertIn("در حال انجام", item["text"])

    def test_unknown_plate_has_no_row_or_block(self):
        """پلاک ثبت‌نشده ردیف نمی‌گیرد و بلوکی ندارد."""
        self.assertIsNone(vehicle_context.load_vehicle_context("999"))
        self.assertIsNone(vehicle_context.refresh_vehicle_context("999"))
        self.assertEqual(vehicle_context.build_vehicle_block("999"), "")

    def test_prompt_override_survives_refresh(self):
        """دستور اضافه مخصوص خودرو با refresh پاک نمی‌شود و در بلوک می‌آید."""
        seed_demo_data()
        self.assertTrue(vehicle_context.set_prompt_override(
            "123", "این خودرو فقط صبح‌ها سرویس می‌شود."))
        vehicle_context.refresh_vehicle_context("123")
        row = vehicle_context.load_vehicle_context("123")
        self.assertEqual(row["prompt_override"], "این خودرو فقط صبح‌ها سرویس می‌شود.")
        self.assertIn("فقط صبح‌ها", vehicle_context.build_vehicle_block("123"))
        # پاک کردن override
        self.assertTrue(vehicle_context.set_prompt_override("123", ""))
        self.assertEqual(
            vehicle_context.load_vehicle_context("123")["prompt_override"], "")

    def test_seed_creates_context_rows(self):
        """seed خودش ردیف کانتکس هر سه خودرو را می‌سازد.

        راوند ۱۶: پژو حکم کارش بسته شده و ارزیابی سیستمی دارد (مرحله
        «ثبت ارزیابی»)؛ پراید هنوز ارزیابی ندارد (مرحله «ثبت ارزیابی»).
        """
        self.assertTrue(seed_demo_data())
        peugeot = vehicle_context.load_vehicle_context("456")
        self.assertIsNotNone(peugeot)
        self.assertEqual(peugeot["stage"], "ثبت ارزیابی")
        pride = vehicle_context.load_vehicle_context("789")
        self.assertIsNotNone(pride)
        self.assertEqual(pride["stage"], "ثبت ارزیابی")

    def test_migrate_creates_table_on_old_db(self):
        """دیتابیس قدیمی بدون جدول vehicle_context با migrate جدول را می‌گیرد."""
        seed_demo_data()
        with db.connect() as conn:
            conn.execute("DROP TABLE vehicle_context")
            db.migrate(conn)
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertIn("vehicle_context", tables)
        # و بعد از migrate دوباره می‌شود refresh کرد
        row = vehicle_context.refresh_vehicle_context("123")
        self.assertIsNotNone(row)


if __name__ == "__main__":
    unittest.main()
