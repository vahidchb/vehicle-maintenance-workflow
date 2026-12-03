"""تست‌های راوند ۴۳ — حذف دکمه‌های «آخرین گزارش».

به خواست وحید (۲۰۲۶-۱۲-۰۳): دکمه‌های سربرگ «آخرین گزارش» خوب نیستند
(«خوب نیس») — حذف شدند: سربرگ چت اصلی و سربرگ سرچ مقاله، هر سه فرمت
(PDF/CSV/Excel)، به‌همراه چسباندن دوباره spec ذخیره‌شده به پیگیری‌های
«گزارشش کن» (ماژول last_report فقط نگهبان متنی ماند؛ جدول
last_report_spec در اسکیما می‌ماند ولی دیگر چیزی در آن نوشته/خوانده
نمی‌شود — تست جدول در test_round38.test_d2).

می‌ماند: دکمه‌های دانلود زیر پیامِ خودِ گزارش (PDF/CSV/Excel)،
اندپوینت‌های دانلود و جاب‌ها، قانون پرامپت «گزارشش کن یعنی دوباره
build_report» (COUNT تازه، چند ثانیه)، و نگهبان متنی راوند ۳۸.

اجرا:
    python -m unittest discover -s tests -v
"""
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
from maintenance import config, db, last_report, store, tools
from maintenance.chat import SYSTEM_PROMPT

FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "src" / "app"


def _fake_message(content=None, tool_calls=None):
    """پیام جعلی مدل: content و/یا tool_calls، با model_dump."""
    message = SimpleNamespace(content=content, tool_calls=tool_calls)

    def model_dump(exclude_none=False):
        data = {"role": "assistant"}
        if content is not None or not exclude_none:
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


def _fake_call(name, arguments, call_id="call-1"):
    """یک tool_call جعلی با آرگومان‌های JSON."""
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(
            arguments, ensure_ascii=False)),
    )


