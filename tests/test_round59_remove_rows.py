"""راوند ۵۹ — حذف ردیف دستمزد/قطعه از حکم کار در چت (وحید ۲۰۲۶-۱۲-۱۴).

ردیف تکراری وحید (یک بار نرخ صفر، یک بار ۳۳٬۰۰۰) باید از چت حذف شود.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import store, workflow  # noqa: E402
from maintenance.tool_select import select_tools, tool_names  # noqa: E402


class Round59RemoveRowsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle("45ن445-42", "سمند LX", "سواری", unit="یگان کرمانشاه")
        ev = workflow.register_evaluation_step("45ن445-42")["tracking"]
        workflow.register_fault_step(ev, "گیربکس خراب است", severity="غیر عملیاتی", impact=55)
        req = store.add_repair_request(ev)
        workflow.approve_request_step(req["tracking"])
        garage = store.add_garage("شهید همت")
        self.wo = store.add_work_order(req["tracking"], garage_id=garage["tracking"])["tracking"]
        # تکراری قدیمی قبل از کد ملی اجباری: دو پرونده هم‌نام در دیتابیس
        self.new = store.add_personnel("وحید", "چهره برقی", national_id="1234567890",
                                       hourly_rate=2000, overtime_rate=3000)
        from maintenance import db
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO personnel (code, first_name, last_name)"
                " VALUES ('PER-900', 'وحید', 'چهره برقی')")
        self.old = store.get_personnel("PER-900")
        for person in (self.old, self.new):
            store.assign_mechanic_to_garage(garage["tracking"], person["code"])
            workflow.add_mechanic_to_work_order_step(self.wo, person["code"], 9, 5)

    def tearDown(self):
        self.tmp.cleanup()

    def test_duplicate_name_asks_for_code_then_code_deletes_zero_row(self):
        result = workflow.remove_mechanic_from_work_order_step(self.wo, "وحید چهره برقی")
        self.assertFalse(result["ok"])
        self.assertIn(self.old["code"], result["message"])
        result = workflow.remove_mechanic_from_work_order_step(self.wo, self.old["code"])
        self.assertTrue(result["ok"], result["message"])
        mechanics = store.list_work_order_mechanics(self.wo)
        self.assertEqual([m["personnel_code"] for m in mechanics], [self.new["code"]])
        self.assertEqual(store.work_order_cost(self.wo)["labor_total"], 33000)

    def test_remove_part_row(self):
        workflow.add_part_to_work_order_step(self.wo, "فیلتر روغن", 1, 5000)
        result = workflow.remove_part_from_work_order_step(self.wo, "فیلتر روغن")
        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(store.list_work_order_parts(self.wo), [])

    def test_delete_row_without_wo_code_brings_remove_tools(self):
        for text in ("ردیف تکراری رو حذف کن", "تمام رکورد های تعمیرکار های این حکم کار رو حذف کن"):
            names = tool_names(select_tools(
                [{"role": "user", "content": text}], active_plate=None))
            self.assertIn("remove_mechanic_from_work_order", names, text)

    def test_part_row_id_deletes_exactly_that_row(self):
        workflow.add_part_to_work_order_step(self.wo, "فیلتر روغن", 1, 5000)
        workflow.add_part_to_work_order_step(self.wo, "فیلتر روغن", 2, 6000)
        parts = store.list_work_order_parts(self.wo)
        result = workflow.remove_part_from_work_order_step(
            self.wo, f"PART-{parts[0]['id']}")
        self.assertTrue(result["ok"], result["message"])
        remaining = store.list_work_order_parts(self.wo)
        self.assertEqual([p["id"] for p in remaining], [parts[1]["id"]])
        cost_message = workflow.work_order_cost_step(self.wo)["message"]
        self.assertIn(f"[PART-{parts[1]['id']}]", cost_message)
        self.assertIn(f"[{self.new['code']}]", cost_message)

    def test_tracking_code_digits_are_not_plate_candidates(self):
        from maintenance.tool_select import _plate_candidates, detect_plate
        self.assertEqual(_plate_candidates("حکم کار WO-2083854 رو نشونم بده"), [])
        self.assertIsNone(detect_plate("حکم کار WO-2083854 رو نشونم بده"))

    def test_wo_code_brings_remove_tools(self):
        names = tool_names(select_tools(
            [{"role": "user", "content": "ردیف دستمزد را از WO-001 حذف کن"}],
            active_plate=None))
        self.assertIn("remove_mechanic_from_work_order", names)
        self.assertIn("remove_part_from_work_order", names)


if __name__ == "__main__":
    unittest.main()
