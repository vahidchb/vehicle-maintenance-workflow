"""تست‌های خروجی PDF گزارش‌ساز (راوند ۲۱) — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

تست ساخت PDF فقط وقتی اجرا می‌شود که فونت وزیرمتن در data/fonts
باشد (با `python scripts/download_fonts.py` می‌آید)؛ اگر نباشد،
skip می‌شود ولی تست «خطای فارسی فونت گمشده» همیشه اجرا می‌شود.
هیچ فراخوانی به مدل (LLM) نمی‌شود.
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import db, pdf_report, report_builder, store

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FONTS_DIR = PROJECT_ROOT / "data" / "fonts"
FONTS_PRESENT = (
    (FONTS_DIR / "Vazirmatn-Regular.ttf").is_file()
    and (FONTS_DIR / "Vazirmatn-Bold.ttf").is_file()
)


def _seed(conn):
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-1', '123', 'سمند LX', 'سواری', '01')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-2', '789', 'پراید', 'سواری', '01')")
    conn.execute("INSERT INTO evaluations (tracking, plate, date, readiness, status, summary)"
                 " VALUES ('EV-1', '123', '1405/09/01', 80, 'عملیاتی مشروط', '')")
    conn.execute("INSERT INTO evaluations (tracking, plate, date, readiness, status, summary)"
                 " VALUES ('EV-2', '789', '1405/09/02', 29, 'غیر عملیاتی', '')")


class ReportPdfTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        with db.connect() as conn:
            _seed(conn)

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_fonts_error_is_persian_and_actionable(self):
        empty_dir = Path(self.tmp.name) / "no-fonts"
        empty_dir.mkdir()
        result = report_builder.build_report({
            "entity": "equipment",
            "filters": [{"field": "readiness", "op": "lt", "value": 50}]})
        with self.assertRaises(pdf_report.FontMissingError) as ctx:
            pdf_report.make_pdf(result, fonts_dir=empty_dir)
        self.assertIn("download_fonts.py", str(ctx.exception))

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    def test_pdf_is_valid_and_one_page(self):
        result = report_builder.build_report({
            "entity": "equipment",
            "filters": [{"field": "readiness", "op": "lt", "value": 50}]})
        data = pdf_report.make_pdf(result)
        self.assertTrue(data.startswith(b"%PDF-"), "بایت‌ها با %PDF شروع نمی‌شوند")
        self.assertGreater(len(data), 3000)
        pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
        self.assertEqual(pages, 1)
        # فونت وزیرمتن داخل PDF جاسازی شده
        self.assertIn(b"Vazirmatn", data)

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    def test_pdf_empty_result_still_valid(self):
        result = report_builder.build_report({
            "entity": "equipment",
            "filters": [{"field": "name", "op": "eq", "value": "خودرویی که نیست"}]})
        data = pdf_report.make_pdf(result)
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertGreater(len(data), 1000)

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    def test_pdf_work_orders_with_money(self):
        with db.connect() as conn:
            conn.execute("INSERT INTO garages (tracking, name, city, province, unit_code)"
                         " VALUES ('GRG-1', 'شهید همت', 'مشهد', 'خراسان رضوی', '01')")
            conn.execute("INSERT INTO personnel (code, first_name, last_name, hourly_rate, overtime_rate, active)"
                         " VALUES ('PER-2', 'حسن', 'محمدی', 180000, 270000, 1)")
            conn.execute("INSERT INTO repair_requests (tracking, evaluation_id, plate, description, status, date)"
                         " VALUES ('REQ-1', 'EV-2', '789', '', 'تایید شده', '1405/09/03')")
            conn.execute("INSERT INTO work_orders (tracking, request_id, plate, shop, parts, status, garage_id, date, end_date)"
                         " VALUES ('WO-1', 'REQ-1', '789', '', '', 'بسته شده', 'GRG-1', '1405/09/04', '1405/09/06')")
            conn.execute("INSERT INTO work_order_parts (work_order_id, part_name, quantity, unit_price)"
                         " VALUES ('WO-1', 'لاستیک بارز', 1, 1500000)")
            conn.execute("INSERT INTO work_order_mechanics (work_order_id, personnel_code, hours_normal, hours_overtime)"
                         " VALUES ('WO-1', 'PER-2', 2, 0)")
        result = report_builder.build_report({"entity": "work_orders"})
        self.assertEqual(result["rows"][0]["total_cost"], 1860000)
        data = pdf_report.make_pdf(result)
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertGreater(len(data), 3000)


if __name__ == "__main__":
    unittest.main()
