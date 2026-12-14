"""تست‌های راوند ۳۳ — همه لیست‌ها فقط PDF؛ در چت هیچی نشان داده نمی‌شود.

اجرا:
    python -m unittest discover -s tests -v

قانون وحید (۲۰۲۶-۱۲-۰۲): «هر جا گفت لیست بده یا لیست کن یا بده یا بیار
هر فهرست یا لیست یا گریدی را خواست فقط دانلود pdf کن بده دیگه تو چت بات
هیچی نشونش نده» — show_rows راوند ۳۲ حذف شد («نشان بده» هم «بده» دارد
و یعنی PDF). جواب چت برای هر لیست فقط یک خط است: نام لیست + تعداد
واقعی ردیف؛ لیست کامل فقط در PDF است.
"""
import inspect
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import config, db, report_builder, store, tool_select, tools
from maintenance.chat import SYSTEM_PROMPT


def _seed_many_equipment(conn, count: int) -> None:
    """count تجهیز با پلاک یکتا."""
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    for i in range(1, count + 1):
        conn.execute(
            "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
            " VALUES (?, ?, ?, 'سواری', '01')",
            (f"EQ-{i:03d}", f"T-{i:04d}", f"خودرو {i}"))


def _seed_many_faults(conn, count: int) -> None:
    """یک خودرو با count خرابی غیر عملیاتی."""
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    conn.execute(
        "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
        " VALUES ('EQ-1', '123', 'سمند LX', 'سواری', '01')")
    conn.execute(
        "INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
        " VALUES ('EV-1', (SELECT tracking FROM equipment WHERE plate='123'), '1405/09/01', 29, 'غیر عملیاتی', '')")
    for i in range(1, count + 1):
        conn.execute(
            "INSERT INTO faults (tracking, evaluation_id, description,"
            " subsystem, status, severity, impact)"
            " VALUES (?, 'EV-1', ?, 'موتور', 'باز', 'غیر عملیاتی', 10)",
            (f"FLT-{i:03d}", f"خرابی {i}"))


def _seed_work_order(conn) -> None:
    """یک حکم کار بسته‌شده با قطعه و دستمزد — جمع هزینه ۱٬۸۶۰٬۰۰۰."""
    conn.execute(
        "INSERT INTO evaluations (tracking, equipment_id, date, readiness, status,"
        " summary) VALUES ('EV-2', (SELECT tracking FROM equipment WHERE plate='789'), '1405/09/02', 29, 'غیر عملیاتی', '')")
    conn.execute(
        "INSERT INTO garages (tracking, name, city, province, unit_code)"
        " VALUES ('GRG-1', 'شهید همت', 'مشهد', 'خراسان رضوی', '01')")
    conn.execute(
        "INSERT INTO personnel (code, first_name, last_name, hourly_rate,"
        " overtime_rate, active)"
        " VALUES ('PER-2', 'حسن', 'محمدی', 180000, 270000, 1)")
    conn.execute(
        "INSERT INTO repair_requests (tracking, evaluation_id,"
        " description, status, date)"
        " VALUES ('REQ-1', 'EV-2', '', 'تایید شده', '1405/09/03')")
    conn.execute(
        "INSERT INTO work_orders (tracking, request_id, shop, parts,"
        " status, garage_id, date, end_date)"
        " VALUES ('WO-1', 'REQ-1', '', '', 'بسته شده', 'GRG-1',"
        " '1405/09/04', '1405/09/06')")
    conn.execute(
        "INSERT INTO work_order_parts (work_order_id, part_name, quantity,"
        " unit_price) VALUES ('WO-1', 'لاستیک بارز', 1, 1500000)")
    conn.execute(
        "INSERT INTO work_order_mechanics (work_order_id, personnel_code,"
        " hours_normal, hours_overtime) VALUES ('WO-1', 'PER-2', 2, 0)")


def _fake_message(content=None, tool_calls=None):
    """پیام جعلی مدل: content و/یا tool_calls، با model_dump."""
    message = SimpleNamespace(content=content, tool_calls=tool_calls)

    def model_dump(exclude_none=False):
        data = {}
        if content is not None:
            data["content"] = content
        if tool_calls is not None:
            data["tool_calls"] = [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name,
                              "arguments": c.function.arguments}}
                for c in tool_calls
            ]
        return data

    message.model_dump = model_dump
    return message


