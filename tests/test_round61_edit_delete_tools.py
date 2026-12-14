"""راوند ۶۱ — حذف و ویرایش کنار هر ابزار ثبت در چت (وحید ۲۰۲۶-۱۲-۱۴).

قانون وحید: «به تمام ابزارهای ثبت، تول حذف و ویرایش هم اضافه کن».
حذف همان قانون فرم‌هاست (deletion.py راوند ۵۷: فقط رکورد بی‌اتصال،
وصل یعنی لیست اتصال‌ها و دلیل) و ویرایش فقط فیلد داده‌شده را با
همان اعتبارسنجی ثبت عوض می‌کند. انتخاب ابزار هم باید حذف/ویرایش را
واقعاً به مدل برساند — ریشه سه گیرکردن همان روز همین بود.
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

from maintenance import store, workflow  # noqa: E402
from maintenance.tool_select import select_tools, tool_names  # noqa: E402
from maintenance.tools import run_tool  # noqa: E402

PLATE = "12ب345-11"


def call(tool_name, **args):
    """ابزار را از همان مسیر مدل (run_tool + JSON) صدا بزن."""
    return run_tool(tool_name, json.dumps(args, ensure_ascii=False))


def names_for(text, messages=None):
    return tool_names(select_tools(
        messages or [{"role": "user", "content": text}], active_plate=None))


class Round61EditDeleteToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def _chain(self):
        """زنجیره کامل: تجهیز ← ارزیابی ← خرابی ← درخواست ← حکم کار."""
        workflow.register_equipment_step(PLATE, "سمند LX", "سواری",
                                         unit="یگان تست")
        equipment_id = store.get_vehicle(PLATE)["tracking"]
        ev = workflow.register_evaluation_step(PLATE)["tracking"]
        fault = workflow.register_fault_step(
            ev, "گیربکس خراب است", severity="غیر عملیاتی", impact=50)
        pending = workflow.register_repair_request_step(
            ev, fault_ids=[fault["tracking"]])
        req = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)["tracking"]
        grouped = workflow.create_grouped_work_orders_step(
            req, [{"fault_ids": [fault["tracking"]], "shop": "تعمیرگاه مرکزی"}])
        return equipment_id, ev, fault["tracking"], req, grouped["trackings"][0]

    # --- حذف از چت: وصل یعنی لیست اتصال و دلیل، بی‌اتصال یعنی حذف ---
    def test_delete_connected_blocked_with_blockers(self):
        equipment_id, ev, fault_id, req, wo = self._chain()
        message = call("delete_equipment", equipment_id=equipment_id)
        self.assertIn("قابل حذف نیست", message)
        self.assertIn("تجهیز ← ارزیابی‌ها", message)
        self.assertIn(ev, message)
        self.assertIn("دلیل:", message)
        self.assertIsNotNone(store.get_vehicle(PLATE))

        message = call("delete_fault", fault_id=fault_id)
        self.assertIn("قابل حذف نیست", message)
        self.assertIn(req, message)
        self.assertIsNotNone(store.get_fault(fault_id))

        message = call("delete_work_order", work_order_id=wo)
        self.assertIn("قابل حذف نیست", message)
        self.assertIn(fault_id, message)

    def test_delete_unconnected_succeeds(self):
        # تجهیز بدون ارزیابی، پرسنل تنها، یگان تنها، ردیف بانک تنها
        workflow.register_equipment_step("45ن445-42", "پراید", "سواری",
                                         unit="یگان تنها")
        equipment_id = store.get_vehicle("45ن445-42")["tracking"]
        # کانتکس چت اتصال است؛ تجهیز تازه کانتکس ندارد ولی یگانش وصل است
        message = call("delete_equipment", equipment_id=equipment_id)
        self.assertIn("حذف شد", message)
        self.assertIsNone(store.get_vehicle("45ن445-42"))

        person = store.add_personnel("محسن", "نقلی", national_id="1234567890")
        self.assertIn("حذف شد", call("delete_personnel",
                                     personnel_code=person["code"]))
        self.assertIsNone(store.get_personnel(person["code"]))

        unit = store.get_unit_by_name("یگان تنها")
        self.assertIn("حذف شد", call("delete_unit", unit_code=unit["code"]))
        self.assertIsNone(store.get_unit(unit["code"]))

        entry, _ = store.add_fault_bank_entry("سمند", "موتور", "نشتی روغن")
        self.assertIn("حذف شد", call("delete_fault_bank_row",
                                     fault_bank_id=entry["tracking"]))
        self.assertIsNone(store.get_fault_bank_entry(entry["tracking"]))

        garage = store.add_garage("تعمیرگاه تنها")
        self.assertIn("حذف شد", call("delete_garage",
                                     garage_id=garage["tracking"]))
        self.assertIsNone(store.get_garage(garage["tracking"]))

    def test_delete_not_found(self):
        self.assertIn("پیدا نشد", call("delete_evaluation",
                                       evaluation_id="EV-999999"))

    # --- ویرایش هر موجودیت ---
    def test_edit_equipment_and_plate_validation(self):
        equipment_id, *_ = self._chain()
        message = call("edit_equipment", equipment_id=equipment_id,
                       name="سمند سورن", kind="سواری")
        self.assertIn("ویرایش شد", message)
        self.assertEqual(store.get_vehicle(PLATE)["name"], "سمند سورن")
        # پلاک بدفرم رد می‌شود و بقیه فیلدها هم دست نمی‌خورند
        message = call("edit_equipment", equipment_id=equipment_id,
                       name="نباید ثبت شود", plate="123")
        self.assertIn("قالب رسمی", message)
        self.assertEqual(store.get_vehicle(PLATE)["name"], "سمند سورن")
        # پلاک رسمی تازه
        message = call("edit_equipment", equipment_id=equipment_id,
                       plate="45ن445-42")
        self.assertIn("45ن445-42", message)
        self.assertIsNotNone(store.get_vehicle("45ن445-42"))

    def test_edit_evaluation(self):
        _, ev, *_ = self._chain()
        message = call("edit_evaluation", evaluation_id=ev,
                       summary="ارزیابی دوره‌ای", date="1405/9/9")
        self.assertIn("ویرایش شد", message)
        record = store.get_evaluation(ev)
        self.assertEqual(record["summary"], "ارزیابی دوره‌ای")
        self.assertEqual(record["date"], "1405/09/09")
        self.assertIn("معتبر نیست", call("edit_evaluation",
                                         evaluation_id=ev, date="1405/13/40"))

    def test_edit_fault_recomputes_readiness(self):
        _, ev, fault_id, *_ = self._chain()
        self.assertEqual(store.get_evaluation(ev)["readiness"], 29)
        message = call("edit_fault", fault_id=fault_id,
                       severity="عملیاتی", impact=10)
        self.assertIn("ویرایش شد", message)
        self.assertIn("90٪", message)
        record = store.get_evaluation(ev)
        self.assertEqual(record["readiness"], 90)
        self.assertEqual(record["status"], "عملیاتی")
        self.assertIn("بین ۰ تا ۱۰۰", call("edit_fault", fault_id=fault_id,
                                            impact=150))
        self.assertIn("دسته خرابی باید", call("edit_fault", fault_id=fault_id,
                                              severity="خیلی بد"))

    def test_edit_request_and_work_order(self):
        _, _, _, req, wo = self._chain()
        message = call("edit_repair_request", request_id=req,
                       description="شرح تازه", date="1405/09/10")
        self.assertIn("ویرایش شد", message)
        record = store.get_request(req)
        self.assertEqual(record["description"], "شرح تازه")
        self.assertEqual(record["date"], "1405/09/10")

        garage = store.add_garage("شهید همت", city="تهران")
        message = call("edit_work_order", work_order_id=wo,
                       garage=garage["tracking"], date="1405/09/11")
        self.assertIn("ویرایش شد", message)
        record = store.get_work_order(wo)
        self.assertEqual(record["garage_id"], garage["tracking"])
        self.assertEqual(record["shop"], "شهید همت")
        self.assertEqual(record["date"], "1405/09/11")

    def test_edit_garage_personnel_unit(self):
        garage = store.add_garage("تعمیرگاه مرکزی")
        message = call("edit_garage", garage_id=garage["tracking"],
                       city="کرمانشاه", manager_name="آقای مدیر")
        self.assertIn("ویرایش شد", message)
        self.assertEqual(store.get_garage(garage["tracking"])["city"],
                         "کرمانشاه")
        other = store.add_garage("تعمیرگاه دوم")
        self.assertIn("تعمیرگاه دیگری", call(
            "edit_garage", garage_id=other["tracking"], name="تعمیرگاه مرکزی"))

        person = store.add_personnel("وحید", "چهره برقی",
                                     national_id="1234567890",
                                     hourly_rate=2000)
        message = call("edit_personnel", personnel_code=person["code"],
                       hourly_rate=0, specialty="برق", active=False)
        self.assertIn("ویرایش شد", message)
        record = store.get_personnel(person["code"])
        self.assertEqual(record["hourly_rate"], 0)  # صفر صریح یعنی صفر
        self.assertEqual(record["specialty"], "برق")
        self.assertEqual(record["active"], 0)
        self.assertIn("۱۰ رقم", call("edit_personnel",
                                     personnel_code=person["code"],
                                     national_id="123"))
        rival = store.add_personnel("محسن", "نقلی", national_id="0987654321")
        self.assertIn("مال پرسنل دیگری", call(
            "edit_personnel", personnel_code=rival["code"],
            national_id="1234567890"))

        unit = store.get_or_create_unit("یگان تست")
        workflow.register_equipment_step(PLATE, "سمند", "سواری",
                                         unit="یگان تست")
        message = call("edit_unit", unit_code=unit["code"],
                       name="یگان تازه", code="U-777")
        self.assertIn("ویرایش شد", message)
        self.assertEqual(store.get_unit("U-777")["name"], "یگان تازه")
        # ارجاع تجهیز همراهش آمده، اتصال قطع نشده
        self.assertEqual(store.get_vehicle(PLATE)["unit_code"], "U-777")
        rival_unit = store.get_or_create_unit("یگان رقیب")
        self.assertIn("مال یگان دیگری", call(
            "edit_unit", unit_code="U-777", code=rival_unit["code"]))

    # --- انتخاب ابزار: حذف/ویرایش واقعاً به مدل می‌رسد ---
    def test_selection_by_tracking_code(self):
        cases = {
            "EQ-001 را حذف کن": ("delete_equipment", "edit_equipment"),
            "EV-001 را ویرایش کن": ("delete_evaluation", "edit_evaluation"),
            "FLT-001": ("delete_fault", "edit_fault"),
            "REQ-001 را اصلاح کن": ("delete_repair_request",
                                    "edit_repair_request"),
            "WO-001": ("delete_work_order", "edit_work_order"),
            "GRG-001 را پاک کن": ("delete_garage", "edit_garage"),
            "PER-001 را تغییر بده": ("delete_personnel", "edit_personnel"),
            "U-001 را ویرایش کن": ("delete_unit", "edit_unit"),
        }
        for text, expected in cases.items():
            names = names_for(text)
            for tool in expected:
                self.assertIn(tool, names, text)
        self.assertIn("delete_fault_bank_row", names_for("FB-001 را حذف کن"))

    def test_selection_by_verb_and_entity_word(self):
        self.assertIn("delete_equipment", names_for("این تجهیز را حذف کن"))
        self.assertNotIn("edit_equipment", names_for("این تجهیز را حذف کن"))
        self.assertIn("edit_garage", names_for("نام تعمیرگاه را ویرایش کن"))
        self.assertIn("delete_personnel", names_for("این پرسنل را پاک کن"))
        self.assertIn("edit_unit", names_for("اسم یگان را عوض کن"))
        # بانک خرابی ابزار خرابی را نمی‌آورد
        names = names_for("ردیف بانک خرابی را حذف کن")
        self.assertIn("delete_fault_bank_row", names)
        self.assertNotIn("delete_fault", names)
        # سلام هیچ ابزار حذف/ویرایشی ندارد (توکن)
        names = names_for("سلام")
        self.assertFalse([n for n in names
                          if n.startswith(("delete_", "edit_"))])

    def test_selection_delete_it_after_list(self):
        names = names_for("حذفش کن", messages=[
            {"role": "assistant", "content": "- EQ-001 | سمند LX"},
            {"role": "user", "content": "حذفش کن"},
        ])
        self.assertIn("delete_equipment", names)


if __name__ == "__main__":
    unittest.main()
