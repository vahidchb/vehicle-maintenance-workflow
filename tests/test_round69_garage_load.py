"""راوند ۶۹: گاراژ لود نمی‌شد — پلاک بدفرم حذف منطقی + کوئری سبک.

- لیست تجهیزات فقط پلاک رسمی نشان می‌دهد؛ بدفرم در لیست و تعداد
  کل نیست ولی در دیتابیس می‌ماند و جستجوی دقیق پیدایش می‌کند.
- صفحه اول روی دیتای متوسط (۲۰ هزار تجهیز + ارزیابی) زیر یک ثانیه.
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import db, store


class Round69GarageLoadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.set_db_path(Path(self.tmp.name) / "test.db")
        db.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_malformed_hidden_exact_search_finds(self):
        store.add_vehicle("12ب345-11", "سمند", "سواری")
        store.add_vehicle("123", "پراید", "سواری")
        _, _, total, records = store.list_records_page("equipment", 1, 12)
        self.assertEqual(total, 1)
        self.assertEqual([r["plate"] for r in records], ["12ب345-11"])
        _, _, total, records = store.list_records_page(
            "equipment", 1, 12, q="123")
        self.assertEqual(total, 1)
        self.assertEqual(records[0]["plate"], "123")
        self.assertIsNotNone(store.get_vehicle("123"))

    def test_page_fast_on_medium_data(self):
        letters = "بجدرسصطقکلمنوهی"
        with db.connect() as conn:
            conn.executemany(
                "INSERT INTO equipment (tracking, plate, name)"
                " VALUES (?, ?, 'سمند')",
                [(f"EQ-{i:06d}",
                  f"{10 + (i // 900) % 89}{letters[(i // 900) % 15]}"
                  f"{100 + i % 900}-{10 + i % 89}")
                 for i in range(20000)])
            conn.executemany(
                "INSERT INTO evaluations"
                " (tracking, equipment_id, summary, readiness, status)"
                " VALUES (?, ?, 'ارزیابی', 80, 'عملیاتی')",
                [(f"EV-{i:06d}", f"EQ-{i:06d}") for i in range(20000)])
        start = time.time()
        _, _, total, records = store.list_records_page("equipment", 1, 12)
        elapsed = time.time() - start
        self.assertEqual(total, 20000)
        self.assertEqual(len(records), 12)
        self.assertEqual(records[0]["readiness"], 80)
        self.assertLess(elapsed, 1.0)


if __name__ == "__main__":
    unittest.main()
