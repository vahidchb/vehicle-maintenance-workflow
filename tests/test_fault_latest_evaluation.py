"""تست‌های نگهبان «خرابی فقط روی آخرین ارزیابی» — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

باگ برف‌پاک‌کن (۲۰۲۶-۱۱-۳۰): خرابی روی ارزیابی قدیمی ثبت شد؛ پیام چت
«آمادگی ۹۵٪» می‌گفت ولی کارت/گزارش که آمادگی «آخرین» ارزیابی را نشان
می‌دهند روی ۱۰۰٪ ماندند — خرابی حتی ۱٪ هم کم نکرد.
قانون جدید: register_fault_step ارزیابی قدیمی را رد می‌کند و شماره
آخرین ارزیابی را می‌گوید تا مدل همان را بگیرد.
"""
import sys
import tempfile
import unittest
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import store, workflow


class FaultLatestEvaluationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle("10", "سمند LX", "سواری", unit="یگان اصفهان")
        self.ev_old = store.add_evaluation("10", "موتور", "ارزیابی اول")["tracking"]
        self.ev_new = store.add_evaluation("10", "موتور", "ارزیابی دوم")["tracking"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_fault_on_old_evaluation_is_refused(self):
        """خرابی روی ارزیابی قدیمی رد می‌شود و شماره آخرین ارزیابی را می‌گوید."""
        result = workflow.register_fault_step(
            self.ev_old, "برف‌پاک‌کن", severity="عملیاتی", impact=5)
        self.assertFalse(result["ok"])
        self.assertIn(self.ev_new, result["message"])
        self.assertIn("قدیمی", result["message"])
        # هیچ خرابی‌ای ساخته نشد و آمادگی تکان نخورد
        self.assertEqual(store.list_faults(), [])
        self.assertEqual(store.get_evaluation(self.ev_old)["readiness"], 100)
        self.assertEqual(store.get_evaluation(self.ev_new)["readiness"], 100)

    def test_fault_on_latest_evaluation_moves_vehicle_readiness(self):
        """خرابی روی آخرین ارزیابی: پیام ۹۵٪ و کارت هم ۹۵٪ (سناریوی برف‌پاک‌کن)."""
        result = workflow.register_fault_step(
            self.ev_new, "برف‌پاک‌کن", severity="عملیاتی", impact=5)
        self.assertTrue(result["ok"])
        # پیام، عدد را لاتین می‌نویسد: «آمادگی فعلی ارزیابی: 95٪»
        self.assertIn("95٪", result["message"])
        # آمادگی خودرو (کارت/گزارش) هم کم شد، نه فقط پیام
        self.assertEqual(store.latest_readiness_by_plate()["10"]["readiness"], 95)
        self.assertEqual(store.get_vehicle("10")["readiness"], 95)

    def test_retry_on_latest_after_refusal(self):
        """بعد از رد، ثبت روی آخرین ارزیابی درست انجام می‌شود."""
        refused = workflow.register_fault_step(
            self.ev_old, "برف‌پاک‌کن", severity="عملیاتی", impact=5)
        self.assertFalse(refused["ok"])
        done = workflow.register_fault_step(
            self.ev_new, "برف‌پاک‌کن", severity="عملیاتی", impact=5)
        self.assertTrue(done["ok"])
        self.assertEqual(len(store.list_faults()), 1)
        self.assertEqual(store.latest_readiness_by_plate()["10"]["readiness"], 95)

    def test_single_evaluation_is_the_latest(self):
        """با یک ارزیابی، همان ارزیابی آخرین است و خرابی قبول می‌شود."""
        store.add_vehicle("20", "پراید", "سواری", unit="یگان اصفهان")
        ev = store.add_evaluation("20", "موتور", "ارزیابی")["tracking"]
        result = workflow.register_fault_step(
            ev, "خرابی سیلندر", severity="عملیاتی مشروط", impact=20)
        self.assertTrue(result["ok"])
        self.assertEqual(store.latest_readiness_by_plate()["20"]["readiness"], 80)


if __name__ == "__main__":
    unittest.main()
