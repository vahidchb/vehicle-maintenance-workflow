"""تست‌های راوند ۴۲ — گزارش زیر ۳۰ ثانیه: SQL قطعی + رندر Canvas + Excel.

اجرا:
    python -m unittest discover -s tests -v

سه بخش:
(الف) SQL دست‌نویس (جایگزین بازبینی مدل راند ۳۴): برای هر ۵ نما،
    همان ردیف‌ها + همان ترتیب + همان COUNT مثل SQL اصلی — روی چند
    ترکیب فیلتر، از جمله spec مشروط+۷۰ که روی PC وحید ۰ ردیف داده
    بود (SQL اصلی روی دیتابیس ۲۰ هزارتایی ۲٬۵۵۵ ردیف می‌دهد — تبرئه شد).
(ب) رندر Canvas در pdf_report: PDF معتبر، سربرگ در هر صفحه، محتوا
    حاضر است، و روی دیتابیس ۲۰ هزارتایی رندر زیر ۱۰ ثانیه است
    (قبلا با پلات‌پس ۲۰٫۴۰ ثانیه بود).
(ج) Excel در excel_report: فایل .xlsx معتبر با سرستون فارسی و عددها
    به‌صورت عدد، مسیر فوری + جاب پس‌زمینه، اسم فایل درست.
(د) پین: مسیر گزارش هیچ‌وقت مدل را صدا نمی‌زند (optimize اگر صدا
    زده شود، AssertionError می‌دهد).

تست زمان‌بندی (ب) فقط وقتی اجرا می‌شود که /tmp/demo-20k.db باشد
(مثل تست‌های perf راند ۲۹ که وقتی /tmp/demo-med.db نیست skip
می‌شوند) — با `python scripts/seed_big_demo.py --db /tmp/demo-20k.db
--equipment 20000 --clean` ساخته می‌شود.
"""
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook

from maintenance import (db, excel_report, pdf_report, query_optimizer,
                         report_builder, report_jobs, store)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FONTS_DIR = PROJECT_ROOT / "data" / "fonts"
FONTS_PRESENT = (
    (FONTS_DIR / "Vazirmatn-Regular.ttf").is_file()
    and (FONTS_DIR / "Vazirmatn-Bold.ttf").is_file()
)
PHOTO_PRESENT = any(
    (PROJECT_ROOT / p).is_file() for p in pdf_report.CAR_PHOTO_CANDIDATES)
DEMO_20K_DB = Path("/tmp/demo-20k.db")

# spec مورد ۰ ردیف روی PC وحید (۲۰۲۶-۱۲-۰۳): همان فیلترها، روی
# دیتابیس تست باید بیش از صفر ردیف بدهد (روی ۲۰ هزارتایی: ۲٬۵۵۵).
ZERO_ROW_SPEC = {
    "entity": "equipment",
    "filters": [
        {"field": "status", "op": "eq", "value": "عملیاتی مشروط"},
        {"field": "readiness", "op": "gt", "value": 70},
    ],
}