def _fake_response(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _seed_many_equipment(conn, count: int) -> None:
    """count تجهیز با پلاک یکتا."""
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    for i in range(1, count + 1):
        conn.execute(
            "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
            " VALUES (?, ?, ?, 'سواری', '01')",
            (f"EQ-{i:03d}", f"T-{i:04d}", f"خودرو {i}"))


class Round43Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        tools.clear_build_report_entries()

    def tearDown(self):
        tools.clear_build_report_entries()
        self.tmp.cleanup()

    def _post(self, client, message, session_id=None):
        return client.post("/api/chat", json={
            "message": message, "session_id": session_id})

    # (الف) قالب: دکمه سربرگ نیست؛ دکمه زیر پیام هست
    def test_a_no_header_button_in_template(self):
        """app.html: هیچ «دانلود آخرین گزارش» و downloadLatest* نیست؛
        دکمه‌های زیر پیام (PDF/CSV/Excel) سر جایشان‌اند."""
        html = (FRONTEND / "app.html").read_text(encoding="utf-8")
        for gone in ("دانلود آخرین گزارش", "downloadLatestReport",
                     "downloadLatestCsv", "downloadLatestXlsx",
                     "headerReportError", "articleHeaderReportError"):
            self.assertNotIn(gone, html, gone)
        for kept in ("دانلود PDF گزارش", "دانلود CSV", "دانلود Excel",
                     "downloadReport(msg)", "downloadReportCsv(msg)",
                     "downloadReportXlsx(msg)"):
            self.assertIn(kept, html, kept)

    # (ب) app.ts: هیچ مکانیزم سربرگ/ذخیره spec نیست؛ دانلود زیر پیام هست
    def test_b_no_header_machinery_in_app_ts(self):
        """app.ts: کلیدهای localStorage گزارش، latest*/stored* و
        downloadLatest* نیستند؛ downloadReport* زیر پیام سر جایشان‌اند."""
        ts = (FRONTEND / "app.ts").read_text(encoding="utf-8")
        for gone in ("vm-last-report-chat", "vm-last-report-article",
                     "downloadLatestReport", "downloadLatestCsv",
                     "downloadLatestXlsx", "latestChatReport",
                     "latestArticleReport", "storedChatReport",
                     "storedArticleReport", "storedChatJob",
                     "storedArticleJob", "headerReportError",
                     "articleHeaderReportError", "loadStoredReport"):
            self.assertNotIn(gone, ts, gone)
        for kept in ("downloadReport(", "downloadReportCsv(",
                     "downloadReportXlsx(", "startReportDownload",
                     "startCsvDownload", "startXlsxDownload"):
            self.assertIn(kept, ts, kept)

    # (ج) پیگیری «گزارشش کن» دیگر spec دور قبل را نمی‌چسباند
    def test_c_followup_does_not_reattach(self):
        """دو دور: لیست → «گزارشش کن» متنی: report همان None است و جمله
        وعده‌دهنده دکمه با جمله درست عوض می‌شود (برعکس تست الف راوند ۳۸)."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        fake1 = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "equipment"})]))
        fake2 = _fake_response(_fake_message(
            content="از دکمه «دانلود PDF گزارش» زیر این پیام استفاده کن."))
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL",
                          "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", side_effect=[fake1, fake2]):
            with TestClient(api_module.app) as client:
                r1 = self._post(client, "لیست تجهیزات را بده")
                self.assertEqual(r1.status_code, 200)
                self.assertIsNotNone(r1.json()["report"])
                sid = r1.json()["session_id"]
                r2 = self._post(client, "گزارشش کن", session_id=sid)
        self.assertEqual(r2.status_code, 200)
        body = r2.json()
        self.assertIsNone(body["report"])
        self.assertEqual(
            body["reply"], "برای دانلود، اول گزارش را با فیلترش دوباره بخواه.")

    # (د) دور گزارش هنوز spec دارد — دکمه زیر همان پیام می‌آید
    def test_d_report_turn_still_attaches_spec(self):
        """دور build_report: spec با entity و total واقعی می‌چسبد و جواب یک خط است."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        fake = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "equipment"})]))
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL",
                          "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", return_value=fake):
            with TestClient(api_module.app) as client:
                resp = self._post(client, "لیست تجهیزات را بده")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIsNotNone(body["report"])
        self.assertEqual(body["report"]["entity"], "equipment")
        self.assertEqual(body["report"]["total"], 60)
        self.assertEqual(body["reply"], "تجهیزها — 60 ردیف")

    # (ه) ماژول last_report فقط نگهبان متنی است
    def test_e_last_report_module_is_guard_only(self):
        """save/load/is_report_followup حذف شده‌اند؛ فقط rewrite_button_mention مانده."""
        self.assertTrue(callable(last_report.rewrite_button_mention))
        for gone in ("save_last_report_spec", "load_last_report_spec",
                     "is_report_followup"):
            self.assertFalse(hasattr(last_report, gone), gone)
        self.assertEqual(
            last_report.rewrite_button_mention(
                "از دکمه «دانلود PDF گزارش» زیر این پیام استفاده کن."),
            "برای دانلود، اول گزارش را با فیلترش دوباره بخواه.")

    # (و) پرامپت دیگر به دکمه سربرگ ارجاع نمی‌دهد
    def test_f_prompt_has_no_header_button_reference(self):
        """پرامپت: قانون «دوباره build_report» هست؛ ارجاع به دکمه سربرگ نیست."""
        norm = " ".join(SYSTEM_PROMPT.split())
        self.assertIn("دوباره build_report", norm)
        self.assertIn("فقط به پیام قبلی ارجاع نده", norm)
        self.assertIn("دکمه‌ای نیست", norm)
        self.assertNotIn("دانلود آخرین گزارش", norm)
        self.assertNotIn("سربرگ چت", norm)


if __name__ == "__main__":
    unittest.main()
