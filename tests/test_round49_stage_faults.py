"""راوند ۴۹ — ثبت خرابی برای ارزیابی تازه رد می‌شد (تست وحید ۲۰۲۶-۱۲-۱۴).

سناریوی وحید: خودروی جدید ثبت شد، ارزیابی تازه (آمادگی ۱۰۰٪)، بعد
«گیربکس و جعبه دنده و باتری خرابه». مدل اول بانک خرابی را جستجو کرد
(کل ۴۰۴ ردیف توی چت ریخت) و بعد register_fault دو بار با پیام
«این ابزار در مرحله فعلی مجاز نیست» رد شد.

علت اصلی (بازتولیدشده): بعد از اجرای search_fault_bank، پلاک فعال از
متن نتیجه ابزار دوباره حدس زده می‌شد؛ عددهای داخل خروجی بانک خرابی
(«پژو 405»، کدهای FB-404) با پلاک یک خودروی بی‌ربط جور شدند و موضوع
بحث دزدیده شد؛ مرحله آن خودرو register_fault نداشت.

دو تله مرحله‌ای دیگر هم پیدا و رفع شد:
- با یک خرابی باز روی ارزیابی، خرابی دوم ثبت نمی‌شد (مرحله fault
  فقط register_repair_request داشت).
- ارزیابی تازه روی خودروی دارای حکم کار باز، مرحله را «حکم کار»
  نگه می‌داشت و ثبت خرابی قفل می‌شد.

و جستجوی بانک خرابی سقف گرفت (۱۰) و کوئری خالی کل بانک را
برنمی‌گرداند.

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

from maintenance import store, tool_select, tools, workflow
from maintenance.chat import _allowed_chain_steps

DUMP = ("- FB-050 | صدای گیربکس در حرکت | خودرو: پژو 405 | زیرمجموعه: گیربکس\n"
        "- FB-404 | خرابی باتری | خودرو: ون هایس | زیرمجموعه: برق")


class StageFaultFixTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        # خودروی جدید وحید + ارزیابی تازه بدون خرابی
        store.add_vehicle("45ن445-40", "سمند LX", unit="یگان تست")
        self.ev = store.add_evaluation("45ن445-40", subsystem="",
                                       summary="ارزیابی تست")

    def tearDown(self):
        self.tmp.cleanup()

    def test_search_result_does_not_hijack_active_plate(self):
        # خودرویی که پلاکش عدد داخل خروجی بانک خرابی است
        store.add_vehicle("405", "پژو 405", unit="یگان تست")
        ev2 = store.add_evaluation("405", subsystem="", summary="قدیمی")
        store.add_fault(ev2["tracking"], "خرابی قدیمی", subsystem="موتور",
                        severity="عملیاتی مشروط", impact=10)
        # وقتی پلاک فعال داریم، نتیجه جستجو موضوع را عوض نمی‌کند
        found = tool_select.plate_from_tool_call(
            "search_fault_bank", '{"query": "گیربکس"}', DUMP,
            allow_result_scan=False)
        self.assertIsNone(found)
        # بدون پلاک فعال، اسکن نتیجه هنوز کار می‌کند (جستجو با نام خودرو)
        found = tool_select.plate_from_tool_call(
            "search_fault_bank", '{"query": "گیربکس"}', DUMP,
            allow_result_scan=True)
        self.assertEqual(found, "405")
        # آرگومان صریح همیشه برنده است
        found = tool_select.plate_from_tool_call(
            "register_evaluation", '{"plate": "45ن445-40"}', "",
            allow_result_scan=False)
        self.assertEqual(found, "45ن445-40")

    def test_second_fault_on_same_evaluation_allowed(self):
        store.add_fault(self.ev["tracking"], "گیربکس خراب است",
                        subsystem="گیربکس", severity="غیر عملیاتی", impact=60)
        self.assertEqual(
            workflow.current_stage("45ن445-40")["stage_key"], "fault")
        self.assertIn("register_fault",
                      tool_select.stage_tools("45ن445-40"))
        self.assertIn("register_repair_request",
                      tool_select.stage_tools("45ن445-40"))
        steps = _allowed_chain_steps(None, "45ن445-40")
        self.assertIn("fault", steps)
        self.assertIn("repair_request", steps)
        # در یک دور هم خرابیِ دور بعد مجاز است
        self.assertIn("fault", _allowed_chain_steps("fault", "45ن445-40"))

    def test_fresh_evaluation_after_open_work_order(self):
        store.add_vehicle("12ب345-11", "پراید", unit="یگان تست")
        ev_old = store.add_evaluation("12ب345-11", subsystem="",
                                      summary="ارزیابی قدیمی")
        fault = store.add_fault(ev_old["tracking"], "خرابی باتری",
                                subsystem="برق",
                                severity="عملیاتی مشروط", impact=20)
        req = store.add_repair_request(ev_old["tracking"],
                                       fault["tracking"])
        store.approve_request(req["tracking"])
        store.add_work_order(req["tracking"], shop="تعمیرگاه تست")
        # چرخه تازه: ارزیابی جدید
        store.add_evaluation("12ب345-11", subsystem="",
                             summary="ارزیابی تازه")
        self.assertEqual(
            workflow.current_stage("12ب345-11")["stage_key"], "evaluation")
        stage = tool_select.stage_tools("12ب345-11")
        self.assertIn("register_fault", stage)
        # بستن حکم کار قبلی هم از دسترس خارج نشده
        self.assertIn("complete_work_order", stage)
        self.assertIn("work_order",
                      _allowed_chain_steps(None, "12ب345-11"))

    def test_fault_bank_search_capped_and_empty_query(self):
        for i in range(15):
            store.add_fault_bank_entry("سمند LX", "گیربکس",
                                       f"خرابی گیربکس شماره {i}")
        self.assertEqual(len(store.search_fault_bank("گیربکس")), 10)
        result = tools.search_fault_bank("", "", "")
        self.assertIn("کلمه کلیدی", result)
        self.assertNotIn("FB-", result)


if __name__ == "__main__":
    unittest.main()