def _fake_response(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _fake_tool_call(name, arguments):
    return SimpleNamespace(
        id="call-1",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))


class Round33Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        tools.clear_build_report_entries()

    def tearDown(self):
        tools.clear_build_report_entries()
        self.tmp.cleanup()

    # (الف) «لیست تجهیزات را بده» → برچسب یک‌خطی + spec، صفر ردیف در چت
    def test_a_equipment_list_is_label_only(self):
        """build_report: فقط «تجهیزها — 60 ردیف»؛ هیچ ردیفی در چت نیست."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        text = tools.build_report("equipment")
        self.assertEqual(text, "تجهیزها — 60 ردیف")
        self.assertNotIn("T-0001", text)
        self.assertNotIn("خودرو 1", text)
        entries = tools.last_build_report_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["total"], 60)
        self.assertEqual(entries[0]["spec"]["entity"], "equipment")

    def test_a_full_turn_list_reply_is_label_plus_spec(self):
        """دور کامل چت با build_report: جواب = برچسب یک‌خطی + spec برای دکمه PDF."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        fake = _fake_response(_fake_message(
            tool_calls=[_fake_tool_call("build_report", {"entity": "equipment"})]))
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL", "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", return_value=fake):
            with TestClient(api_module.app) as client:
                resp = client.post("/api/chat", json={
                    "message": "لیست تجهیزات را بده", "session_id": None})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["reply"], "تجهیزها — 60 ردیف")
        self.assertNotIn("T-0001", body["reply"])
        self.assertEqual(body["report"]["entity"], "equipment")
        self.assertEqual(body["report"]["total"], 60)

    # (ب) «خرابی‌های غیر عملیاتی را بده» → PDF، نه ردیف چت
    def test_b_non_operational_faults_go_to_pdf(self):
        """خرابی غیر عملیاتی با فیلتر: برچسب «خرابی‌ها — 60 ردیف»، بدون ردیف."""
        with db.connect() as conn:
            _seed_many_faults(conn, 60)
        text = tools.build_report(
            "faults",
            filters=[{"field": "severity", "op": "eq", "value": "غیر عملیاتی"}])
        self.assertEqual(text, "خرابی‌ها — 60 ردیف")
        self.assertNotIn("FLT-001", text)
        self.assertNotIn("خرابی 1", text)
        entries = tools.last_build_report_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["total"], 60)
        self.assertEqual(entries[0]["spec"]["entity"], "faults")

    # (ج) show_rows رفته است
    def test_c_show_rows_is_gone(self):
        """show_rows از اسکیما، تابع ابزار، پرامپت و report_builder حذف شده است."""
        schema = next(t for t in tools.TOOLS
                      if t["function"]["name"] == "build_report")
        props = schema["function"]["parameters"]["properties"]
        self.assertNotIn("show_rows", props)
        self.assertNotIn("limit", props)
        self.assertNotIn("show_rows",
                         inspect.signature(tools.build_report).parameters)
        self.assertNotIn("show_rows", SYSTEM_PROMPT)
        self.assertFalse(hasattr(report_builder, "format_report_text"))
        self.assertFalse(hasattr(report_builder, "build_report"))

    # (د) «سوابق پلاک 123 را بگو» هنوز ردیف در چت می‌دهد
    def test_d_tell_me_still_returns_rows(self):
        """«بگو» مسیر چت است: سابقه یک پلاک با ردیف‌ها می‌ماند."""
        with db.connect() as conn:
            _seed_many_faults(conn, 60)
        history = tools.run_report(report="vehicle_history", plate="123")
        self.assertIn("FLT-001", history)
        scoped = tools.run_report(report="faults_by_vehicle", plate="123")
        self.assertIn("FLT-001", scoped)
        vehicle = tools.search_vehicle("123")
        self.assertIn("123", vehicle)
        self.assertIn("سمند", vehicle)

    # (هـ) تک‌حقیقت با «بده»: هزینه حکم کار → جواب در چت، نه PDF
    def test_e_single_fact_bede_stays_in_chat(self):
        """«هزینه حکم کار WO-1 را بده» یک عدد است، نه لیست — در چت می‌ماند."""
        with db.connect() as conn:
            _seed_work_order(conn)
        text = tools.run_report(report="work_order_cost", work_order="WO-1")
        self.assertIn("1860000", text)
        self.assertIn("لاستیک بارز", text)
        # هیچ spec برای دکمه PDF ثبت نشده است.
        self.assertEqual(tools.last_build_report_entries(), [])

    # (و) اندپوینت PDF هنوز همه ردیف‌ها را می‌دهد (رگرسیون راوند ۳۲)
    def test_f_pdf_endpoint_still_returns_all_rows(self):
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

    # (ز) انتخاب تنبل: «لیست تجهیزات را بده» در همان دور اول ابزار گزارش را می‌گیرد
    def test_g_list_request_gets_report_tools_first_round(self):
        """«لیست بده» در دور اول build_report + ابزارهای جستجو را می‌گیرد."""
        names = tool_select.tool_names(tool_select.select_tools(
            [{"role": "user", "content": "لیست تجهیزات را بده"}], ""))
        self.assertIn("build_report", names)
        self.assertIn("search_evaluation", names)
        self.assertIn("run_report", names)

    # (ح) run_report برای لیست‌های بی‌قید به PDF سپرده می‌شود
    def test_h_run_report_bulk_lists_delegate_to_pdf(self):
        """pending_approvals و faults_by_vehicle بی‌قید و equipment_readiness
        برچسب یک‌خطی + spec می‌دهند، نه ردیف."""
        with db.connect() as conn:
            _seed_many_faults(conn, 60)
            conn.execute(
                "INSERT INTO repair_requests (tracking, evaluation_id,"
                " description, status, date)"
                " VALUES ('REQ-9', 'EV-1', '', 'در انتظار تایید',"
                " '1405/09/03')")
        text = tools.run_report(report="faults_by_vehicle")
        self.assertEqual(text, "خرابی‌ها — 60 ردیف")
        self.assertNotIn("FLT-001", text)
        entries = tools.last_build_report_entries()
        self.assertEqual(entries[0]["spec"]["entity"], "faults")
        self.assertEqual(entries[0]["total"], 60)

        tools.clear_build_report_entries()
        text = tools.run_report(report="pending_approvals")
        self.assertEqual(text, "درخواست‌های تعمیراتی — 1 ردیف")
        entries = tools.last_build_report_entries()
        self.assertEqual(entries[0]["spec"]["entity"], "requests")
        self.assertEqual(entries[0]["total"], 1)

        tools.clear_build_report_entries()
        text = tools.run_report(report="equipment_readiness")
        self.assertEqual(text, "تجهیزها — 1 ردیف")
        entries = tools.last_build_report_entries()
        self.assertEqual(entries[0]["spec"]["entity"], "equipment")
        self.assertEqual(entries[0]["total"], 1)

    def test_h_full_turn_run_report_delegation_attaches_spec(self):
        """دور کامل چت با run_report بی‌قید: جواب برچسب است و spec روی دکمه PDF می‌نشیند."""
        with db.connect() as conn:
            _seed_many_faults(conn, 60)
            conn.execute(
                "INSERT INTO repair_requests (tracking, evaluation_id,"
                " description, status, date)"
                " VALUES ('REQ-9', 'EV-1', '', 'در انتظار تایید',"
                " '1405/09/03')")
        fake = _fake_response(_fake_message(
            tool_calls=[_fake_tool_call(
                "run_report", {"report": "pending_approvals"})]))
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL", "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", return_value=fake):
            with TestClient(api_module.app) as client:
                resp = client.post("/api/chat", json={
                    "message": "درخواست‌های در انتظار تایید را بده",
                    "session_id": None})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["reply"], "درخواست‌های تعمیراتی — 1 ردیف")
        self.assertEqual(body["report"]["entity"], "requests")
        self.assertEqual(body["report"]["total"], 1)


if __name__ == "__main__":
    unittest.main()
