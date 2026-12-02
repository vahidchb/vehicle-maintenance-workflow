"""تست‌های راوند ۳۲ — گزارش PDF بدون سقف؛ چت فقط خلاصه می‌دهد.

اجرا:
    python -m unittest discover -s tests -v

قانون‌های وحید (۲۰۲۶-۱۲-۰۲): (۱) PDF گزارش پیجینگ ندارد — همه ردیف‌های
مطابق می‌آیند؛ (۲) تا کاربر نخواسته، ردیف‌های PDF در چت لود نمی‌شوند —
چت فقط خلاصه می‌دهد (COUNT) و PDF یک اسکن کامل می‌کند، نه دو اسکن؛
(۳) لیست/گرید فقط در PDF است، نه در چت (مگر کاربر صریحاً در چت بخواهد).
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import db, pdf_report, report_builder, reports, store, tools


def _seed_many_equipment(conn, count: int) -> None:
    """count تجهیز با پلاک یکتا — برای اثبات اینکه سقف ۵۰ رفته است."""
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    for i in range(1, count + 1):
        conn.execute(
            "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
            " VALUES (?, ?, ?, 'سواری', '01')",
            (f"EQ-{i:03d}", f"T-{i:04d}", f"خودرو {i}"))


def _seed_many_faults(conn, count: int) -> None:
    """یک خودرو با count خرابی — برای run_report بی‌قید."""
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    conn.execute(
        "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
        " VALUES ('EQ-1', '123', 'سمند LX', 'سواری', '01')")
    conn.execute(
        "INSERT INTO evaluations (tracking, plate, date, readiness, status, summary)"
        " VALUES ('EV-1', '123', '1405/09/01', 29, 'غیر عملیاتی', '')")
    for i in range(1, count + 1):
        conn.execute(
            "INSERT INTO faults (tracking, evaluation_id, plate, description,"
            " subsystem, status, severity, impact)"
            " VALUES (?, 'EV-1', '123', ?, 'موتور', 'باز', 'غیر عملیاتی', 10)",
            (f"FLT-{i:03d}", f"خرابی {i}"))


class Round32Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        tools.clear_build_report_entries()

    def tearDown(self):
        tools.clear_build_report_entries()
        self.tmp.cleanup()

    # (الف) چت فقط خلاصه می‌دهد — تعداد واقعی، بدون هیچ ردیفی
    def test_a_build_report_summary_no_rows(self):
        """build_report در چت: خلاصه با تعداد واقعی (۶۰) و هیچ ردیفی."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        text = tools.build_report("equipment")
        self.assertIn("60 ردیف", text)
        self.assertIn("لیست کامل ردیف‌ها فقط در PDF گزارش است", text)
        self.assertNotIn("T-0001", text)
        self.assertNotIn("خودرو 1", text)
        entries = tools.last_build_report_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["total"], 60)
        self.assertEqual(entries[0]["spec"]["entity"], "equipment")

    def test_a_run_report_bulk_is_summary(self):
        """run_report بی‌قید (خرابی همه خودروها، ۶۰ تا): خلاصه، نه ۵۰ ردیف اول."""
        with db.connect() as conn:
            _seed_many_faults(conn, 60)
        text = tools.run_report(report="faults_by_vehicle")
        self.assertIn("60 ردیف", text)
        self.assertIn("فقط خلاصه می‌دهم", text)
        self.assertNotIn("FLT-001", text)

    def test_a_equipment_readiness_real_total(self):
        """آمادگی تجهیزات: total واقعی (۶۰) نه ۵۰ — باگ قدیمی len(rows)."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        result = reports.run_report("equipment_readiness")
        self.assertEqual(result["total"], 60)
        self.assertTrue(result["truncated"])
        text = reports.format_result(result)
        self.assertIn("60 ردیف", text)
        self.assertNotIn("T-0001", text)

    def test_a_show_rows_loads_one_page_on_request(self):
        """show_rows=true (فقط وقتی کاربر صریحاً خواست): یک صفحه ردیف در چت."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        text = tools.build_report("equipment", limit=3, show_rows=True)
        self.assertIn("T-0001", text)
        self.assertIn("فقط 3 ردیف اول نشان داده شد", text)

    def test_a_first_build_report_wins(self):
        """دو build_report در یک دور: اولین spec+total برای دکمه PDF می‌ماند."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        tools.build_report("equipment")
        tools.build_report("faults")
        entries = tools.last_build_report_entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["spec"]["entity"], "equipment")
        self.assertEqual(entries[0]["total"], 60)
        tools.clear_build_report_entries()
        self.assertEqual(tools.last_build_report_entries(), [])

    # (ب) PDF همه ردیف‌ها را می‌دهد — سقف ۵۰ رفته است
    def test_b_iter_yields_all_rows(self):
        """iter_report_rows: همه ۲۰۰ ردیف، دسته‌دسته، بدون LIMIT."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 200)
        chunks = list(report_builder.iter_report_rows({"entity": "equipment"}, 50))
        total = sum(len(c) for c in chunks)
        self.assertEqual(total, 200)
        self.assertEqual(len(chunks), 4)
        plates = [r["plate"] for c in chunks for r in c]
        self.assertEqual(len(set(plates)), 200)

    def test_b_pdf_endpoint_returns_all_rows(self):
        """POST /api/reports/pdf با limit=50: باز هم همه ۲۰۰ ردیف در PDF."""
        fonts = Path(__file__).resolve().parent.parent / "data" / "fonts"
        if not (fonts / "Vazirmatn-Regular.ttf").is_file():
            self.skipTest("فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
        with db.connect() as conn:
            _seed_many_equipment(conn, 200)
        spec = {"entity": "equipment", "filters": [], "limit": 50}
        with TestClient(api_module.app) as client:
            resp = client.post("/api/reports/pdf", json=spec)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/pdf", resp.headers["content-type"])
        self.assertTrue(resp.content.startswith(b"%PDF-"))
        from pypdf import PdfReader
        pages = len(PdfReader(io.BytesIO(resp.content)).pages)
        # ۲۰۰ ردیف ≈ ۱۰ صفحه؛ سقف قدیمی (۵۰ ردیف) فقط ~۳ صفحه می‌شد.
        self.assertGreaterEqual(pages, 8)

    def test_b_pdf_endpoint_filtered_all_rows(self):
        """PDF فیلتردار هم همه ردیف‌های مطابق را می‌دهد، نه ۵۰ تای اول."""
        fonts = Path(__file__).resolve().parent.parent / "data" / "fonts"
        if not (fonts / "Vazirmatn-Regular.ttf").is_file():
            self.skipTest("فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
        with db.connect() as conn:
            _seed_many_equipment(conn, 120)
        spec = {"entity": "equipment",
                "filters": [{"field": "name", "op": "contains", "value": "خودرو"}],
                "limit": 50}
        with TestClient(api_module.app) as client:
            resp = client.post("/api/reports/pdf", json=spec)
        self.assertEqual(resp.status_code, 200)
        from pypdf import PdfReader
        pages = len(PdfReader(io.BytesIO(resp.content)).pages)
        # ۱۲۰ ردیف ≈ ۶ صفحه؛ سقف قدیمی ~۳ صفحه بود.
        self.assertGreaterEqual(pages, 5)

    # (ج) مسیر چت برای گزارش فقط COUNT می‌زند — هیچ fetch ردیفی نیست
    def test_c_chat_report_is_count_only(self):
        """tools.build_report فقط یک COUNT اجرا می‌کند؛ هیچ SELECT ردیفی نیست."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        real_connect = db.connect
        seen = []

        @contextmanager
        def traced_connect():
            with real_connect() as conn:
                conn.set_trace_callback(seen.append)
                yield conn

        with patch.object(report_builder.db, "connect", traced_connect):
            text = tools.build_report("equipment")
        self.assertIn("60 ردیف", text)
        # فقط SELECTها را بشمار — COMMIT/Rollback اتصال هم ممکن است در
        # trace بیاید و ربطی به کوئری گزارش ندارد.
        selects = [s for s in seen if s.strip().upper().startswith("SELECT")]
        self.assertEqual(len(selects), 1)
        self.assertIn("COUNT(*)", selects[0])
        self.assertNotIn("LIMIT", selects[0])

    def test_c_show_rows_does_fetch_rows(self):
        """شاهد کنترل: show_rows=true واقعاً ردیف می‌خواند (LIMIT دارد)."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        real_connect = db.connect
        seen = []

        @contextmanager
        def traced_connect():
            with real_connect() as conn:
                conn.set_trace_callback(seen.append)
                yield conn

        with patch.object(report_builder.db, "connect", traced_connect):
            tools.build_report("equipment", show_rows=True)
        selects = [s for s in seen if s.strip().upper().startswith("SELECT")]
        self.assertTrue(any("LIMIT" in sql for sql in selects),
                        f"expected a LIMIT row fetch, saw: {selects}")

    # (د) سوال مستقیم (غیرگزارشی) هنوز ردیف‌ها را در چت می‌دهد
    def test_d_direct_question_still_returns_rows(self):
        """«خرابی‌های پلاک ۱۲۳ چیست؟» — جواب مستقیم با ردیف‌ها می‌ماند."""
        with db.connect() as conn:
            _seed_many_faults(conn, 60)
        text = tools.search_vehicle("123")
        self.assertIn("123", text)
        self.assertIn("سمند", text)
        history = tools.run_report(report="vehicle_history", plate="123")
        self.assertIn("FLT-001", history)
        scoped = tools.run_report(report="faults_by_vehicle", plate="123")
        self.assertIn("FLT-001", scoped)

    def test_d_small_reports_still_list_rows(self):
        """گزارش‌های تجمیعی کوچک (زیرمجموعه‌ها) مثل قبل لیست می‌دهند."""
        with db.connect() as conn:
            _seed_many_faults(conn, 3)
        text = tools.run_report(report="faults_by_subsystem")
        self.assertIn("موتور", text)
        self.assertIn("3", text)


if __name__ == "__main__":
    unittest.main()
