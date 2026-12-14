"""راوند ۶۴ — ویرایش ردیف دستمزد/قطعه حکم کار در چت (وحید ۲۰۲۶-۱۲-۱۴).

«ردیف محسن نقلی رو ساعت اضافه کار تو حکم کار رو بزن 3 و ساعت عادی رو
بزن 5» — مدل گفت ابزار ویرایش ساعت ردیف در دسترسش نیست. حذف ردیف
(راوند ۵۹/۶۰) و ویرایش رکوردها (راوند ۶۱) بود، ویرایش ردیف نبود.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import db, store, tools, workflow  # noqa: E402
from maintenance.tool_select import select_tools, tool_names  # noqa: E402


class Round64EditRowsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle("45ن445-42", "سمند LX", "سواری", unit="یگان کرمانشاه")
        ev = workflow.register_evaluation_step("45ن445-42")["tracking"]
        workflow.register_fault_step(ev, "گیربکس خراب است",
                                     severity="غیر عملیاتی", impact=55)
        req = store.add_repair_request(ev)
        workflow.approve_request_step(req["tracking"])
        garage = store.add_garage("شهید همت")
        self.wo = store.add_work_order(
            req["tracking"], garage_id=garage["tracking"])["tracking"]
        self.mohsen = store.add_personnel(
            "محسن", "نقلی", national_id="1234567891",
            hourly_rate=3000, overtime_rate=4000)
        # تکراری قدیمی هم‌نام، مثل ردیف‌های واقعی وحید
        self.new = store.add_personnel(
            "وحید", "چهره برقی", national_id="1234567890",
            hourly_rate=2000, overtime_rate=3000)
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO personnel (code, first_name, last_name)"
                " VALUES ('PER-900', 'وحید', 'چهره برقی')")
        self.old = store.get_personnel("PER-900")
        for person, normal, overtime in ((self.mohsen, 6, 2),
                                         (self.old, 9, 5),
                                         (self.new, 9, 5)):
            store.assign_mechanic_to_garage(garage["tracking"], person["code"])
            workflow.add_mechanic_to_work_order_step(
                self.wo, person["code"], normal, overtime)

    def tearDown(self):
        self.tmp.cleanup()

    def _mechanic(self, code):
        return next(m for m in store.list_work_order_mechanics(self.wo)
                    if m["personnel_code"] == code)

    def test_edit_hours_by_name_old_to_new_and_total(self):
        result = workflow.edit_mechanic_hours_step(
            self.wo, "محسن نقلی", normal_hours=5, overtime_hours=3)
        self.assertTrue(result["ok"], result["message"])
        row = self._mechanic(self.mohsen["code"])
        self.assertEqual((row["hours_normal"], row["hours_overtime"]), (5, 3))
        # هزینه ردیف: ۵×۳۰۰۰ + ۳×۴۰۰۰ = ۲۷٬۰۰۰؛ جمع حکم با ردیف وحید
        # جدید (۳۳٬۰۰۰) و ردیف صفر قدیمی = ۶۰٬۰۰۰
        self.assertIn("عادی 6 ← 5", result["message"])
        self.assertIn("اضافه‌کاری 2 ← 3", result["message"])
        self.assertIn("27,000", result["message"])
        self.assertEqual(store.work_order_cost(self.wo)["total"], 60000)

    def test_partial_edit_by_per_code_only_overtime(self):
        result = workflow.edit_mechanic_hours_step(
            self.wo, self.mohsen["code"], overtime_hours=3)
        self.assertTrue(result["ok"], result["message"])
        row = self._mechanic(self.mohsen["code"])
        self.assertEqual((row["hours_normal"], row["hours_overtime"]), (6, 3))
        # صفر صریح یعنی صفر شود، نه «دست نخورد»
        result = workflow.edit_mechanic_hours_step(
            self.wo, self.mohsen["code"], normal_hours=0)
        self.assertTrue(result["ok"], result["message"])
        row = self._mechanic(self.mohsen["code"])
        self.assertEqual((row["hours_normal"], row["hours_overtime"]), (0, 3))

    def test_duplicate_name_asks_for_code_with_rates(self):
        result = workflow.edit_mechanic_hours_step(
            self.wo, "وحید چهره برقی", normal_hours=5)
        self.assertFalse(result["ok"])
        self.assertIn(self.old["code"], result["message"])
        self.assertIn(self.new["code"], result["message"])
        self.assertIn("2,000", result["message"])  # نرخ ردیف جدید
        # هیچ ردیفی عوض نشده
        self.assertEqual(self._mechanic(self.new["code"])["hours_normal"], 9)
        result = workflow.edit_mechanic_hours_step(
            self.wo, self.new["code"], normal_hours=5)
        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(self._mechanic(self.new["code"])["hours_normal"], 5)
        self.assertEqual(self._mechanic(self.old["code"])["hours_normal"], 9)

    def test_closed_and_cancelled_work_order_rows_not_editable(self):
        workflow.add_part_to_work_order_step(self.wo, "فیلتر روغن", 1, 5000)
        part = store.list_work_order_parts(self.wo)[0]
        for status in ("بسته شده", "لغو شده"):
            with db.connect() as conn:
                conn.execute("UPDATE work_orders SET status = ?"
                             " WHERE tracking = ?", (status, self.wo))
            result = workflow.edit_mechanic_hours_step(
                self.wo, self.mohsen["code"], normal_hours=5)
            self.assertFalse(result["ok"], status)
            result = workflow.edit_part_in_work_order_step(
                self.wo, f"PART-{part['id']}", quantity=2)
            self.assertFalse(result["ok"], status)
        self.assertEqual(self._mechanic(self.mohsen["code"])["hours_normal"], 6)
        self.assertEqual(store.list_work_order_parts(self.wo)[0]["quantity"], 1)

    def test_validation(self):
        for kwargs in ({"normal_hours": -1}, {"overtime_hours": "abc"}, {}):
            result = workflow.edit_mechanic_hours_step(
                self.wo, self.mohsen["code"], **kwargs)
            self.assertFalse(result["ok"], kwargs)
        workflow.add_part_to_work_order_step(self.wo, "فیلتر روغن", 1, 5000)
        part = store.list_work_order_parts(self.wo)[0]
        for kwargs in ({"quantity": 0}, {"unit_price": -5}, {"name": " "}, {}):
            result = workflow.edit_part_in_work_order_step(
                self.wo, f"PART-{part['id']}", **kwargs)
            self.assertFalse(result["ok"], kwargs)

    def test_edit_part_by_part_id_partial_and_rename(self):
        workflow.add_part_to_work_order_step(self.wo, "فیلتر روغن", 1, 5000)
        workflow.add_part_to_work_order_step(self.wo, "فیلتر روغن", 2, 6000)
        parts = store.list_work_order_parts(self.wo)
        # نام تکراری: شناسه‌ها با تعداد/قیمت لیست می‌شوند
        result = workflow.edit_part_in_work_order_step(
            self.wo, "فیلتر روغن", quantity=3)
        self.assertFalse(result["ok"])
        self.assertIn(f"PART-{parts[0]['id']}", result["message"])
        self.assertIn(f"PART-{parts[1]['id']}", result["message"])
        # شناسه دقیقاً همان ردیف؛ فقط قیمت عوض می‌شود
        result = workflow.edit_part_in_work_order_step(
            self.wo, f"PART-{parts[1]['id']}", unit_price=7500)
        self.assertTrue(result["ok"], result["message"])
        remaining = store.list_work_order_parts(self.wo)
        self.assertEqual(remaining[0]["unit_price"], 5000)
        self.assertEqual((remaining[1]["quantity"],
                          remaining[1]["unit_price"]), (2, 7500))
        self.assertIn("6,000 ← 7,500", result["message"])
        # تغییر نام با نام یکتا
        result = workflow.edit_part_in_work_order_step(
            self.wo, f"PART-{parts[0]['id']}", name="فیلتر هوا")
        self.assertTrue(result["ok"], result["message"])
        result = workflow.edit_part_in_work_order_step(
            self.wo, "فیلتر هوا", quantity=4)
        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(store.list_work_order_parts(self.wo)[0]["quantity"], 4)

    def test_dispatch_with_persian_digit_string(self):
        message = tools.run_tool("edit_mechanic_hours", json.dumps({
            "work_order_id": self.wo, "personnel": "محسن نقلی",
            "normal_hours": "۵", "overtime_hours": "۳"}))
        self.assertIn("ویرایش شد", message)
        row = self._mechanic(self.mohsen["code"])
        self.assertEqual((row["hours_normal"], row["hours_overtime"]), (5, 3))

    def test_routing_his_exact_message_without_wo_code(self):
        text = ("ردیف محسن نقلی رو ساعت اضافه کار تو حکم کار رو بزن 3 "
                "و ساعت عادی رو بزن 5")
        names = tool_names(select_tools(
            [{"role": "user", "content": text}], active_plate=None))
        self.assertIn("edit_mechanic_hours", names)
        self.assertIn("edit_part_in_work_order", names)

    def test_routing_wo_code_and_part_price_and_greeting(self):
        names = tool_names(select_tools(
            [{"role": "user", "content": f"حکم کار {self.wo} رو نشونم بده"}],
            active_plate=None))
        self.assertIn("edit_mechanic_hours", names)
        self.assertIn("edit_part_in_work_order", names)
        names = tool_names(select_tools(
            [{"role": "user", "content": "قیمت قطعه رو بزن ۵۰۰۰"}],
            active_plate=None))
        self.assertIn("edit_part_in_work_order", names)
        names = tool_names(select_tools(
            [{"role": "user", "content": "سلام"}],
            active_plate=None))
        self.assertNotIn("edit_mechanic_hours", names)
        self.assertNotIn("edit_part_in_work_order", names)


if __name__ == "__main__":
    unittest.main()
