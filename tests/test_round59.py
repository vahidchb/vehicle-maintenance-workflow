"""تست‌های راوند ۵۹ — تب «فرم‌ها»: اسم موضوع‌ها → گرید → «ثبت جدید» → فرم.

اجرا:
    python -m unittest discover -s tests -v

ثبت از راه فرم باید دقیقاً همان قدم‌های workflow را صدا بزند که چت
صدا می‌زند: همان اعتبارسنجی، همان شماره رهگیری، همان سلسله‌مراتب
(قدم نامرتب رد می‌شود و قدم بعدی گفته می‌شود). پلاک با همان تساهل
چت فهمیده می‌شود (R46: «ایران XX» = کد استان). تست‌ها از مسیر HTTP
واقعی (TestClient) می‌گذرند و دیتابیس واقعی دست نمی‌خورد.
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import store


class Round59Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def _post(self, client, path, body):
        return client.post(f"/api/forms/{path}", json=body)

    def _seed_vehicle(self, client, plate="12ب345 ایران 11"):
        res = self._post(client, "equipment", {
            "plate": plate, "name": "پژو پارس", "kind": "سواری",
            "unit": "یگان کاشان",
        })
        self.assertTrue(res.json()["ok"], res.text)
        return res.json()["tracking"]

    def _seed_evaluation(self, client, plate="12ب345 ایران 11"):
        res = self._post(client, "evaluation", {
            "plate": plate, "subsystem": "موتور", "summary": "ارزیابی موتور",
        })
        self.assertTrue(res.json()["ok"], res.text)
        return res.json()["tracking"]

    # --- تاریخ امروز شمسی ---
    def test_today_is_shamsi(self):
        with TestClient(api_module.app) as client:
            res = client.get("/api/forms/today")
            self.assertEqual(res.status_code, 200)
            self.assertRegex(res.json()["today"], r"^\d{4}/\d{2}/\d{2}$")

    # --- تجهیز: پلاک با «ایران XX»، بدون یگان رد می‌شود ---
    def test_equipment_lenient_plate_and_unit_required(self):
        with TestClient(api_module.app) as client:
            tracking = self._seed_vehicle(client)
            self.assertTrue(tracking.startswith("EQ-"))
            vehicle = store.get_vehicle("12ب345 ایران 11")
            self.assertIsNotNone(vehicle)
            self.assertEqual(vehicle["plate"], "12ب345-11")
            self.assertEqual(vehicle["unit_name"], "یگان کاشان")

            res = self._post(client, "equipment", {
                "plate": "22ج456-22", "name": "سمند", "kind": "سواری", "unit": "",
            })
            self.assertFalse(res.json()["ok"])
            self.assertIn("یگان", res.json()["message"])

    # --- ارزیابی بدون تجهیز رد می‌شود؛ با تجهیز ثبت می‌شود ---
    def test_evaluation_hierarchy(self):
        with TestClient(api_module.app) as client:
            res = self._post(client, "evaluation", {
                "plate": "12ب345-11", "summary": "ارزیابی موتور",
            })
            self.assertFalse(res.json()["ok"])
            self.assertIn("ثبت تجهیز", res.json()["message"])

            self._seed_vehicle(client)
            tracking = self._seed_evaluation(client)
            self.assertTrue(tracking.startswith("EV-"))

    # --- خرابی: روی آخرین ارزیابی، با دسته و تاثیر فرم ---
    def test_fault_on_latest_evaluation_only(self):
        with TestClient(api_module.app) as client:
            self._seed_vehicle(client)
            ev1 = self._seed_evaluation(client)
            ev2 = self._seed_evaluation(client)
            res = self._post(client, "fault", {
                "evaluation_id": ev1, "description": "صدای تق‌تق عجیب از محور عقب",
                "severity": "عملیاتی مشروط", "impact": 25,
            })
            self.assertFalse(res.json()["ok"])
            self.assertIn("قدیمی", res.json()["message"])

            res = self._post(client, "fault", {
                "evaluation_id": ev2, "description": "صدای تق‌تق عجیب از محور عقب",
                "severity": "عملیاتی مشروط", "impact": 25,
            })
            body = res.json()
            self.assertTrue(body["ok"], res.text)
            self.assertTrue(body["tracking"].startswith("FLT-"))
            self.assertIn("آمادگی فعلی ارزیابی: 75٪", body["message"])

    # --- درخواست: تاییدیه می‌سازد؛ تاییدش REQ می‌دهد ---
    def test_repair_request_confirmation_flow(self):
        with TestClient(api_module.app) as client:
            self._seed_vehicle(client)
            ev = self._seed_evaluation(client)
            self._post(client, "fault", {
                "evaluation_id": ev, "description": "صدای تق‌تق عجیب از محور عقب",
                "severity": "عملیاتی مشروط", "impact": 25,
            })
            res = self._post(client, "repair-request", {"evaluation_id": ev})
            body = res.json()
            self.assertTrue(body["ok"], res.text)
            self.assertTrue(body["needs_confirmation"])
            self.assertTrue(body["confirmation_id"])
            self.assertEqual(len(body["summary"]["faults"]), 1)
            self.assertEqual(body["summary"]["faults"][0]["description"], "صدای تق‌تق عجیب از محور عقب")

            confirm = client.post("/api/confirm-repair-request", json={
                "confirmation_id": body["confirmation_id"], "confirmed": True,
            })
            self.assertTrue(confirm.json()["ok"], confirm.text)
            self.assertTrue(confirm.json()["tracking"].startswith("REQ-"))
            return confirm.json()["tracking"]

    # --- تایید درخواست + حکم کار + تعمیرکار/قطعه/هزینه + بستن ---
    def test_work_order_full_flow(self):
        with TestClient(api_module.app) as client:
            req_id = self.test_repair_request_confirmation_flow()

            # حکم کار روی درخواستِ تاییدنشده رد می‌شود و قدم بعدی گفته می‌شود
            res = self._post(client, "work-order", {
                "request_id": req_id, "garage": "تعمیرگاه مرکزی",
            })
            self.assertFalse(res.json()["ok"])
            self.assertIn("تایید نشده است", res.json()["message"])

            res = self._post(client, "approve-request", {"request_id": req_id})
            self.assertTrue(res.json()["ok"], res.text)

            res = self._post(client, "work-order", {
                "request_id": req_id, "garage": "تعمیرگاه مرکزی",
            })
            body = res.json()
            self.assertTrue(body["ok"], res.text)
            wo_id = body["tracking"]
            self.assertTrue(wo_id.startswith("WO-"))

            # پرسنل + تعمیرکار تعمیرگاه، بعد اضافه‌کردن به حکم کار
            res = self._post(client, "personnel", {
                "first_name": "سارا", "last_name": "محمدی",
                "national_id": "0055667788", "phone": "09123456789",
                "unit": "یگان کاشان", "role": "تعمیرکار", "specialty": "موتور",
                "hourly_rate": 100000, "overtime_rate": 150000,
            })
            per_code = res.json()["tracking"]
            self.assertTrue(per_code.startswith("PER-"), res.text)
            res = self._post(client, "assign-mechanic-to-garage", {
                "garage": "تعمیرگاه مرکزی", "personnel": per_code,
            })
            self.assertTrue(res.json()["ok"], res.text)

            res = self._post(client, "work-order-mechanic", {
                "work_order_id": wo_id, "personnel": per_code,
                "hours_normal": 2, "hours_overtime": 1,
            })
            self.assertTrue(res.json()["ok"], res.text)
            res = self._post(client, "work-order-part", {
                "work_order_id": wo_id, "part_name": "لنت ترمز",
                "quantity": 1, "unit_price": 500000,
            })
            self.assertTrue(res.json()["ok"], res.text)
            res = self._post(client, "work-order-cost", {"work_order_id": wo_id})
            self.assertTrue(res.json()["ok"], res.text)
            self.assertIn("850000", res.json()["message"].replace(",", ""))

            res = self._post(client, "complete-work-order", {"work_order_id": wo_id})
            body = res.json()
            self.assertTrue(body["ok"], res.text)
            self.assertIn("بسته شد", body["message"])
            self.assertIn("ارزیابی سیستمی", body["message"])

    # --- رد درخواست ---
    def test_reject_request(self):
        with TestClient(api_module.app) as client:
            self._seed_vehicle(client)
            ev = self._seed_evaluation(client)
            self._post(client, "fault", {
                "evaluation_id": ev, "description": "صدای تق‌تق عجیب از محور عقب",
                "severity": "عملیاتی مشروط", "impact": 25,
            })
            res = self._post(client, "repair-request", {"evaluation_id": ev})
            confirm = client.post("/api/confirm-repair-request", json={
                "confirmation_id": res.json()["confirmation_id"], "confirmed": True,
            })
            req_id = confirm.json()["tracking"]
            res = self._post(client, "reject-request", {
                "request_id": req_id, "reason": "هزینه بالا",
            })
            self.assertTrue(res.json()["ok"], res.text)
            self.assertIn("رد شد", res.json()["message"])

    # --- یگان، تعمیرگاه، پرسنل ---
    def test_unit_garage_personnel(self):
        with TestClient(api_module.app) as client:
            res = self._post(client, "unit", {"name": "یگان تبریز", "code": "U-99"})
            self.assertTrue(res.json()["ok"], res.text)
            self.assertEqual(res.json()["tracking"], "U-99")

            res = self._post(client, "garage", {
                "name": "تعمیرگاه شمال", "city": "تبریز", "province": "آذربایجان شرقی",
                "unit": "یگان تبریز", "manager_name": "حسن", "manager_phone": "09111111111",
            })
            body = res.json()
            self.assertTrue(body["ok"], res.text)
            self.assertTrue(body["tracking"].startswith("GRG-"))

            res = self._post(client, "personnel", {
                "first_name": "مریم", "last_name": "کریمی",
                "national_id": "0023456789", "phone": "09222222222",
                "unit": "یگان تبریز", "role": "مدیر", "specialty": "",
                "hourly_rate": 0, "overtime_rate": 0,
            })
            body = res.json()
            self.assertTrue(body["ok"], res.text)
            self.assertTrue(body["tracking"].startswith("PER-"))


if __name__ == "__main__":
    unittest.main()
