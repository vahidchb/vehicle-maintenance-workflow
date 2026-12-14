"""تست پیجینگ سمت سرور و DTO تاریخچه پلاک (راوند ۲۴).

قبلاً گرید و گاراژ کل جدول را می‌خواندند (list_fn بدون LIMIT)؛ با
۵۰۰ هزار تجهیز، صفحه گاراژ هیچ‌وقت لود نمی‌شد. حالا فقط همین صفحه
+ تعداد کل خوانده می‌شود.

اجرا:
    python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import db, store


class RecordsPagingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        # ۲۵ تجهیز با پلاک یکتا (برای تست صفحه‌ها) + یکی با پلاک متمایز
        # برای تست جستجو با ارقام فارسی.
        with db.connect() as conn:
            for i in range(1, 26):
                conn.execute(
                    "INSERT INTO equipment (tracking, plate, name, kind)"
                    " VALUES (?, ?, ?, ?)",
                    (f"EQ-T{i:03d}", f"11ب{i:03d}-11",
                     "سمند تست" if i % 2 else "پراید تست", "سواری"))
            conn.execute(
                "INSERT INTO equipment (tracking, plate, name, kind)"
                " VALUES ('EQ-T999', '123ب456-11', 'تارا تست', 'سواری')")
            conn.commit()

    def tearDown(self):
        self.tmp.cleanup()

    def _get(self, path):
        with TestClient(api_module.app) as client:
            res = client.get(path)
        return res

    def test_01_page_one_has_ten_and_total(self):
        """صفحه ۱ تجهیزها: ۱۲ رکورد + total کل ۲۶."""
        res = self._get("/api/records/equipment?page=1")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["page"], 1)
        self.assertEqual(body["page_size"], 12)
        self.assertEqual(body["total"], 26)
        self.assertEqual(len(body["records"]), 12)
        # هر ردیف DTO کامل است: آمادگی/وضعیت + مرحله بعدی
        for rec in body["records"]:
            self.assertIn("stage_key", rec)
            self.assertIn("stage_name", rec)
            self.assertIn("readiness", rec)
            self.assertIn("status", rec)

    def test_02_pages_do_not_overlap(self):
        """صفحه ۱ و ۲ و ۳: جدا از هم‌اند و جمعشان total است."""
        p1 = self._get("/api/records/equipment?page=1").json()
        p2 = self._get("/api/records/equipment?page=2").json()
        p3 = self._get("/api/records/equipment?page=3").json()
        t1 = {r["tracking"] for r in p1["records"]}
        t2 = {r["tracking"] for r in p2["records"]}
        t3 = {r["tracking"] for r in p3["records"]}
        self.assertEqual(len(p1["records"]), 12)
        self.assertEqual(len(p2["records"]), 12)
        self.assertEqual(len(p3["records"]), 2)
        self.assertFalse(t1 & t2)
        self.assertFalse(t1 & t3)
        self.assertFalse(t2 & t3)
        self.assertEqual(len(t1 | t2 | t3), p1["total"])

    def test_03_page_size_clamped(self):
        """page_size بالای ۱۰۰ به ۱۰۰ کلَمپ می‌شود؛ ۰ به ۱؛ page صفر به ۱."""
        big = self._get("/api/records/equipment?page_size=500").json()
        self.assertEqual(big["page_size"], 100)
        self.assertEqual(len(big["records"]), 26)
        zero = self._get("/api/records/equipment?page_size=0").json()
        self.assertEqual(zero["page_size"], 1)
        self.assertEqual(len(zero["records"]), 1)
        page0 = self._get("/api/records/equipment?page=0").json()
        self.assertEqual(page0["page"], 1)

    def test_04_search_by_name_and_persian_digits(self):
        """q روی نام فیلتر می‌کند؛ ارقام فارسی در q با پلاک لاتین می‌خواند."""
        samand = self._get("/api/records/equipment?q=سمند").json()
        self.assertEqual(samand["total"], 13)
        for rec in samand["records"]:
            self.assertIn("سمند", rec["name"])
        pride = self._get("/api/records/equipment?q=پراید").json()
        self.assertEqual(pride["total"], 12)
        # پلاک «123ب456-11» با q فارسی «۱۲۳» پیدا شود
        fa_digits = self._get("/api/records/equipment?q=۱۲۳").json()
        self.assertEqual(fa_digits["total"], 1)
        self.assertEqual(fa_digits["records"][0]["plate"], "123ب456-11")
        # ٪ در q wildcard نیست — هیچ رکوردی ٪ ندارد
        wild = self._get("/api/records/equipment?q=%").json()
        self.assertEqual(wild["total"], 0)

    def test_05_other_module_paged(self):
        """ماژول‌های غیر تجهیز هم صفحه‌ای برمی‌گردند (۱۲ خرابی، صفحه ۵تایی)."""
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO evaluations (tracking, equipment_id, subsystem, summary)"
                " VALUES ('EV-T1', (SELECT tracking FROM equipment WHERE plate='11ب001-11'), 'موتور', 'تست')")
            for i in range(1, 13):
                conn.execute(
                    "INSERT INTO faults (tracking, evaluation_id, description)"
                    " VALUES (?, 'EV-T1', ?)",
                    (f"FLT-T{i:02d}", f"خرابی {i}"))
            conn.commit()
        p1 = self._get("/api/records/faults?page=1&page_size=5").json()
        p3 = self._get("/api/records/faults?page=3&page_size=5").json()
        self.assertEqual(p1["total"], 12)
        self.assertEqual(len(p1["records"]), 5)
        self.assertEqual(len(p3["records"]), 2)
        self.assertNotEqual(p1["records"][0]["tracking"],
                            p3["records"][0]["tracking"])

    def _seed_history(self):
        """برای پلاک A یک چرخه کامل (ارزیابی+خرابی+درخواست+حکم کار) و
        برای پلاک B فقط یک ارزیابی — برای تست history."""
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO evaluations (tracking, equipment_id, subsystem, summary, readiness, status)"
                " VALUES ('EV-A1', (SELECT tracking FROM equipment WHERE plate='11ب001-11'), 'موتور', 'اول', 80, 'عملیاتی مشروط')")
            conn.execute(
                "INSERT INTO evaluations (tracking, equipment_id, subsystem, summary, readiness, status)"
                " VALUES ('EV-A2', (SELECT tracking FROM equipment WHERE plate='11ب001-11'), 'موتور', 'دوم', 55, 'عملیاتی مشروط')")
            conn.execute(
                "INSERT INTO faults (tracking, evaluation_id, description)"
                " VALUES ('FLT-A1', 'EV-A2', 'خرابی موتور')")
            conn.execute(
                "INSERT INTO repair_requests (tracking, evaluation_id, description, status)"
                " VALUES ('REQ-A1', 'EV-A2', 'تعمیر موتور', 'تایید شده')")
            conn.execute(
                "INSERT INTO work_orders (tracking, request_id, shop, parts, status)"
                " VALUES ('WO-A1', 'REQ-A1', 'تعمیرگاه تست', '[]', 'باز')")
            conn.execute(
                "INSERT INTO evaluations (tracking, equipment_id, subsystem, summary)"
                " VALUES ('EV-B1', (SELECT tracking FROM equipment WHERE plate='11ب002-11'), 'چرخ', 'فقط ارزیابی')")
            conn.commit()

    def test_06_history_only_that_plate(self):
        """history فقط ردیف‌های همان پلاک را می‌دهد + تجهیز و مرحله."""
        self._seed_history()
        res = self._get("/api/vehicles/11ب001-11/history")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["vehicle"]["plate"], "11ب001-11")
        self.assertEqual(len(body["evaluations"]), 2)
        self.assertEqual(len(body["faults"]), 1)
        self.assertEqual(len(body["requests"]), 1)
        self.assertEqual(len(body["work_orders"]), 1)
        for key in ("evaluations", "faults", "requests", "work_orders"):
            for row in body[key]:
                self.assertEqual(row["plate"], "11ب001-11")
        # درخواست تاییدشده + حکم کار باز → مرحله «ثبت حکم کار»
        self.assertEqual(body["vehicle"]["stage_key"], "work_order")
        # پلاک B فقط ارزیابی دارد → مرحله «ثبت ارزیابی»
        res_b = self._get("/api/vehicles/11ب002-11/history")
        self.assertEqual(res_b.json()["vehicle"]["stage_key"], "evaluation")

    def test_07_history_unknown_plate_404(self):
        """پلاک ناشناس در history، ۴۰۴ بدهد."""
        res = self._get("/api/vehicles/99ب999-99/history")
        self.assertEqual(res.status_code, 404)

    def test_08_get_vehicle_readiness_from_latest_only(self):
        """get_vehicle آمادگی را فقط از آخرین ارزیابی همان پلاک بخواند
        (قبلاً کل جدول ۶ میلیون ارزیابی را می‌خواند)."""
        self._seed_history()
        vehicle = store.get_vehicle("11ب001-11")
        self.assertIsNotNone(vehicle)
        self.assertEqual(vehicle["readiness"], 55)
        self.assertEqual(vehicle["status"], "عملیاتی مشروط")
        # خودروی بدون ارزیابی: آمادگی None
        plain = store.get_vehicle("11ب003-11")
        self.assertIsNone(plain["readiness"])
        self.assertIsNone(plain["status"])

    def test_09_vehicle_without_evaluation_stage(self):
        """تجهیز بدون ارزیابی، مرحله‌اش «ثبت ارزیابی» است."""
        res = self._get("/api/records/equipment?q=123ب456-11").json()
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["records"][0]["stage_key"], "evaluation")
        self.assertEqual(res["records"][0]["stage_name"], "ثبت ارزیابی")

    def test_10_open_counts_on_equipment_page(self):
        """صفحه تجهیز: open_requests/open_work_orders فقط موارد باز را بشمارند.

        «باز» برای درخواست یعنی «در انتظار تایید» (تایید شده و رد شده
        باز نیستند) و برای حکم کار یعنی «باز» (بسته شده و لغو شده باز
        نیستند). تجهیز بدون مورد باز صفر می‌گیرد.
        """
        self._seed_history()
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO repair_requests (tracking, evaluation_id, description, status)"
                " VALUES ('REQ-A2', 'EV-A2', 'در انتظار تایید', 'در انتظار تایید')")
            conn.execute(
                "INSERT INTO repair_requests (tracking, evaluation_id, description, status)"
                " VALUES ('REQ-A3', 'EV-A2', 'رد شده', 'رد شده')")
            conn.execute(
                "INSERT INTO work_orders (tracking, request_id, shop, parts, status)"
                " VALUES ('WO-A2', 'REQ-A1', 'تعمیرگاه تست', '[]', 'بسته شده')")
            conn.execute(
                "INSERT INTO work_orders (tracking, request_id, shop, parts, status)"
                " VALUES ('WO-A3', 'REQ-A1', 'تعمیرگاه تست', '[]', 'لغو شده')")
            conn.commit()
        body = self._get("/api/records/equipment?page=1").json()
        by_plate = {r["plate"]: r for r in body["records"]}
        # هر ردیف صفحه هر دو فیلد را دارد (عدد صحیح)
        for rec in body["records"]:
            self.assertIsInstance(rec["open_requests"], int)
            self.assertIsInstance(rec["open_work_orders"], int)
        # پلاک A: فقط یک درخواست در انتظار تایید + یک حکم باز
        # (REQ-A1 تاییدشده و REQ-A3 ردشده باز نیستند؛ WO-A2 بسته و
        # WO-A3 لغوشده باز نیستند)
        self.assertEqual(by_plate["11ب001-11"]["open_requests"], 1)
        self.assertEqual(by_plate["11ب001-11"]["open_work_orders"], 1)
        # پلاک B: هیچ مورد بازی ندارد → صفر
        self.assertEqual(by_plate["11ب002-11"]["open_requests"], 0)
        self.assertEqual(by_plate["11ب002-11"]["open_work_orders"], 0)

    def test_11_record_detail_by_tracking(self):
        """جزئیات یک رکورد با شناسه‌اش — همان شکل رکورد لیست، بدون خواندن کل جدول."""
        self._seed_history()
        res = self._get("/api/records/evaluations/EV-A2")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["module"], "evaluations")
        self.assertEqual(body["record"]["tracking"], "EV-A2")
        self.assertEqual(body["record"]["summary"], "دوم")
        # تجهیز: همان DTO لیست — نام یگان + آمادگی/وضعیت آخرین ارزیابی
        res = self._get("/api/records/equipment/EQ-T001")
        self.assertEqual(res.status_code, 200)
        rec = res.json()["record"]
        self.assertEqual(rec["plate"], "11ب001-11")
        self.assertIn("unit_name", rec)
        self.assertEqual(rec["readiness"], 55)
        self.assertEqual(rec["status"], "عملیاتی مشروط")

    def test_12_record_detail_all_modules_and_404(self):
        """جزئیات برای هر ماژول + ۴۰۴ برای شناسه ناشناس و ماژول ناشناس."""
        self._seed_history()
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO fault_bank (tracking, vehicle_name, subsystem, title)"
                " VALUES ('FB-A1', 'سمند', 'موتور', 'خرابی تست')")
            conn.execute(
                "INSERT INTO garages (tracking, name, city)"
                " VALUES ('GRG-A1', 'تعمیرگاه تست', 'تهران')")
            conn.commit()
        for path, key in (
                ("/api/records/faults/FLT-A1", "FLT-A1"),
                ("/api/records/requests/REQ-A1", "REQ-A1"),
                ("/api/records/work_orders/WO-A1", "WO-A1"),
                ("/api/records/fault_bank/FB-A1", "FB-A1"),
                ("/api/records/garages/GRG-A1", "GRG-A1")):
            res = self._get(path)
            self.assertEqual(res.status_code, 200, path)
            self.assertEqual(res.json()["record"]["tracking"], key, path)
        # یگان با کد ۰۱ (از setUp نیست — مستقیم درج می‌شود) و پرسنل با کد
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO units (code, name) VALUES ('99', 'یگان تست')")
            conn.execute(
                "INSERT INTO personnel (code, national_id, first_name, last_name)"
                " VALUES ('PER-A1', '0012345678', 'علی', 'رضایی')")
            conn.commit()
        res = self._get("/api/records/units/99")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["record"]["code"], "99")
        res = self._get("/api/records/personnel/PER-A1")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["record"]["code"], "PER-A1")
        # شناسه ناشناس → ۴۰۴؛ حروف کوچک هم می‌خورد (مثل قبل)
        self.assertEqual(self._get("/api/records/evaluations/EV-X").status_code, 404)
        self.assertEqual(self._get("/api/records/nope/EV-A1").status_code, 404)
        res = self._get("/api/records/evaluations/ev-a2")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["record"]["tracking"], "EV-A2")
