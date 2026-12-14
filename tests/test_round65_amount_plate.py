"""راوند ۶۵ — مبلغ قطعه پلاک نمی‌شود (وحید ۲۰۲۶-۱۲-۱۴).

پیام «قطعات ثبت کن: فیلتر روغن 1 عدد به مبلغ 250 هزار تومن + روغن
گیر بکس 4 لیتری 1 عدد به مبلغ 3 میلیون تومان» موضوع را به سمند
پلاک ۵۰ برد: زیررشته‌های «250» کاندیدای «50» می‌ساختند و پلاک ۵۰
در دیتابیس هست. حالا عدد فقط توکن کامل است، عدد کنار واحد
مبلغ/تعداد کاندیدا نیست و پلاک عددی ضعیف موضوع فعال را نمی‌دزدد.
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import store, tool_select, workflow

PLATE = "12ن321-91"
PARTS_MSG = ("قطعات ثبت کن: فیلتر روغن 1 عدد به مبلغ 250 هزار تومن + "
             "روغن گیر بکس 4 لیتری 1 عدد به مبلغ 3 میلیون تومان")


class Round65Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle(PLATE, "سمند LX", "سواری", unit="یگان کرمانشاه")
        store.add_vehicle("50", "سمند", "سواری")
        store.add_vehicle("123", "پراید", "سواری")
        ev = workflow.register_evaluation_step(PLATE)["tracking"]
        workflow.register_fault_step(
            ev, "گیربکس خراب است", severity="غیر عملیاتی", impact=55)
        req = store.add_repair_request(ev)
        workflow.approve_request_step(req["tracking"])
        garage = store.add_garage("شهید همت")
        self.wo = store.add_work_order(
            req["tracking"], garage_id=garage["tracking"])["tracking"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_amount_digits_make_no_plate_candidate(self):
        """«250» زیررشته «50»/«25» نمی‌سازد؛ پیام قطعات صفر کاندیدا."""
        self.assertEqual(tool_select._plate_candidates(PARTS_MSG), [])
        self.assertNotIn("50", tool_select._plate_candidates("مبلغ 250 هزار"))
        self.assertIsNone(tool_select.detect_plate(PARTS_MSG))

    def test_parts_message_keeps_active_plate_and_part_tool(self):
        """پیام دقیق وحید: موضوع همان پلاک فعال می‌ماند، ثبت قطعه هست."""
        messages = [{"role": "user", "content": PARTS_MSG}]
        plate = tool_select.resolve_plate(messages, PLATE)
        self.assertEqual(plate, PLATE)
        names = tool_select.tool_names(tool_select.select_tools(
            messages, PLATE, resolved_plate=plate))
        self.assertIn("add_part_to_work_order", names)

    def test_explicit_numeric_plate_still_switches(self):
        """«پلاک 50» صریح موضوع را عوض می‌کند؛ پیام فقط‌عدد هم."""
        self.assertEqual(tool_select.resolve_plate(
            [{"role": "user", "content": "پلاک 50 رو نشون بده"}], PLATE), "50")
        self.assertEqual(tool_select.resolve_plate(
            [{"role": "user", "content": "50"}], PLATE), "50")

    def test_numeric_plate_search_still_works(self):
        """جستجوی پلاک فقط‌عددی مثل قبل: «سوابق پلاک 123»."""
        self.assertEqual(
            tool_select.detect_plate("سوابق پلاک 123"), "123")
        self.assertEqual(tool_select.resolve_plate(
            [{"role": "user", "content": "سوابق پلاک 123"}], None), "123")

    def test_amount_only_message_no_switch(self):
        """عدد مبلغ/تعداد وسط جمله موضوع فعال را عوض نمی‌کند."""
        for text in ("هزینه اش 50 هزار تومن شد",
                     "50 عدد پیچ خریدم",
                     "ساعت کارکرد 50 ساعت بود"):
            self.assertEqual(tool_select.resolve_plate(
                [{"role": "user", "content": text}], PLATE), PLATE, text)

    def test_weak_numeric_without_active_plate_resolves(self):
        """بدون پلاک فعال، عدد مستقل هنوز پلاکش را پیدا می‌کند."""
        self.assertEqual(tool_select.resolve_plate(
            [{"role": "user", "content": "خودروی 50 وضعیتش چیه؟"}], None),
            "50")

    def test_official_plate_still_switches(self):
        """پلاک رسمی در پیام، حتی با پلاک فعال دیگر، موضوع را عوض می‌کند."""
        store.add_vehicle("33الف189-85", "پژو 206", "سواری")
        self.assertEqual(tool_select.resolve_plate(
            [{"role": "user", "content": "وضعیت 33الف189-85 چیه؟"}], PLATE),
            "33الف189-85")


if __name__ == "__main__":
    unittest.main()
