"""راوند ۵۵ — کد ملی اجباری + آپسرت پرسنل (وحید ۲۰۲۶-۱۲-۱۴).

لاگ وحید: «هزینه نرخ ساعت کاری وحید چهره برقی عادی 2 هزار و اضافه
3 هزار» → بات «پرسنل ثبت شد PER-025» گفت ولی هزینه دستمزد حکم کار
صفر ماند؛ چون بدون کد ملی هر بار کد پرسنلی تازه ساخته می‌شد و حکم
کار به کدهای قبلی با نرخ صفر وصل بود.

قانون تازه وحید: «موقع ثبت پرسنل از هرجا باید کد ملی اجباری باشد و
کاربر باید اطلاعات کارت ملی و اسم و اسم خانوادگی رو کامل بدهد تا از
دیتای تکراری جلوگیری شود». همان کد ملی دوباره یعنی پرونده قبلی
به‌روز می‌شود (نرخ‌ها و بقیه فیلدهای داده‌شده)، نه پرسنل تازه؛ پس
تعمیرکار حکم کارهای قبلی (همان کد) نرخ تازه را در هزینه می‌بیند.
اجبار در لایه ورود است (ابزار چت، فرم API، فرم فرانت‌اند) تا seed
و تست‌های داخلی که مستقیم store.add_personnel صدا می‌زنند نشکنند.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import store, tools, workflow  # noqa: E402

NATIONAL = "0012345678"


class Round55PersonnelUpsertTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_tool_without_national_id_asks_and_registers_nothing(self):
        message = tools.register_personnel(
            "وحید", "چهره برقی", hourly_rate=2000, overtime_rate=3000)
        self.assertIn("کد ملی", message)
        self.assertEqual(store.list_personnel(), [])

    def test_tool_invalid_national_id_rejected(self):
        for bad in ("123", "00123456789", "abcdefghij", ""):
            message = tools.register_personnel(
                "وحید", "چهره برقی", national_id=bad)
            self.assertIn("کد ملی", message)
        self.assertEqual(store.list_personnel(), [])

    def test_tool_persian_digits_national_id_normalized(self):
        message = tools.register_personnel(
            "وحید", "چهره برقی", national_id="۰۰۱۲۳۴۵۶۷۸",
            hourly_rate=2000, overtime_rate=3000)
        self.assertIn("پرسنل ثبت شد", message)
        self.assertIn("نرخ عادی: 2,000", message)
        self.assertIn("نرخ اضافه‌کاری: 3,000", message)
        person = store.list_personnel()[0]
        self.assertEqual(person["national_id"], NATIONAL)

    def test_same_national_id_updates_rates_and_wo_cost(self):
        # پرونده اول بدون نرخ، تعمیرکار حکم کار می‌شود
        first = tools.register_personnel("وحید", "چهره برقی",
                                         national_id=NATIONAL)
        self.assertIn("پرسنل ثبت شد", first)
        code = store.list_personnel()[0]["code"]
        garage = store.add_garage("تعمیرگاه مرکزی")
        store.assign_mechanic_to_garage(garage["tracking"], code)
        workflow.register_equipment_step("12ب345-11", "سمند", "سواری",
                                         unit="یگان تست")
        ev = workflow.register_evaluation_step("12ب345-11")["tracking"]
        fault = workflow.register_fault_step(
            ev, "گیربکس خراب است", severity="غیر عملیاتی", impact=50)
        pending = workflow.register_repair_request_step(
            ev, fault_ids=[fault["tracking"]])
        req = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)["tracking"]
        wo = workflow.register_work_order_step(
            req, "تعمیرگاه مرکزی")["tracking"]
        added = workflow.add_mechanic_to_work_order_step(wo, code, 2, 1)
        self.assertTrue(added["ok"], added["message"])
        self.assertEqual(store.work_order_cost(wo)["labor_total"], 0)
        # ثبت دوباره با همان کد ملی و نرخ‌ها: همان کد، به‌روز، بدون تکراری
        second = tools.register_personnel(
            "وحید", "چهره برقی", national_id=NATIONAL,
            hourly_rate=2000, overtime_rate=3000)
        self.assertIn("پرسنل به‌روز شد", second)
        self.assertIn(code, second)
        self.assertIn("نرخ عادی: 2,000", second)
        self.assertIn("نرخ اضافه‌کاری: 3,000", second)
        self.assertEqual(len(store.list_personnel()), 1)
        # هزینه دستمزد حکم کار قبلی نرخ تازه را می‌بیند: ۲×۲۰۰۰ + ۱×۳۰۰۰
        self.assertEqual(store.work_order_cost(wo)["labor_total"], 7000)

    def test_api_form_without_national_id_rejected(self):
        from fastapi.testclient import TestClient
        import api as api_module
        with TestClient(api_module.app) as client:
            res = client.post("/api/forms/personnel", json={
                "first_name": "وحید", "last_name": "چهره برقی",
                "hourly_rate": 2000, "overtime_rate": 3000})
            self.assertEqual(res.status_code, 400, res.text)
            self.assertIn("کد ملی", res.json()["detail"])
            res = client.post("/api/forms/personnel", json={
                "first_name": "وحید", "last_name": "چهره برقی",
                "national_id": "123"})
            self.assertEqual(res.status_code, 400, res.text)
            res = client.post("/api/forms/personnel", json={
                "first_name": "وحید", "last_name": "چهره برقی",
                "national_id": NATIONAL,
                "hourly_rate": 2000, "overtime_rate": 3000})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertIn("پرسنل ثبت شد", res.json()["message"])
            res = client.post("/api/forms/personnel", json={
                "first_name": "وحید", "last_name": "چهره برقی",
                "national_id": NATIONAL,
                "hourly_rate": 2500, "overtime_rate": 3500})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertIn("پرسنل به‌روز شد", res.json()["message"])
        people = [p for p in store.list_personnel()
                  if p.get("national_id") == NATIONAL]
        self.assertEqual(len(people), 1)
        self.assertEqual(people[0]["hourly_rate"], 2500)
        self.assertEqual(people[0]["overtime_rate"], 3500)


if __name__ == "__main__":
    unittest.main()
