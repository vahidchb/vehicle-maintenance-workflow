"""تست‌های خروجی PDF گزارش‌ساز (راوند ۲۱ + واترمارک خودرو راوند ۲۲).

اجرا:
    python -m unittest discover -s tests -v

تست ساخت PDF فقط وقتی اجرا می‌شود که فونت وزیرمتن در data/fonts
باشد (با `python scripts/download_fonts.py` می‌آید)؛ اگر نباشد،
skip می‌شود ولی تست «خطای فارسی فونت گمشده» همیشه اجرا می‌شود.
تست واترمارک از Pillow استفاده می‌کند (همراه reportlab می‌آید).
هیچ فراخوانی به مدل (LLM) نمی‌شود.
"""
import re
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

from maintenance import db, pdf_report, report_builder, store

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FONTS_DIR = PROJECT_ROOT / "data" / "fonts"
FONTS_PRESENT = (
    (FONTS_DIR / "Vazirmatn-Regular.ttf").is_file()
    and (FONTS_DIR / "Vazirmatn-Bold.ttf").is_file()
)
# واترمارک به یک عکس خودرو در frontend/public نیاز دارد.
PHOTO_PRESENT = any(
    (PROJECT_ROOT / p).is_file() for p in pdf_report.CAR_PHOTO_CANDIDATES)


def _seed(conn):
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-1', '123', 'سمند LX', 'سواری', '01')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-2', '789', 'پراید', 'سواری', '01')")
    conn.execute("INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
                 " VALUES ('EV-1', (SELECT tracking FROM equipment WHERE plate='123'), '1405/09/01', 80, 'عملیاتی مشروط', '')")
    conn.execute("INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
                 " VALUES ('EV-2', (SELECT tracking FROM equipment WHERE plate='789'), '1405/09/02', 29, 'غیر عملیاتی', '')")


class ReportPdfTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        with db.connect() as conn:
            _seed(conn)

    def tearDown(self):
        self.tmp.cleanup()

    def _pdf(self, spec):
        """PDF استریمینگ (مسیر تولیدی راوند ۳۲) از یک spec — total را COUNT می‌زند."""
        return pdf_report.make_pdf_streaming(
            spec, total=report_builder.count_report_rows(spec))

    def test_missing_fonts_error_is_persian_and_actionable(self):
        empty_dir = Path(self.tmp.name) / "no-fonts"
        empty_dir.mkdir()
        spec = {"entity": "equipment",
                "filters": [{"field": "readiness", "op": "lt", "value": 50}]}
        with self.assertRaises(pdf_report.FontMissingError) as ctx:
            pdf_report.make_pdf_streaming(spec, total=1, fonts_dir=empty_dir)
        self.assertIn("download_fonts.py", str(ctx.exception))

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    def test_pdf_is_valid_and_one_page(self):
        spec = {"entity": "equipment",
                "filters": [{"field": "readiness", "op": "lt", "value": 50}]}
        data = self._pdf(spec)
        self.assertTrue(data.startswith(b"%PDF-"), "بایت‌ها با %PDF شروع نمی‌شوند")
        self.assertGreater(len(data), 3000)
        pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
        self.assertEqual(pages, 1)
        # فونت وزیرمتن داخل PDF جاسازی شده
        self.assertIn(b"Vazirmatn", data)

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    def test_pdf_empty_result_still_valid(self):
        spec = {"entity": "equipment",
                "filters": [{"field": "name", "op": "eq", "value": "خودرویی که نیست"}]}
        data = self._pdf(spec)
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
            conn.execute("INSERT INTO repair_requests (tracking, evaluation_id, description, status, date)"
                         " VALUES ('REQ-1', 'EV-2', '', 'تایید شده', '1405/09/03')")
            conn.execute("INSERT INTO work_orders (tracking, request_id, shop, parts, status, garage_id, date, end_date)"
                         " VALUES ('WO-1', 'REQ-1', '', '', 'بسته شده', 'GRG-1', '1405/09/04', '1405/09/06')")
            conn.execute("INSERT INTO work_order_parts (work_order_id, part_name, quantity, unit_price)"
                         " VALUES ('WO-1', 'لاستیک بارز', 1, 1500000)")
            conn.execute("INSERT INTO work_order_mechanics (work_order_id, personnel_code, hours_normal, hours_overtime)"
                         " VALUES ('WO-1', 'PER-2', 2, 0)")
        rows = [row for chunk in report_builder.iter_report_rows(
            {"entity": "work_orders"}) for row in chunk]
        self.assertEqual(rows[0]["total_cost"], 1860000)
        data = pdf_report.make_pdf_streaming(
            {"entity": "work_orders"}, total=len(rows))
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertGreater(len(data), 3000)

    # --- واترمارک خودرو (راوند ۲۲) ---

    def test_tara_photo_is_first_candidate(self):
        """عکس پیش‌نمایش (تارا) اول است — وحید آن را از سمند خوشگل‌تر دانست."""
        self.assertTrue(
            pdf_report.CAR_PHOTO_CANDIDATES[0].endswith("tara.jpg"))

    def test_table_rows_let_watermark_through(self):
        """ردیف‌های داده پس‌زمینه مات ندارند؛ سربرگ قرمز مات می‌ماند.

        راوند ۴۲ — TableStyle پلات‌پس حذف شد؛ قانون رنگ ردیف حالا
        در pdf_report._row_fill است: ردیف‌های فرد هیچ پس‌زمینه‌ای
        ندارند، ردیف‌های زوج نیمه‌شفاف‌اند (واترمارک دیده می‌شود)،
        سربرگ قرمز مات است.
        """
        # سربرگ: قرمز مات
        self.assertEqual(pdf_report.RED, pdf_report.RED)
        self.assertEqual(pdf_report.RED.alpha, 1.0)
        # ردیف‌های فرد: بدون پس‌زمینه؛ زوج: نیمه‌شفاف
        self.assertIsNone(pdf_report._row_fill(1))
        self.assertIsNone(pdf_report._row_fill(3))
        for even in (2, 4):
            tint = pdf_report._row_fill(even)
            self.assertIsNotNone(tint)
            self.assertLess(tint.alpha, 1.0,
                            "ردیف داده باید نیمه‌شفاف باشد تا واترمارک دیده شود")
        self.assertIs(pdf_report._row_fill(2), pdf_report._ROW_TINT)

    @unittest.skipUnless(PHOTO_PRESENT,
                         "عکس خودرو در frontend/public نیست — واترمارک ساخته نمی‌شود")
    def test_watermark_is_navy_and_faint(self):
        """واترمارک سرمه‌ای و کم‌رنگ است، لبه‌هایش محو."""
        pdf_report._watermark_cache = pdf_report._CACHE_UNSET
        watermark = pdf_report._navy_watermark()
        self.assertIsNotNone(watermark, "عکسی برای واترمارک پیدا نشد")
        # راوند ۳۶: چهارمین عضو ImageReader کش‌شده است — همان شیء باید
        # برگردد تا reportlab عکس را یک بار در PDF اینترن کند، نه هر صفحه.
        data, width, height, reader = watermark
        self.assertIs(pdf_report._navy_watermark()[3], reader)
        img = Image.open(BytesIO(data)).convert("RGBA")
        self.assertEqual(img.mode, "RGBA")
        pixels = list(img.getdata())
        alphas = [p[3] for p in pixels]
        self.assertEqual(max(alphas), pdf_report._WATERMARK_ALPHA)
        # گوشه‌ها محو شده‌اند (آلفا نزدیک صفر)، وسط پر است.
        self.assertLess(img.getpixel((2, 2))[3], 10)
        self.assertEqual(img.getpixel((width // 2, height // 2))[3],
                         pdf_report._WATERMARK_ALPHA)
        # تیره‌ترین پیکسل‌ها سرمه‌ای‌اند، نه سیاه و نه رنگی دیگر.
        dark = [p for p in pixels if p[3] > 20 and sum(p[:3]) < 150]
        self.assertTrue(dark, "پیکسل تیره‌ای در واترمارک نیست")
        avg_r = sum(p[0] for p in dark) / len(dark)
        avg_g = sum(p[1] for p in dark) / len(dark)
        avg_b = sum(p[2] for p in dark) / len(dark)
        self.assertLess(avg_r, avg_b, "تیره‌ها باید به آبی (سرمه‌ای) بزنند")
        self.assertLess(avg_r, 60)
        self.assertGreater(avg_b, 60)

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    @unittest.skipUnless(PHOTO_PRESENT,
                         "عکس خودرو در frontend/public نیست — واترمارک ساخته نمی‌شود")
    def test_pdf_contains_watermark_image(self):
        data = self._pdf({"entity": "equipment"})
        self.assertIn(b"/Subtype /Image", data)

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    def test_pdf_without_photo_has_no_watermark_but_still_builds(self):
        old_candidates = pdf_report.CAR_PHOTO_CANDIDATES
        pdf_report.CAR_PHOTO_CANDIDATES = ["nope/missing.jpg"]
        pdf_report._watermark_cache = pdf_report._CACHE_UNSET
        self.addCleanup(setattr, pdf_report, "CAR_PHOTO_CANDIDATES", old_candidates)
        self.addCleanup(setattr, pdf_report, "_watermark_cache",
                        pdf_report._CACHE_UNSET)
        data = self._pdf({"entity": "equipment"})
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertNotIn(b"/Subtype /Image", data)

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    @unittest.skipUnless(PHOTO_PRESENT,
                         "عکس خودرو در frontend/public نیست — واترمارک ساخته نمی‌شود")
    def test_pdf_watermark_on_every_page(self):
        with db.connect() as conn:
            for i in range(60):
                conn.execute(
                    "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                    " VALUES (?, ?, ?, 'سواری', '01')",
                    (f"EQ-X{i}", f"9{i:03d}", f"سمند {i}"))
                conn.execute(
                    "INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
                    " VALUES (?, (SELECT tracking FROM equipment WHERE plate=?), '1405/09/09', 100, 'عملیاتی', '')",
                    (f"EV-X{i}", f"9{i:03d}"))
        spec = {"entity": "equipment"}
        self.assertGreater(report_builder.count_report_rows(spec), 60)
        data = self._pdf(spec)
        pages = len(re.findall(rb"/Type\s*/Page[^s]", data))
        self.assertGreaterEqual(pages, 2)
        self.assertIn(b"/Subtype /Image", data)


if __name__ == "__main__":
    unittest.main()