# چند ترکیب فیلتر/مرتب‌سازی برای هر نما — ماتریس ردیف‌به‌ردیف.
SPECS = {
    "equipment": [
        {"entity": "equipment", "filters": [],
         "sort_by": "plate", "sort_dir": "asc"},
        ZERO_ROW_SPEC,
        {"entity": "equipment",
         "filters": [{"field": "readiness", "op": "le", "value": 50}],
         "sort_by": "readiness", "sort_dir": "desc"},
        {"entity": "equipment",
         "filters": [{"field": "plate", "op": "eq", "value": "P-02"}],
         "sort_by": "plate", "sort_dir": "asc"},
    ],
    "evaluations": [
        {"entity": "evaluations", "filters": [],
         "sort_by": "date", "sort_dir": "desc"},
        {"entity": "evaluations",
         "filters": [{"field": "status", "op": "eq",
                      "value": "غیر عملیاتی"}],
         "sort_by": "tracking", "sort_dir": "asc"},
        {"entity": "evaluations",
         "filters": [{"field": "readiness", "op": "ge", "value": 80}],
         "sort_by": "readiness", "sort_dir": "desc"},
    ],
    "faults": [
        {"entity": "faults", "filters": [],
         "sort_by": "impact", "sort_dir": "desc"},
        {"entity": "faults",
         "filters": [{"field": "severity", "op": "eq",
                      "value": "غیر عملیاتی"}],
         "sort_by": "tracking", "sort_dir": "asc"},
        {"entity": "faults",
         "filters": [{"field": "status", "op": "eq", "value": "باز"}],
         "sort_by": "plate", "sort_dir": "asc"},
    ],
    "requests": [
        {"entity": "requests", "filters": [],
         "sort_by": "date", "sort_dir": "desc"},
        {"entity": "requests",
         "filters": [{"field": "status", "op": "eq",
                      "value": "تایید شده"}],
         "sort_by": "tracking", "sort_dir": "asc"},
    ],
    "work_orders": [
        {"entity": "work_orders", "filters": [],
         "sort_by": "total_cost", "sort_dir": "desc"},
        {"entity": "work_orders",
         "filters": [{"field": "status", "op": "eq",
                      "value": "بسته شده"}],
         "sort_by": "tracking", "sort_dir": "asc"},
    ],
}


