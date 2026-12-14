"""ثبت خرابی بدون زیرمجموعه اجباری (راوند ۴۷).

درخواست وحید (۲۰۲۶-۱۲-۰۵): «برای ثبت خرابی زیر مجموعه رو اجباری
نکن و بشه همینجوری هر تکستی رو به عنوان خرابی ثبت کنن.»

بررسی (بررسی قبل از ساخت): خودِ خرابی از قبل زیرمجموعه نمی‌خواست
(`register_fault` آن را required ندارد، پرامپت هم می‌گوید
«وگرنه خالی بگذار»، دیتابیس `''` قبول می‌کند). گلوگاه **ارزیابی**
بود — خرابی بدون ارزیابی نمی‌شود و `register_evaluation` زیرمجموعه
را required داشت (قدم ۲ پرامپت هم می‌گفت «زیرمجموعه را بگیر»)، پس
عملاً کاربر مجبور بود زیرمجموعه بدهد.

- `register_evaluation` (اسکیما + تابع): زیرمجموعه از required
  برداشته شد؛ تابع پیش‌فرض `""` گرفت.
- `register_evaluation_step`: پیش‌فرض `subsystem=""`؛ خلاصه هنوز
  لازم است (بدون آن خطای تمیز می‌دهد، نه TypeError)؛ پیام موفقیت
  وقتی زیرمجموعه خالی است «—» نشان می‌دهد.
- پرامپت قدم ۲ فقط بازنویسی شد («زیرمجموعه اختیاری است») — بدون
  اضافه‌شدن توکن خالص (۴٬۹۶۵ ← ۴٬۹۶۰).

اجرا:
    python -m unittest discover -s tests -v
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

from maintenance import store, tools, workflow
from maintenance.chat import SYSTEM_PROMPT
from maintenance.memory import count_messages_tokens


class OptionalSubsystemTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        result = workflow.register_equipment_step(
            "12ب345-67", "پژو پارس", unit="یگان کاشان")
        self.assertTrue(result["ok"], result)

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_evaluation_without_subsystem_registers_ok(self):
        """ارزیابی بدون زیرمجموعه ثبت می‌شود (خلاصه هنوز لازم است)."""
        result = workflow.register_evaluation_step(
            "12ب345-67", summary="بازدید دوره‌ای — بدون خرابی مشخص")
        self.assertTrue(result["ok"], result)
        ev = store.get_evaluation(result["tracking"])
        self.assertEqual(ev["subsystem"], "")
        self.assertEqual(ev["readiness"], 100)
        self.assertEqual(ev["status"], "عملیاتی")
        self.assertIn("زیرمجموعه: —", result["message"])

    def test_02_evaluation_without_summary_still_rejected(self):
        """خلاصه خالی هم ثبت می‌شود (قانون راوند ۵۳ وحید).

        قبلاً خلاصه اجباری بود؛ از راوند ۵۳ «ارزیابی ثبت کن» کافی
        است و خلاصه خالی «ارزیابی» می‌شود.
        """
        result = workflow.register_evaluation_step("12ب345-67", summary="   ")
        self.assertTrue(result["ok"], result)
        ev = store.get_evaluation(result["tracking"])
        self.assertEqual(ev["summary"], "ارزیابی")

    def test_03_tool_call_without_subsystem(self):
        """مسیر ابزار مدل (run_tool) بدون subsystem هم ارزیابی می‌سازد."""
        text = tools.run_tool("register_evaluation", json.dumps({
            "plate": "12ب345-67", "summary": "بازدید از راه چت"}))
        self.assertIn("ارزیابی ثبت شد", text)
        self.assertIn("زیرمجموعه: —", text)

    def test_04_fault_free_text_without_subsystem(self):
        """خرابی با متن آزاد و بدون زیرمجموعه روی ارزیابی بی‌زیرمجموعه."""
        ev = workflow.register_evaluation_step(
            "12ب345-67", summary="بازدید دوره‌ای")["tracking"]
        result = workflow.register_fault_step(
            ev, "صدای تق‌تق عجیب از زیر ماشین می‌آید",
            severity="عملیاتی مشروط", impact=20)
        self.assertTrue(result["ok"], result)
        fault = store.get_fault(result["tracking"])
        self.assertEqual(fault["subsystem"], "")
        self.assertEqual(fault["description"],
                         "صدای تق‌تق عجیب از زیر ماشین می‌آید")
        # آمادگی دوباره حساب شد: ۱۰۰ − ۲۰ = ۸۰
        self.assertEqual(store.get_evaluation(ev)["readiness"], 80)

    def test_05_bank_entry_without_subsystem_and_search(self):
        """ردیف بانک با زیرمجموعه خالی ساخته می‌شود و با عنوان پیدا می‌شود."""
        ev = workflow.register_evaluation_step(
            "12ب345-67", summary="بازدید دوره‌ای")["tracking"]
        workflow.register_fault_step(
            ev, "بوی سوختگی از موتور", severity="عملیاتی مشروط", impact=30)
        entries = store.search_fault_bank("بوی سوختگی", "پژو پارس", "")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["subsystem"], "")
        # مسیر ابزار جستجو هم با زیرمجموعه خالی عنوان را می‌یابد:
        self.assertIn("بوی سوختگی",
                      tools.search_fault_bank("بوی سوختگی", "پژو پارس", ""))

    def test_06_evaluation_with_subsystem_still_works(self):
        """رگرسیون: ارزیابی با زیرمجموعه مثل قبل کار می‌کند."""
        result = workflow.register_evaluation_step(
            "12ب345-67", "موتور", "بازدید موتور")
        self.assertTrue(result["ok"], result)
        self.assertEqual(store.get_evaluation(
            result["tracking"])["subsystem"], "موتور")
        self.assertIn("زیرمجموعه: موتور", result["message"])

    def test_07_prompt_still_under_5000_tokens(self):
        """پرامپت بعد از بازنویسی قدم ۲ هنوز زیر سقف ۵٬۰۰۰ است."""
        tokens = count_messages_tokens(
            [{"role": "system", "content": SYSTEM_PROMPT}])
        self.assertLess(tokens, 5000)


if __name__ == "__main__":
    unittest.main()
