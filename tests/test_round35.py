"""تست‌های راوند ۳۵ — دکمه دانلود گزارش همیشه در دسترس است.

باگ وحید (۲۰۲۶-۱۲-۰۲): «دکمه دانلود گزارش بعد از مدتی حذف میشه؟ 4 دقیقه
بعد اومدم سراغ چت تا ببینم گزارشو ... نوشته بود از دکمه زیر استفاده کن
ولی دکمه ای نبود».

مکانیزم (تاییدشده با کد + دور ساختگی):
- دکمه هیچ‌وقت «حذف» نمی‌شود — هیچ مکانیزم حذفی نیست: فرانت‌اند دکمه را
  فقط زیر پیامی نشان می‌دهد که `msg.report` دارد؛ `msg.report` یک‌بار موقع
  ساخت پیام از `res.report` می‌آید و هیچ‌چیز آن را پاک نمی‌کند.
- اما `report_spec` در بک‌اند فقط وقتی به جواب می‌چسبد که همین دور ابزار
  build_report/run_report موفق اجرا شده باشد (chat.py). در یک دور متنی
  (مدل بدون ابزار جواب می‌دهد — مثلا پیگیری «گزارشش کن» که مدل فقط به
  پیام قبلی ارجاع می‌دهد)، `report` برابر None است؛ پس زیر پیام تازه
  دکمه‌ای نیست، حتی اگر متن همان پیام از «دکمه زیر» حرف بزند.
- متن برچسب راوند ۳۳ («تجهیزها — 63,000 ردیف») اصلا از دکمه حرف نمی‌زند؛
  متن reports.py («از دکمه «دانلود PDF گزارش» لیست کامل را دانلود کن»)
  فقط روی مسیر run_report بی‌قید می‌آید که راوند ۳۳ آن را به build_report
  سپرده است — پس در کد فعلی از لایه ابزار دسترس‌ناپذیر است و دکمه همان‌جا
  هست. تنها تولیدکننده زنده «متن بدون دکمه»، خودِ مدل در یک دور متنی است.

رفع (راوند ۳۵): پرامپت — «گزارشش کن» یعنی دوباره build_report؛ نام بردن
دکمه فقط وقتی همین دور ابزار گزارش زده شده؛ وگرنه ارجاع به دکمه سربرگ
«دانلود آخرین گزارش». فرانت‌اند — دکمه همیشگی در سربرگ چت (اصلی و سرچ
مقاله جدا) که آخرین گزارش همین چت را دانلود می‌کند.

راوند ۴۳ (به خواست وحید — دکمه‌های سربرگ «خوب نیس»): دکمه سربرگ حذف
شد و پرامپت دیگر به آن ارجاع نمی‌دهد — «گزارشش کن» حالا تنها مسیر
گرفتن دوباره گزارش است (ابزار دوباره می‌زند) و نگهبان متنی راوند ۳۸
تنها چیزی است که جلوی وعده دکمه نبوده را می‌گیرد.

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
from maintenance import config, db, report_builder, reports, store, tools
from maintenance.chat import SYSTEM_PROMPT
from maintenance.memory import count_messages_tokens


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


def _seed_many_faults(conn, count: int) -> None:
    """یک خودرو با count خرابی غیر عملیاتی."""
    conn.execute(
        "INSERT OR IGNORE INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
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


def _seed_evaluations_mixed(conn) -> None:
    """ارزیابی‌ها برای مورد کند وحید: ۳ تا عملیاتی مشروط بالای ۷۰٪.

    ۲ تای دیگر فیلتر را نمی‌گیرند (یکی آمادگی ۶۰، یکی دسته «عملیاتی»).
    """
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    conn.execute(
        "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
        " VALUES ('EQ-1', '123', 'سمند LX', 'سواری', '01')")
    rows = [
        ("EV-1", "1405/09/01", 80, "عملیاتی مشروط"),
        ("EV-2", "1405/09/02", 75, "عملیاتی مشروط"),
        ("EV-3", "1405/09/03", 71, "عملیاتی مشروط"),
        ("EV-4", "1405/09/04", 60, "عملیاتی مشروط"),
        ("EV-5", "1405/09/05", 90, "عملیاتی"),
    ]
    for tracking, date, readiness, status in rows:
        conn.execute(
            "INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
            " VALUES (?, (SELECT tracking FROM equipment WHERE plate='123'), ?, ?, ?, '')",
            (tracking, date, readiness, status))


class Round35Test(unittest.TestCase):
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

    # (الف) پیگیری «گزارشش کن» دوباره build_report می‌زند و spec دارد
    def test_a_followup_report_request_calls_build_report_again(self):
        """دور دوم «گزارشش کن»: build_report دوباره اجرا می‌شود و جواب spec دارد."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        fake1 = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "equipment"})]))
        fake2 = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "equipment"}, call_id="call-2")]))
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL", "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", side_effect=[fake1, fake2]):
            with TestClient(api_module.app) as client:
                r1 = self._post(client, "لیست تجهیزات را بده")
                self.assertEqual(r1.status_code, 200)
                self.assertIsNotNone(r1.json()["report"])
                sid = r1.json()["session_id"]
                r2 = self._post(client, "گزارشش کن", session_id=sid)
        self.assertEqual(r2.status_code, 200)
        body = r2.json()
        self.assertEqual(body["reply"], "تجهیزها — 60 ردیف")
        self.assertEqual(body["report"]["entity"], "equipment")
        self.assertEqual(body["report"]["total"], 60)

    # (ب) دور متنی: جواب report=None دارد — مکانیزم باگ
    def test_b1_text_only_followup_has_no_spec(self):
        """بازتولید مکانیزم باگ — راوند ۳۸: دور متنی که از دکمه حرف
        می‌زند، spec ندارد و جمله‌اش با جمله درست عوض می‌شود.
        سشن تازه است (spec ذخیره‌شده‌ای نیست) پس نگهبان متنی راوند ۳۸
        وارد می‌شود. راوند ۴۳: دیگر spec ذخیره‌شده‌ای هم در کار نیست —
        چسباندن دوباره حذف شد و دکمه سربرگ هم نیست؛ تنها راه گرفتن
        دوباره گزارش، «گزارشش کن» با ابزار است (تست الف)."""
        fake = _fake_response(_fake_message(
            content="از دکمه «دانلود PDF گزارش» زیر این پیام استفاده کن."))
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL", "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", return_value=fake):
            with TestClient(api_module.app) as client:
                resp = self._post(client, "گزارشش کن")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        # راوند ۳۸: مدل دیگر نمی‌تواند دکمه‌ای را وعده بدهد که نیست —
        # جمله با جمله درست عوض می‌شود.
        self.assertEqual(
            body["reply"], "برای دانلود، اول گزارش را با فیلترش دوباره بخواه.")
        # زیر همین پیام دکمه‌ای نیست — فرانت‌اند فقط وقتی دکمه می‌گذارد
        # که report غیر None باشد؛ راوند ۴۳: دکمه سربرگ هم حذف شده،
        # پس تنها راه گرفتن دوباره گزارش، «گزارشش کن» با ابزار است.
        self.assertIsNone(body["report"])

    def test_b2_prompt_forbids_button_mention_without_tool_call(self):
        """پرامپت: «گزارشش کن» یعنی دوباره ابزار گزارش؛ نام بردن دکمه فقط با ابزار این دور.
        راوند ۴۳: پرامپت دیگر به دکمه سربرگ ارجاع نمی‌دهد — دکمه‌ای نیست."""
        norm = " ".join(SYSTEM_PROMPT.split())
        self.assertIn("دوباره build_report", norm)
        self.assertIn("فقط به پیام قبلی ارجاع نده", norm)
        self.assertIn("همین دور ابزار گزارش را صدا زده‌ای", norm)
        self.assertIn("دکمه‌ای نیست", norm)
        self.assertNotIn("دانلود آخرین گزارش", norm)
        self.assertNotIn("سربرگ چت", norm)

    # (ج) دکمه زیر پیام سر جایش است — مورد واقعی وحید (فیلتردار)
    def test_c_filtered_report_turn_attaches_spec(self):
        """گزارش فیلتردار (عملیاتی مشروط بالای ۷۰٪): spec با total واقعی می‌چسبد."""
        with db.connect() as conn:
            _seed_evaluations_mixed(conn)
        fake = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {
                "entity": "evaluations",
                "filters": [
                    {"field": "status", "op": "eq", "value": "عملیاتی مشروط"},
                    {"field": "readiness", "op": "gt", "value": 70},
                ]})]))
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL", "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", return_value=fake):
            with TestClient(api_module.app) as client:
                resp = self._post(
                    client,
                    "لیست تجهیزات ارزیابی شده عملیاتی مشروط و درصد ارزیابی بالاتر از 70 درصد رو بده")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["report"]["entity"], "evaluations")
        self.assertEqual(body["report"]["total"], 3)
        self.assertIn("3 ردیف", body["reply"])
        self.assertNotIn("دکمه", body["reply"])

    # (د) تایید منشأ متن «از دکمه...»: برچسب راوند ۳۳ آن را ندارد؛
    # متن reports.py فقط در مسیر خاموش (بدون delegation) می‌آید.
    def test_d_button_mention_only_in_dormant_text(self):
        """run_report بی‌قید به build_report می‌رود (برچسب بدون «دکمه» + spec)."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
            _seed_many_faults(conn, 60)
        tools.clear_build_report_entries()
        text1 = tools.run_report("equipment_readiness")
        self.assertNotIn("دکمه", text1)
        self.assertEqual(len(tools.last_build_report_entries()), 1)
        tools.clear_build_report_entries()
        text2 = tools.run_report("faults_by_vehicle")
        self.assertNotIn("دکمه", text2)
        self.assertEqual(len(tools.last_build_report_entries()), 1)
        # متن خام reports.format_result هنوز از دکمه حرف می‌زند — ولی از
        # لایه ابزار دسترس‌ناپذیر است (هر دو مسیر بالا delegate می‌شوند).
        raw = reports.format_result({
            "ok": True, "title": "آمادگی فعلی تجهیزات",
            "rows": [{"x": 1}] * 50, "total": 60000,
            "truncated": True, "summary_when_truncated": True})
        self.assertIn("دکمه «دانلود PDF گزارش»", raw)

    # (هـ) پرامپت هنوز زیر سقف ۵٬۰۰۰ توکن است
    def test_e_prompt_under_bound(self):
        """پرامپت بعد از اضافه شدن قانون راوند ۳۵ هنوز زیر ۵٬۰۰۰ است."""
        tokens = count_messages_tokens(
            [{"role": "system", "content": SYSTEM_PROMPT}])
        self.assertLess(tokens, 5000)


if __name__ == "__main__":
    unittest.main()