def _seed_rich(conn):
    """داده غنی برای هر ۵ نما: چند ارزیابی برای هر پلاک (آخری ملاک)،
    خرابی باز/رفع‌شده، درخواست چندخرابی و بدون خرابی، حکم کار با
    قطعه + مکانیک، و یک تجهیز بدون ارزیابی (ستون‌های NULL)."""
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    conn.execute("INSERT INTO units (code, name) VALUES ('02', 'یگان قم')")
    vehicles = [
        ("EQ-001", "P-01", "سمند LX", "سواری", "01"),
        ("EQ-002", "P-02", "پراید", "سواری", "01"),
        ("EQ-003", "P-03", "تارا", "سواری", "02"),
        ("EQ-004", "P-04", "وانت نیسان", "باری", "02"),
        ("EQ-005", "P-05", "پژو ۲۰۷", "سواری", "01"),
        ("EQ-006", "P-06", "دنا پلاس", "سواری", "02"),  # بدون ارزیابی
    ]
    for tracking, plate, name, kind, unit in vehicles:
        conn.execute(
            "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
            " VALUES (?, ?, ?, ?, ?)",
            (tracking, plate, name, kind, unit))
    # ارزیابی‌ها: هر پلاک دو تا (قدیمی + آخری)؛ P-05 فقط یکی.
    evals = [
        ("EV-01A", "P-01", "1405/08/01", 40, "غیر عملیاتی"),
        ("EV-01B", "P-01", "1405/09/01", 80, "عملیاتی مشروط"),
        ("EV-02A", "P-02", "1405/08/02", 100, "عملیاتی"),
        ("EV-02B", "P-02", "1405/09/02", 29, "غیر عملیاتی"),
        ("EV-03A", "P-03", "1405/08/03", 90, "عملیاتی"),
        ("EV-03B", "P-03", "1405/09/03", 95, "عملیاتی مشروط"),
        ("EV-04A", "P-04", "1405/08/04", 70, "عملیاتی مشروط"),
        ("EV-04B", "P-04", "1405/09/04", 45, "عملیاتی مشروط"),
        ("EV-05A", "P-05", "1405/09/05", 100, "عملیاتی"),
    ]
    for tracking, plate, date, readiness, status in evals:
        conn.execute(
            "INSERT INTO evaluations (tracking, plate, date, readiness,"
            " status, summary) VALUES (?, ?, ?, ?, ?, '')",
            (tracking, plate, date, readiness, status))
    faults = [
        ("FLT-01", "EV-01B", "P-01", "لنت ترمز", "ترمز", "باز",
         "عملیاتی مشروط", 20),
        ("FLT-02", "EV-01B", "P-01", "روغن موتور", "موتور", "رفع شده",
         "عملیاتی", 5),
        ("FLT-03", "EV-02B", "P-02", "گیربکس", "گیربکس", "باز",
         "غیر عملیاتی", 70),
        ("FLT-04", "EV-03B", "P-03", "چراغ جلو", "برق", "باز",
         "عملیاتی", 5),
        ("FLT-05", "EV-04B", "P-04", "کمک فنر", "جلوبندی", "منتقل شده",
         "عملیاتی مشروط", 20),
        ("FLT-06", "EV-01A", "P-01", "برف‌پاک‌کن", "بدنه", "باز",
         "عملیاتی", 5),  # روی ارزیابی قدیمی — در آمادگی حساب نمی‌شود
    ]
    for (tracking, ev, plate, desc, sub, status, sev, impact) in faults:
        conn.execute(
            "INSERT INTO faults (tracking, evaluation_id, plate,"
            " description, subsystem, status, severity, impact)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (tracking, ev, plate, desc, sub, status, sev, impact))
    conn.execute("INSERT INTO garages (tracking, name, city, province,"
                 " unit_code) VALUES ('GRG-1', 'شهید همت', 'مشهد',"
                 " 'خراسان رضوی', '01')")
    conn.execute("INSERT INTO personnel (code, first_name, last_name,"
                 " hourly_rate, overtime_rate, active)"
                 " VALUES ('PER-1', 'حسن', 'محمدی', 180000, 270000, 1)")
    conn.execute("INSERT INTO personnel (code, first_name, last_name,"
                 " hourly_rate, overtime_rate, active)"
                 " VALUES ('PER-2', 'علی', 'رضایی', 200000, 300000, 1)")
    requests = [
        ("REQ-1", "EV-01B", "P-01", "تایید شده", "1405/09/03"),
        ("REQ-2", "EV-02B", "P-02", "در انتظار تایید", "1405/09/04"),
        ("REQ-3", "EV-03B", "P-03", "تایید شده", "1405/09/05"),
    ]
    for tracking, ev, plate, status, date in requests:
        conn.execute(
            "INSERT INTO repair_requests (tracking, evaluation_id, plate,"
            " description, status, date) VALUES (?, ?, ?, '', ?, ?)",
            (tracking, ev, plate, status, date))
    # REQ-1 دو خرابی دارد (ترتیب GROUP_CONCAT تضمین‌شده نیست)؛
    # REQ-3 هیچ خرابی ندارد (GROUP_CONCAT NULL).
    conn.execute("INSERT INTO request_faults (request_id, fault_id)"
                 " VALUES ('REQ-1', 'FLT-01')")
    conn.execute("INSERT INTO request_faults (request_id, fault_id)"
                 " VALUES ('REQ-1', 'FLT-02')")
    conn.execute("INSERT INTO request_faults (request_id, fault_id)"
                 " VALUES ('REQ-2', 'FLT-03')")
    work_orders = [
        ("WO-1", "REQ-1", "P-01", "بسته شده", "GRG-1",
         "1405/09/06", "1405/09/08"),
        ("WO-2", "REQ-3", "P-03", "باز", "GRG-1", "1405/09/07",
         "1405/09/10"),  # end_date در اسکیما NOT NULL است
    ]
    for tracking, req, plate, status, garage, date, end in work_orders:
        conn.execute(
            "INSERT INTO work_orders (tracking, request_id, plate, shop,"
            " parts, status, garage_id, date, end_date)"
            " VALUES (?, ?, ?, '', '', ?, ?, ?, ?)",
            (tracking, req, plate, status, garage, date, end))
    conn.execute("INSERT INTO work_order_parts (work_order_id, part_name,"
                 " quantity, unit_price) VALUES ('WO-1', 'لاستیک بارز',"
                 " 1, 1500000)")
    conn.execute("INSERT INTO work_order_parts (work_order_id, part_name,"
                 " quantity, unit_price) VALUES ('WO-1', 'لنت ترمز',"
                 " 2, 350000)")
    conn.execute("INSERT INTO work_order_parts (work_order_id, part_name,"
                 " quantity, unit_price) VALUES ('WO-2', 'فیلتر روغن',"
                 " 1, 450000)")
    conn.execute("INSERT INTO work_order_mechanics (work_order_id,"
                 " personnel_code, hours_normal, hours_overtime)"
                 " VALUES ('WO-1', 'PER-1', 2, 0)")
    conn.execute("INSERT INTO work_order_mechanics (work_order_id,"
                 " personnel_code, hours_normal, hours_overtime)"
                 " VALUES ('WO-1', 'PER-2', 1, 1)")
    conn.execute("INSERT INTO work_order_mechanics (work_order_id,"
                 " personnel_code, hours_normal, hours_overtime)"
                 " VALUES ('WO-2', 'PER-1', 3, 0)")


def _run_core(spec, sql_key):
    """(ردیف‌ها، COUNT) یک spec با «sql» یا «sql_fast» — مستقیم از DB."""
    spec = report_builder.normalize_spec(spec, cap_limit=False)
    view = report_builder._view(spec["entity"])
    order_sql = report_builder._order_sql(spec)
    core_sql, params = report_builder._core_sql(spec, view[sql_key])
    with db.connect() as conn:
        cur = conn.execute(f"{core_sql} {order_sql}", tuple(params))
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]
        count = conn.execute(f"SELECT COUNT(*) FROM ({core_sql})",
                             tuple(params)).fetchone()[0]
    return rows, count


