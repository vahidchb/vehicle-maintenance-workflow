"""پلاک با «ایران XX» — عدد بعد از «ایران» کد استان است (راوند ۴۶).

مثال واقعی وحید (۲۰۲۶-۱۲-۰۵): «پژو پارس شماره پلاک 11ب123 - ایران 15
و یگان کاشان» را ربات رد کرد («قالب رسمی نیست... به‌صورت XXبYYY-ZZ
بگویید») چون هیچ‌جای کد «ایران» را نمی‌فهمید. قانون او: «ایران 11
زدم یعنی کد استان پلاک 11 عه» — دیگر به قالب گیر نده، بزن بره جلو.

- `normalize_plate`: «ایران» را جدا می‌کند و دو رقم بعدش کد استان‌اند.
- `_plate_candidates`: شکل «ایران» را از دل پیام درمی‌آورد.
- ثبت تجهیز: add_vehicle از قبل نرمال می‌کند، پس با فرم «ایران»
  هم به شکل کانونی «11ب123-15» ذخیره می‌شود.
- پلاک بدون کد استان («11ب123» تنها) خارج از اسکوپ است — کد را
  نمی‌شود حدس زد؛ همان‌طور دست‌نخورده می‌ماند و مثل قبل از کاربر
  پرسیده می‌شود.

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

from maintenance import store, tool_select, workflow
from maintenance.chat import SYSTEM_PROMPT
from maintenance.plates import normalize_plate
from maintenance.tools import _exact_plate_candidates


class IranPlateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_normalize_iran_form(self):
        """همه فرم‌های «ایران» → کانونی؛ خط‌تیره و بی‌خط مثل قبل."""
        self.assertEqual(normalize_plate("11ب123 - ایران 15"), "11ب123-15")
        self.assertEqual(normalize_plate("11ب123 ایران 15"), "11ب123-15")
        self.assertEqual(normalize_plate("۱۱ب۱۲۳ ایران ۱۵"), "11ب123-15")
        self.assertEqual(normalize_plate("11ب123ایران15"), "11ب123-15")
        self.assertEqual(normalize_plate("11 ب 123 ایران 15"), "11ب123-15")
        self.assertEqual(normalize_plate("11ب123 ایران 11"), "11ب123-11")
        self.assertEqual(normalize_plate("12ب345 ایران 67"), "12ب345-67")
        self.assertEqual(normalize_plate("33الف189 ایران 85"), "33الف189-85")
        self.assertEqual(normalize_plate("123ب456 ایران 11"), "123ب456-11")
        self.assertEqual(normalize_plate("11ب123-ایران15"), "11ب123-15")
        self.assertEqual(normalize_plate("11ب123 ايران 15"), "11ب123-15")
        # فرم‌های قبلی دست‌نخورده‌اند:
        self.assertEqual(normalize_plate("11ب123-15"), "11ب123-15")
        self.assertEqual(normalize_plate("11ب12315"), "11ب123-15")
        self.assertEqual(normalize_plate("۱۲ب۳۴۵-۱۱"), "12ب345-11")
        # پلاک بدون کد استان را نمی‌شود حدس زد — دست‌نخورده می‌ماند:
        self.assertEqual(normalize_plate("11ب123"), "11ب123")

    def test_02_detect_plate_iran_form(self):
        """پیام دقیق وحید، پلاک ثبت‌شده را با فرم «ایران» پیدا کند."""
        store.add_vehicle("11ب123-15", "پژو پارس", "سواری")
        message = "پژو پارس شماره پلاک 11ب123 - ایران 15 و یگان کاشان"
        self.assertEqual(tool_select.detect_plate(message), "11ب123-15")
        # ارقام فارسی و بدون فاصله هم:
        self.assertEqual(
            tool_select.detect_plate("پلاک ۱۱ب۱۲۳ ایران ۱۵"), "11ب123-15")
        self.assertEqual(
            tool_select.detect_plate("پلاک 11ب123ایران15"), "11ب123-15")
        candidates = tool_select._plate_candidates(message)
        self.assertIn("11ب123 - ایران 15", candidates)

    def test_03_register_equipment_iran_form_stores_canonical(self):
        """ثبت تجهیز با فرم «ایران» → ذخیره کانونی + پیدا شدن با هر فرم."""
        result = workflow.register_equipment_step(
            "11ب123 - ایران 15", "پژو پارس", unit="یگان کاشان")
        self.assertTrue(result["ok"], result)
        stored = store.get_vehicle("11ب123-15")
        self.assertIsNotNone(stored)
        self.assertEqual(stored["plate"], "11ب123-15")
        self.assertEqual(stored["name"], "پژو پارس")
        self.assertEqual(stored["unit_name"], "یگان کاشان")
        # بعداً با هر فرم ورودی پیدایش کند:
        for query in ("11ب123 ایران 15", "۱۱ب۱۲۳ ایران ۱۵",
                      "11ب123-15", "11ب12315"):
            found = store.get_vehicle(query)
            self.assertIsNotNone(found, query)
            self.assertEqual(found["plate"], "11ب123-15", query)
        # جستجوی دقیق هم فرم «ایران» را به کانونی می‌برد:
        self.assertIn("11ب123-15",
                      _exact_plate_candidates("11ب123 ایران 15"))

    def test_04_prompt_mentions_iran_form(self):
        """پرامپت: عدد بعد از «ایران» کد استان است؛ دوباره‌خواستن ممنوع."""
        self.assertIn("ایران", SYSTEM_PROMPT)
        self.assertIn("عدد بعد از «ایران» کد استان است", SYSTEM_PROMPT)
        self.assertIn("شکل «XXبYYY-ZZ» را دوباره نخواه", SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
