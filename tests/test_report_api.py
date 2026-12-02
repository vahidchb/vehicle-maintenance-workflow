"""تست سرتاسری گزارش‌ساز از مسیر API (راوند ۲۱).

اجرا:
    python -m unittest discover -s tests -v

جریان واقعی را تست می‌کند: POST /api/chat با یک فراخوانی جعلی
build_report از مدل → جواب چت باید خلاصه گزارش (تعداد واقعی، بدون ردیف)
+ spec گزارش را برگرداند؛ بعد POST /api/reports/pdf با همان spec باید
PDF بدهد. هیچ فراخوانی واقعی به مدل (LLM) نمی‌شود.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# کلید و آدرس ساختگی — فقط برای اینکه /api/chat رد نکند؛ ask موک است.
os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import config, pdf_report, store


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


class ReportApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_chat_build_report_returns_spec(self):
        """چت با build_report: جواب خلاصه (تعداد واقعی، بدون ردیف) + spec
        برای دکمه PDF — راوند ۳۲: ردیف‌ها در چت نمی‌آیند، فقط در PDF."""
        args = {"entity": "equipment",
                "filters": [{"field": "readiness", "op": "lt", "value": 50}]}
        fake = _fake_response(_fake_message(
            tool_calls=[_fake_tool_call("build_report", args)]))
        # کلید/آدرس را اینجا پچ کن: وقتی کل سوئیت اجرا می‌شود، config ممکن
        # است قبل از setdefault بالای فایل ایمپورت شده باشد.
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL", "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", return_value=fake):
            with TestClient(api_module.app) as client:
                resp = client.post("/api/chat", json={
                    "message": "تجهیزهای با آمادگی زیر ۵۰٪ را نشان بده",
                    "session_id": None})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        # سید نمایشی: آخرین ارزیابی سمند ۱۲۳ آمادگی ۲۹٪ دارد (خرابی موتور،
        # غیر عملیاتی)؛ پژو ۴۵۶ بعد از بستن حکم کار ۱۰۰٪ است و پراید ۷۸۹
        # اصلا ارزیابی ندارد، پس فقط ۱۲۳ زیر ۵۰٪ است — ولی خلاصه فقط
        # تعداد را می‌گوید و هیچ ردیفی (پلاک، آمادگی) در چت نمی‌آید.
        self.assertIn("تجهیزها", body["reply"])
        self.assertIn("1 ردیف", body["reply"])
        self.assertNotIn("123", body["reply"])
        self.assertNotIn("29٪", body["reply"])
        self.assertNotIn("789", body["reply"])
        self.assertNotIn("456", body["reply"])
        self.assertEqual(body["report"]["entity"], "equipment")
        self.assertEqual(body["report"]["filters"],
                         [{"field": "readiness", "op": "lt", "value": 50}])
        # total روی spec می‌نشیند تا PDF بدون COUNT دوباره ساخته شود.
        self.assertEqual(body["report"]["total"], 1)

    def test_02_pdf_endpoint_returns_pdf(self):
        """همان spec را به /api/reports/pdf بده → PDF فارسی برگردد."""
        spec = {"entity": "equipment",
                "filters": [{"field": "readiness", "op": "lt", "value": 50}]}
        fonts = Path(__file__).resolve().parent.parent / "data" / "fonts"
        if not (fonts / "Vazirmatn-Regular.ttf").is_file():
            self.skipTest("فونت وزیرمتن در data/fonts نیست — اول python scripts/download_fonts.py")
        with TestClient(api_module.app) as client:
            resp = client.post("/api/reports/pdf", json=spec)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/pdf", resp.headers["content-type"])
        self.assertTrue(resp.content.startswith(b"%PDF-"))
        self.assertGreater(len(resp.content), 3000)
        self.assertIn("filename*=UTF-8", resp.headers["content-disposition"])

    def test_03_pdf_endpoint_bad_spec_is_400(self):
        spec = {"entity": "nope", "filters": []}
        with TestClient(api_module.app) as client:
            resp = client.post("/api/reports/pdf", json=spec)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("نمی‌شناسم", resp.json()["detail"])

    def test_04_pdf_endpoint_missing_fonts_is_400(self):
        # کش ثبت فونت را خالی کن و پوشه فونت را به یک پوشه خالی عوض کن
        pdf_report._fonts_registered = False
        empty_dir = Path(self.tmp.name) / "no-fonts"
        empty_dir.mkdir()
        spec = {"entity": "equipment", "filters": []}
        with patch.object(pdf_report, "_FONTS_DIR", empty_dir):
            with TestClient(api_module.app) as client:
                resp = client.post("/api/reports/pdf", json=spec)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("download_fonts.py", resp.json()["detail"])
        # کش را به حالت اول برگردان تا تست‌های دیگر فونت را دوباره ثبت کنند
        pdf_report._fonts_registered = False


if __name__ == "__main__":
    unittest.main()