def _normalize_rows(entity, rows):
    """مقایسه ردیف‌ها — فقط نمای requests: ترتیب GROUP_CONCAT تضمین
    نیست، پس اجزای «خرابی‌ها» مرتب می‌شوند."""
    if entity != "requests":
        return rows
    out = []
    for row in rows:
        row = dict(row)
        if row.get("faults"):
            row["faults"] = "؛ ".join(sorted(row["faults"].split("؛ ")))
        out.append(row)
    return out


def _reading(text):
    """شکل خواندنی (reading order) یک رشته خالص فارسی — همان چیزی که
    pypdf از PDF استخراج می‌کند (معکوس رشته شکل‌یافته دیداری)."""
    return pdf_report._fa(text)[::-1]


def _pdf_pages(data):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    return [(page.extract_text() or "") for page in reader.pages]


def _poll_job(job_id, timeout=90):
    """وضعیت جاب را بپرس تا ready یا failed شود."""
    deadline = time.monotonic() + timeout
    final = None
    while time.monotonic() < deadline:
        final = report_jobs.get_job_status(job_id)
        if final is not None and final["status"] in ("ready", "failed"):
            return final
        time.sleep(0.1)
    self_fail = f"جاب {job_id} در {timeout} ثانیه ready نشد: {final}"
    raise AssertionError(self_fail)


