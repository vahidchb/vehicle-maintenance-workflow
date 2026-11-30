"""تست‌های یگان اجباری تجهیز (راوند ۱۷) — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

هر تست یک دیتابیس موقت تازه می‌سازد (set_db_path)، پس دیتابیس واقعی
دست نمی‌خورد و هیچ فراخوانی به مدل (LLM) نمی‌شود — همه‌چیز قطعی است.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import reports, store, tool_select, vehicle_context, workflow
from maintenance.seed import seed_demo_data
from maintenance.tools import run_tool, search_vehicle


class Round17Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    # --- ثبت تجهیز: یگان اجباری است ---
    def test_register_without_unit_fails(self):
        """ثبت خودرو بدون یگان رد می‌شود و خودرویی ساخته نمی‌شود."""
        result = workflow.register_equipment_step("123", "سمند LX")
        self.assertFalse(result["ok"])
        self.assertIn("یگان", result["message"])
        self.assertIsNone(store.get_vehicle("123"))

    def test_register_with_unit_stores_name(self):
        """ثبت با یگان: کد و نام یگان روی رکورد می‌نشیند."""
        result = workflow.register_equipment_step(
            "123", "سمند LX", "سواری", unit="یگان اصفهان")
        self.assertTrue(result["ok"])
        self.assertIn("یگان اصفهان", result["message"])
        vehicle = store.get_vehicle("123")
        self.assertEqual(vehicle["unit_name"], "یگان اصفهان")
        self.assertTrue(vehicle["unit_code"])
        self.assertEqual(len(store.list_units()), 1)

    def test_unit_not_duplicated(self):
        """دو خودرو با یک یگان: فقط یک ردیف یگان ساخته می‌شود."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        workflow.register_equipment_step("456", "پژو", unit="یگان اصفهان")
        self.assertEqual(len(store.list_units()), 1)
        self.assertEqual(store.get_vehicle("123")["unit_code"],
                         store.get_vehicle("456")["unit_code"])

    def test_reregister_existing_updates_unit(self):
        """ثبت دوباره خودروی موجود با یگان دیگر: یگان عوض می‌شود، رهگیری نه."""
        first = workflow.register_equipment_step(
            "123", "سمند LX", unit="یگان اصفهان")
        second = workflow.register_equipment_step(
            "123", "سمند LX", unit="یگان تهران")
        self.assertTrue(second["ok"])
        self.assertEqual(second["tracking"], first["tracking"])
        self.assertEqual(store.get_vehicle("123")["unit_name"], "یگان تهران")
        self.assertIn("عوض شد", second["message"])

    # --- تغییر یگان تجهیز ثبت‌شده ---
    def test_set_unit_changes_unit_tracking_unchanged(self):
        """تغییر یگان: نام نو می‌نشیند و شماره رهگیری همان قبلی می‌ماند."""
        first = workflow.register_equipment_step(
            "123", "سمند LX", unit="یگان اصفهان")
        result = workflow.set_equipment_unit_step("123", "یگان تهران")
        self.assertTrue(result["ok"])
        self.assertEqual(result["tracking"], first["tracking"])
        self.assertEqual(store.get_vehicle("123")["unit_name"], "یگان تهران")
        self.assertEqual(len(store.list_units()), 2)
        self.assertIn("یگان تهران", result["message"])

    def test_set_unit_unknown_plate_fails(self):
        """تغییر یگان پلاک ثبت‌نشده رد می‌شود."""
        result = workflow.set_equipment_unit_step("999", "یگان تهران")
        self.assertFalse(result["ok"])

    def test_set_unit_empty_fails(self):
        """تغییر یگان با یگان خالی رد می‌شود."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        result = workflow.set_equipment_unit_step("123", "")
        self.assertFalse(result["ok"])
        self.assertEqual(store.get_vehicle("123")["unit_name"], "یگان اصفهان")

    def test_set_unit_via_tool(self):
        """ابزار set_equipment_unit از run_tool صدا زده می‌شود."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        message = run_tool("set_equipment_unit", json.dumps(
            {"plate": "123", "unit": "یگان تهران"}))
        self.assertIn("یگان تهران", message)
        self.assertEqual(store.get_vehicle("123")["unit_name"], "یگان تهران")

    def test_register_equipment_tool_requires_unit(self):
        """ابزار ثبت تجهیز بدون یگان می‌پرسد، با یگان ثبت می‌کند."""
        without = run_tool("register_equipment", json.dumps(
            {"plate": "123", "name": "سمند LX"}))
        self.assertIn("یگان", without)
        self.assertIsNone(store.get_vehicle("123"))
        with_unit = run_tool("register_equipment", json.dumps(
            {"plate": "123", "name": "سمند LX", "unit": "یگان اصفهان"}))
        self.assertIn("یگان اصفهان", with_unit)
        self.assertIsNotNone(store.get_vehicle("123"))

    # --- نمایش یگان فعلی ---
    def test_search_vehicle_shows_unit(self):
        """جستجوی خودرو یگان فعلی‌اش را نشان می‌دهد."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        self.assertIn("یگان اصفهان", search_vehicle("سمند"))

    def test_search_vehicle_shows_missing_unit(self):
        """خودروی بدون یگان (دیتای قدیمی) «ثبت نشده» نشان می‌دهد."""
        store.add_vehicle("123", "سمند LX")  # مستقیم، بدون یگان
        self.assertIn("ثبت نشده", search_vehicle("سمند"))

    def test_vehicle_history_shows_unit(self):
        """گزارش سابقه خودرو یگانش را در بخش تجهیز می‌آورد."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        workflow.register_evaluation_step("123", "موتور", "ارزیابی")
        report = reports.run_report("vehicle_history", {"plate": "123"})
        self.assertTrue(report["ok"])
        details = " ".join(row["detail"] for row in report["rows"])
        self.assertIn("یگان اصفهان", details)

    def test_context_summary_shows_unit(self):
        """خلاصه کانتکس خودرو یگان فعلی‌اش را دارد."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        row = vehicle_context.refresh_vehicle_context("123")
        self.assertIn("یگان اصفهان", row["summary"])

    def test_context_summary_shows_missing_unit(self):
        """خودروی بدون یگان در خلاصه «بدون یگان» دارد."""
        store.add_vehicle("123", "سمند LX")
        row = vehicle_context.refresh_vehicle_context("123")
        self.assertIn("بدون یگان", row["summary"])

    def test_seed_vehicles_have_unit_name(self):
        """دیتای نمایشی: هر سه خودرو نام یگان را برمی‌گردانند."""
        self.assertTrue(seed_demo_data())
        for vehicle in store.list_vehicles():
            self.assertEqual(vehicle["unit_name"], "یگان اصفهان")

    # --- انتخاب ابزار ---
    def test_tool_selection_includes_set_unit_with_plate(self):
        """با پلاک در بحث، ابزار تغییر یگان فرستاده می‌شود؛ بدون پلاک نه."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        with_plate = tool_select.select_tools(
            [{"role": "user", "content": "یگان سمند 123 را عوض کن"}])
        self.assertIn("set_equipment_unit", tool_select.tool_names(with_plate))
        without_plate = tool_select.select_tools(
            [{"role": "user", "content": "سلام"}])
        self.assertNotIn("set_equipment_unit",
                         tool_select.tool_names(without_plate))


if __name__ == "__main__":
    unittest.main()
