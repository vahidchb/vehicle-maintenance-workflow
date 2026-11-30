"""تست‌های جستجوی دقیق پلاک — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

ایراد: جستجوی «10» همه پلاک‌های شامل «10» را برمی‌گرداند (100، 101…).
قانون جدید: اگر پرسمان دقیقاً یک پلاک باشد، فقط همان خودرو/ارزیابی/
درخواست برمی‌گردد؛ جستجوی زیررشته‌ای (نام خودرو و…) مثل قبل کار می‌کند.
ارقام فارسی/عربی هم با لاتین یکسان حساب می‌شوند.
"""
import sys
import tempfile
import unittest
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import store, tools


class ExactPlateSearchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle("10", "سمند LX", "سواری")
        store.add_vehicle("100", "پژو 206", "سواری")
        store.add_vehicle("101", "پراید", "سواری")

    def tearDown(self):
        self.tmp.cleanup()

    def test_exact_plate_returns_only_that_vehicle(self):
        """«10» فقط پلاک 10 را می‌آورد، نه 100 و 101 را."""
        result = tools.search_vehicle("10")
        self.assertIn("پلاک: 10", result)
        self.assertNotIn("پلاک: 100", result)
        self.assertNotIn("پلاک: 101", result)

    def test_persian_digits_match_latin_plate(self):
        """«۱۰» فارسی هم همان پلاک 10 را پیدا می‌کند."""
        result = tools.search_vehicle("۱۰")
        self.assertIn("پلاک: 10", result)
        self.assertNotIn("پلاک: 100", result)

    def test_name_search_still_substring(self):
        """جستجو با نام مثل قبل زیررشته‌ای است."""
        result = tools.search_vehicle("سمند")
        self.assertIn("سمند LX", result)
        self.assertNotIn("پژو 206", result)

    def test_partial_plate_still_lists_matches(self):
        """پلاک ناقص (مثلا «1» که پلاک کاملی نیست) مثل قبل لیست می‌دهد."""
        result = tools.search_vehicle("1")
        self.assertIn("پلاک: 10", result)
        self.assertIn("پلاک: 100", result)
        self.assertIn("پلاک: 101", result)

    def test_exact_plate_in_evaluation_search(self):
        """جستجوی ارزیابی با پلاک دقیق، فقط ارزیابی همان پلاک را می‌آورد."""
        store.add_evaluation("10", "موتور", "ارزیابی موتور سمند")
        store.add_evaluation("100", "موتور", "ارزیابی موتور پژو")
        result = tools.search_evaluation("10")
        self.assertIn("پلاک: 10", result)
        self.assertNotIn("پلاک: 100", result)

    def test_unknown_plate_says_not_found(self):
        """پلاک ناموجود: پیام «پیدا نشد»."""
        result = tools.search_vehicle("999")
        self.assertIn("پیدا نشد", result)


if __name__ == "__main__":
    unittest.main()