class Round42Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        query_optimizer.clear_cache()
        query_optimizer.review_calls = 0

    def tearDown(self):
        query_optimizer.clear_cache()
        self.tmp.cleanup()

    # ---------- (الف) SQL دست‌نویس = SQL اصلی ----------

    def test_a_fast_sql_identical_per_view(self):
        """هر ۵ نما، چند ترکیب فیلتر: ردیف‌ها + ترتیب + COUNT عیناً همان."""
        with db.connect() as conn:
            _seed_rich(conn)
        for entity, specs in SPECS.items():
            for spec in specs:
                with self.subTest(entity=entity, spec=spec):
                    orig_rows, orig_count = _run_core(spec, "sql")
                    fast_rows, fast_count = _run_core(spec, "sql_fast")
                    norm_orig = _normalize_rows(entity, orig_rows)
                    norm_fast = _normalize_rows(entity, fast_rows)
                    if not spec.get("sort_by"):
                        # بدون ORDER BY ترتیب تضمین‌شده نیست — مجموعه‌ای مقایسه کن
                        norm_orig = sorted(norm_orig, key=repr)
                        norm_fast = sorted(norm_fast, key=repr)
                    self.assertEqual(
                        norm_fast, norm_orig,
                        f"ردیف‌ها فرق دارند: {entity} {spec}")
                    self.assertEqual(fast_count, orig_count,
                                     f"COUNT فرق دارد: {entity} {spec}")
                    # مسیر عمومی (count_report_rows + iter_report_rows)
                    # هم همان عدد/ردیف‌ها را می‌دهد
                    self.assertEqual(
                        report_builder.count_report_rows(spec), orig_count)
                    public_rows = [r for chunk in
                                   report_builder.iter_report_rows(spec)
                                   for r in chunk]
                    norm_public = _normalize_rows(entity, public_rows)
                    if not spec.get("sort_by"):
                        norm_public = sorted(norm_public, key=repr)
                    self.assertEqual(norm_public, norm_orig)

    def test_a_zero_row_spec_is_not_zero(self):
        """spec مشروط+۷۰ روی داده تست صفر نیست — SQL تبرئه شد
        (روی ۲۰ هزارتایی ۲٬۵۵۵ ردیف؛ ۰ روی PC وحید از فیلترهای مدل
        یا بازنویسی بهینه‌ساز آمده بود، نه از SQL)."""
        with db.connect() as conn:
            _seed_rich(conn)
        orig_rows, orig_count = _run_core(ZERO_ROW_SPEC, "sql")
        fast_rows, fast_count = _run_core(ZERO_ROW_SPEC, "sql_fast")
        self.assertGreater(orig_count, 0)
        self.assertEqual(fast_count, orig_count)
        self.assertEqual(sorted(fast_rows, key=repr),
                         sorted(orig_rows, key=repr))
        # P-01 (آمادگی ۸۰، مشروط) و P-03 (آمادگی ۹۵، مشروط) می‌افتند
        self.assertEqual({r["plate"] for r in orig_rows}, {"P-01", "P-03"})

    def test_a_fast_sql_has_no_correlated_subquery(self):
        """SQL دست‌نویس هیچ ساب‌کوئری همبسته‌ای ندارد (همه CTE هستند)."""
        for entity, view in report_builder.VIEWS.items():
            fast = view["sql_fast"]
            self.assertNotIn("WHERE plate = e.plate", fast, entity)
            self.assertNotIn("WHERE f.evaluation_id = ev.tracking",
                             fast, entity)
            self.assertNotIn("WHERE rf.request_id = r.tracking",
                             fast, entity)
            self.assertNotIn("WHERE work_order_id = wo.tracking",
                             fast, entity)

    # ---------- (د) پین: مسیر گزارش مدل را صدا نمی‌زند ----------

    def test_d_report_path_never_calls_model(self):
        """COUNT + ردیف‌ها + prepare با optimizeِ خراب هم درست کار
        می‌کنند و review_calls صفر می‌ماند."""
        with db.connect() as conn:
            _seed_rich(conn)
        with patch.object(query_optimizer, "optimize",
                          side_effect=AssertionError(
                              "مسیر گزارش نباید بهینه‌ساز را صدا بزند")):
            self.assertEqual(
                report_builder.count_report_rows(ZERO_ROW_SPEC), 2)
            rows = [r for chunk in report_builder.iter_report_rows(
                ZERO_ROW_SPEC) for r in chunk]
            self.assertEqual(len(rows), 2)
            prepared = report_builder.prepare_report_query(ZERO_ROW_SPEC)
            self.assertIn("sql", prepared)
            self.assertIn("SELECT", prepared["sql"])
            rows2 = [r for chunk in report_builder.iter_report_rows(
                ZERO_ROW_SPEC, prepared=prepared) for r in chunk]
            self.assertEqual(rows2, rows)
        self.assertEqual(query_optimizer.review_calls, 0)

    # ---------- (ب) رندر Canvas ----------

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    def test_b_pdf_is_valid_and_has_content(self):
        """PDF کوچک معتبر است؛ عنوان + یک پلاک + خط مجموع در آن است."""
        with db.connect() as conn:
            _seed_rich(conn)
        spec = {"entity": "equipment"}
        data = pdf_report.make_pdf_streaming(
            spec, total=report_builder.count_report_rows(spec))
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertGreater(len(data), 3000)
        self.assertIn(b"Vazirmatn", data)
        pages = _pdf_pages(data)
        self.assertEqual(len(pages), 1)
        text = pages[0]
        self.assertIn(_reading("تجهیزها"), text)
        self.assertIn(_reading("سمند"), text)
        # خط مجموع روی همان صفحه آخر است
        self.assertIn("۶", text)  # تعداد ردیف‌ها: ۶ تجهیز
        self.assertIn(_reading("مجموع"), text)

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    def test_b_pdf_header_on_every_page(self):
        """گزارش چندصفحه‌ای: سربرگ در همه صفحه‌ها تکرار می‌شود و
        تعداد صفحه‌ها معقول است (۶۲ ردیف ≈ ۳ صفحه)."""
        with db.connect() as conn:
            _seed_rich(conn)
            for i in range(60):
                conn.execute(
                    "INSERT INTO equipment (tracking, plate, name, kind,"
                    " unit_code) VALUES (?, ?, ?, 'سواری', '01')",
                    (f"EQ-X{i}", f"9{i:03d}", f"سمند {i}"))
                conn.execute(
                    "INSERT INTO evaluations (tracking, plate, date,"
                    " readiness, status, summary)"
                    " VALUES (?, ?, '1405/09/09', 100, 'عملیاتی', '')",
                    (f"EV-X{i}", f"9{i:03d}"))
        spec = {"entity": "equipment"}
        total = report_builder.count_report_rows(spec)
        self.assertEqual(total, 66)
        data = pdf_report.make_pdf_streaming(spec, total=total)
        pages = _pdf_pages(data)
        self.assertGreaterEqual(len(pages), 2)
        self.assertLessEqual(len(pages), 5)
        header = _reading("پلاک")
        # سربرگ در همه صفحه‌ها هست، به‌جز صفحه آخری که فقط خط مجموع
        # در آن جا نشده (طرح قدیمی هم خط مجموع را بدون سربرگ می‌آورد)
        for i, text in enumerate(pages[:-1]):
            self.assertIn(header, text, f"سربرگ در صفحه {i + 1} نیست")
        # خط مجموع فقط در صفحه آخر است
        self.assertIn(_reading("مجموع"), pages[-1])
        self.assertIn("۶۶", pages[-1])
        if header not in pages[-1]:
            self.assertNotIn(_reading("سمند"), pages[-1],
                             "صفحه آخر بدون سربرگ نباید ردیفی داشته باشد")

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    def test_b_pdf_empty_result_still_valid(self):
        """نتیجه خالی: PDF معتبر + «چیزی پیدا نشد.»"""
        with db.connect() as conn:
            _seed_rich(conn)
        spec = {"entity": "equipment",
                "filters": [{"field": "name", "op": "eq",
                             "value": "خودرویی که نیست"}]}
        data = pdf_report.make_pdf_streaming(spec, total=0)
        self.assertTrue(data.startswith(b"%PDF-"))
        pages = _pdf_pages(data)
        self.assertEqual(len(pages), 1)
        self.assertIn(_reading("چیزی پیدا نشد."), pages[0])

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    @unittest.skipUnless(PHOTO_PRESENT,
                         "عکس خودرو در frontend/public نیست — واترمارک ساخته نمی‌شود")
    def test_b_pdf_watermark_present(self):
        """واترمارک (فرم XObject) در PDF هست."""
        with db.connect() as conn:
            _seed_rich(conn)
        data = pdf_report.make_pdf_streaming({"entity": "equipment"},
                                             total=6)
        self.assertIn(b"/Subtype /Image", data)
        self.assertIn(b"/Subtype /Form", data)

    @unittest.skipUnless(FONTS_PRESENT,
                         "فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
    @unittest.skipUnless(DEMO_20K_DB.is_file(),
                         "/tmp/demo-20k.db نیست — اول scripts/seed_big_demo.py --db /tmp/demo-20k.db --equipment 20000 --clean")
    def test_b_pdf_render_under_ten_seconds_for_20k_rows(self):
        """رندر ۲۰ هزار ردیف تجهیز زیر ۱۰ ثانیه است (پلات‌پس: ۲۰٫۴۰ ثانیه؛
        Canvas اندازه‌گیری‌شده روی همین VM: ~۸٫۴ ثانیه)."""
        store.set_db_path(str(DEMO_20K_DB))
        spec = {"entity": "equipment"}
        total = report_builder.count_report_rows(spec)
        self.assertEqual(total, 20000)
        t0 = time.monotonic()
        data = pdf_report.make_pdf_streaming(spec, total=total)
        elapsed = time.monotonic() - t0
        self.assertTrue(data.startswith(b"%PDF-"))
        self.assertLess(
            elapsed, 10.0,
            f"رندر ۲۰ هزار ردیف {elapsed:.2f} ثانیه شد — هدف زیر ۱۰ ثانیه است")

    # ---------- (ج) Excel ----------

    def test_c_xlsx_valid_headers_values_types(self):
        """xlsx معتبر است: سرستون فارسی، عددها عدد، رشته‌ها رشته."""
        with db.connect() as conn:
            _seed_rich(conn)
        spec = {"entity": "equipment"}
        total = report_builder.count_report_rows(spec)
        buf = io.BytesIO()
        written = excel_report.write_xlsx(spec, total, buf,
                                          use_streaming=False)
        self.assertEqual(written, 6)
        buf.seek(0)
        wb = load_workbook(buf)
        ws = wb.active
        self.assertEqual(ws.title, "تجهیزها")
        self.assertTrue(ws.sheet_view.rightToLeft)
        rows = list(ws.iter_rows(values_only=True))
        self.assertEqual(rows[0], ("پلاک", "نام خودرو", "یگان", "آمادگی ٪",
                                   "وضعیت", "تاریخ ارزیابی", "خرابی باز"))
        self.assertEqual(len(rows), 7)  # سرستون + ۶ ردیف
        by_plate = {r[0]: r for r in rows[1:]}
        row = by_plate["P-01"]
        self.assertEqual(row[1], "سمند LX")
        self.assertEqual(row[3], 80)
        self.assertIsInstance(row[3], int)
        # خرابی باز P-01 دو تاست: FLT-01 (ارزیابی آخری) + FLT-06
        # (ارزیابی قدیمی — نما همه خرابی‌های باز پلاک را می‌شمارد)
        self.assertEqual(row[6], 2)
        self.assertIsInstance(row[6], int)
        # تجهیز بدون ارزیابی: ستون‌های ارزیابی خالی‌اند (None)
        row6 = by_plate["P-06"]
        self.assertIsNone(row6[3])
        self.assertIsNone(row6[4])
        self.assertEqual(row6[6], 0)
        self.assertTrue(ws["A1"].font.bold)

    def test_c_xlsx_filename(self):
        """اسم فایل: report-<entity>-<stamp>.xlsx (لاتین)."""
        name = excel_report.xlsx_filename({"entity": "equipment"})
        self.assertRegex(name, r"^report-equipment-\d{8}-\d{6}\.xlsx$")

    def test_c_xlsx_streaming_matches_instant(self):
        """مسیر استریمینگ (کرسر باز) همان ردیف‌های مسیر فوری را می‌دهد."""
        with db.connect() as conn:
            _seed_rich(conn)
        spec = {"entity": "work_orders"}
        total = report_builder.count_report_rows(spec)
        buf1, buf2 = io.BytesIO(), io.BytesIO()
        w1 = excel_report.write_xlsx(spec, total, buf1, use_streaming=False)
        w2 = excel_report.write_xlsx(spec, total, buf2, use_streaming=True)
        self.assertEqual(w1, w2)
        self.assertEqual(w1, 2)
        rows1 = list(load_workbook(io.BytesIO(buf1.getvalue())).active
                     .iter_rows(values_only=True))
        rows2 = list(load_workbook(io.BytesIO(buf2.getvalue())).active
                     .iter_rows(values_only=True))
        self.assertEqual(rows1, rows2)
        # جمع هزینه WO-1: قطعات ۱٬۵۰۰٬۰۰۰ + ۲×۳۵۰٬۰۰۰
        # + مکانیک ۲×۱۸۰٬۰۰۰ + (۱×۲۰۰٬۰۰۰ + ۱×۳۰۰٬۰۰۰) = ۳٬۰۶۰٬۰۰۰
        by_tracking = {r[0]: r for r in rows1[1:]}
        self.assertEqual(by_tracking["WO-1"][8], 3060000)

    def test_c_xlsx_ready_job_instant_path(self):
        """جاب آماده فوری (≤۲۰۰۰ ردیف): ready + فایل xlsx معتبر."""
        with db.connect() as conn:
            _seed_rich(conn)
        spec = {"entity": "equipment"}
        status = report_jobs.create_ready_xlsx_job(spec, 6)
        self.assertEqual(status["status"], "ready")
        self.assertEqual(status["format"], "xlsx")
        self.assertTrue(status["file_url"].endswith("/file"))
        path, filename = report_jobs.job_file(status["job_id"])
        self.assertIsNotNone(path)
        self.assertTrue(filename.endswith(".xlsx"))
        self.assertTrue(Path(path).is_file())
        wb = load_workbook(path)
        rows = list(wb.active.iter_rows(values_only=True))
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows[0][0], "پلاک")

    def test_c_xlsx_background_job_worker(self):
        """جاب پس‌زمینه xlsx (>۲۰۰۰ ردیف): ready می‌شود، فایل درست
        است و ورکر openai را لود نکرده (مثل جاب CSV راند ۳۸)."""
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
            for i in range(1, 2102):
                conn.execute(
                    "INSERT INTO equipment (tracking, plate, name, kind,"
                    " unit_code) VALUES (?, ?, ?, 'سواری', '01')",
                    (f"EQ-{i:04d}", f"T-{i:04d}", f"خودرو {i}"))
        spec = {"entity": "equipment", "filters": [],
                "sort_by": None, "sort_dir": "asc", "limit": 200}
        status = report_jobs.create_job(spec, 2101, fmt="xlsx")
        job_id = status["job_id"]
        final = _poll_job(job_id, timeout=90)
        self.assertEqual(final["status"], "ready", final)
        sidecar = json.loads(
            (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                encoding="utf-8"))
        self.assertIs(sidecar.get("openai_loaded"), False,
                      "ورکر نباید openai را ایمپورت کرده باشد")
        xlsx_path = report_jobs.JOBS_DIR / f"{job_id}.xlsx"
        self.assertTrue(xlsx_path.exists())
        wb = load_workbook(xlsx_path)
        rows = list(wb.active.iter_rows(values_only=True))
        self.assertEqual(len(rows), 2102)  # سرستون + ۲۱۰۱ ردیف
        self.assertEqual(rows[0][0], "پلاک")


if __name__ == "__main__":
    unittest.main()
