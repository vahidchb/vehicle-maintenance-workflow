"""تست‌های راوند ۳۹ — استارت سریع بک‌اند.

باگ (گزارش وحید ۲۰۲۶-۱۲-۰۲ ~۱۶:۵۱، بعد از ری‌استارت برای پول راند ۳۸):
سلام ساده ۱۲ ثانیه طول می‌کشید. علت در لاگ خودش بود: هر استارت
بک‌اند ~۱۰ ثانیه فقط دو اسکن کامل می‌خواند — list_vehicles روی
۵۰۰٬۰۳۳ تجهیز (۲۷۵۰ms) + latest_readiness_by_plate با GROUP BY روی
۶٬۲۵ میلیون ارزیابی (۷۵۴۷ms) — فقط برای چک «دیتابیس خالی است؟» در
seed_demo_data، چون list_vehicles خودش latest_readiness_by_plate را
صدا می‌زند؛ یک تماس هر دو اسکن را راه می‌انداخت.

رفع: چک خالی‌بودن با store.has_equipment
(SELECT 1 FROM equipment LIMIT 1، ~۰ میلی‌ثانیه)؛ list_vehicles
دست نخورده (فقط هشدار در داک‌استرینگش که کل جدول را می‌خواند).

اجرا:
    python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import db, query_log, seed, store


class Round39Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        query_log.clear()

    def tearDown(self):
        self.tmp.cleanup()

    def _sqls(self):
        """متن همه کوئری‌های ثبت‌شده از آخرین clear (یک‌خطی‌شده)."""
        return [" ".join((e.get("sql") or "").split())
                for e in query_log.recent(100)]

    # (الف) روی دیتابیس پر، seed نباید اسکن کامل بزند
    def test_a_seed_on_nonempty_db_does_not_full_scan(self):
        """seed_demo_data روی دیتابیس پر: نه list_vehicles، نه
        latest_readiness_by_plate، و در لاگ کوئری هم اسکن کامل نیست —
        فقط SELECT 1 ... LIMIT 1."""
        self.assertTrue(seed.seed_demo_data())  # اول seed کن تا پر شود
        query_log.clear()
        with patch.object(store, "list_vehicles",
                          side_effect=AssertionError("list_vehicles صدا زده شد")), \
             patch.object(store, "latest_readiness_by_plate",
                          side_effect=AssertionError("latest_readiness_by_plate صدا زده شد")):
            self.assertFalse(seed.seed_demo_data())
        sqls = self._sqls()
        self.assertTrue(any("SELECT 1 FROM equipment LIMIT 1" in s for s in sqls),
                        f"چک LIMIT 1 در لاگ نیست: {sqls}")
        self.assertFalse(any("GROUP BY plate" in s for s in sqls),
                         f"GROUP BY کامل در لاگ استارت هست: {sqls}")
        self.assertFalse(any("FROM equipment e" in s for s in sqls),
                         f"SELECT کامل تجهیز در لاگ استارت هست: {sqls}")

    # (ب) روی دیتابیس خالی هنوز seed می‌شود
    def test_b_seed_on_empty_db_still_seeds(self):
        """دیتابیس خالی: seed_demo_data سه خودرو + یگان و پرسنل می‌سازد."""
        self.assertFalse(store.has_equipment())
        self.assertTrue(seed.seed_demo_data())
        self.assertTrue(store.has_equipment())
        plates = sorted(v["plate"] for v in store.list_vehicles())
        self.assertEqual(plates, ["123", "456", "789"])

    # (ج) list_vehicles هنوز آمادگی/وضعیت می‌دهد
    def test_c_list_vehicles_still_enriches_readiness(self):
        """list_vehicles دست نخورده: سمند ۱۲۳ آمادگی ۲۹/غیر عملیاتی،
        پژو ۴۵۶ آمادگی ۱۰۰/عملیاتی، پراید ۷۸۹ بدون ارزیابی (None)."""
        seed.seed_demo_data()
        by_plate = {v["plate"]: v for v in store.list_vehicles()}
        self.assertEqual(by_plate["123"]["readiness"], 29)
        self.assertEqual(by_plate["123"]["status"], "غیر عملیاتی")
        self.assertEqual(by_plate["456"]["readiness"], 100)
        self.assertEqual(by_plate["456"]["status"], "عملیاتی")
        self.assertIsNone(by_plate["789"]["readiness"])
        self.assertIsNone(by_plate["789"]["status"])

    # (د) کوئری چک خالی‌بودن دقیقاً LIMIT 1 است
    def test_d_has_equipment_sql_is_limit_one(self):
        """has_equipment یک ردیف با LIMIT 1 می‌خواند — نه COUNT(*) روی
        کل جدول، نه SELECT کامل؛ روی خالی False، روی پر True."""
        self.assertFalse(store.has_equipment())
        query_log.clear()
        seed.seed_demo_data()
        query_log.clear()
        self.assertTrue(store.has_equipment())
        sqls = self._sqls()
        self.assertEqual(len(sqls), 1, f"انتظار یک کوئری بود: {sqls}")
        self.assertEqual(sqls[0], "SELECT 1 FROM equipment LIMIT 1")

    # (هـ) استارت واقعی اپ (lifespan) روی دیتابیس پر اسکن کامل نمی‌زند
    def test_e_lifespan_on_nonempty_db_does_not_full_scan(self):
        """TestClient یعنی lifespan واقعی (init_db + seed_demo_data +
        cleanup): روی دیتابیس پر، هیچ GROUP BY کامل و هیچ SELECT کامل
        تجهیز در لاگ نیست."""
        seed.seed_demo_data()
        query_log.clear()
        with TestClient(api_module.app) as client:
            r = client.get("/api/health")
            self.assertEqual(r.status_code, 200)
        sqls = self._sqls()
        self.assertFalse(any("GROUP BY plate" in s for s in sqls),
                         f"GROUP BY کامل در استارت هست: {sqls}")
        self.assertFalse(any("FROM equipment e" in s for s in sqls),
                         f"SELECT کامل تجهیز در استارت هست: {sqls}")


if __name__ == "__main__":
    unittest.main()
