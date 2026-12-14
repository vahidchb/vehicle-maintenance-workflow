"""تست تاریخچه کامل پلاک در کانتکس چت (راوند ۲۵).

بلاک تاریخچه بعد از بلاک خلاصه vehicle_context به system prompt اضافه
می‌شود — فقط برای همان پلاک فعالی که بلاک خلاصه برایش ساخته شده.
هر رکورد یک خط با فیلدهای کلیدی فقط (بدون extra_data)؛ اگر ردیف‌ها
یا توکن‌ها از سقف رد شدند، قدیمی‌ترین‌ها حذف می‌شوند و آخر بلوک
گفته می‌شود چند ردیف قدیمی‌تر نمایش داده نشد.

اجرا:
    python -m unittest discover -s tests -v
"""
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
from maintenance import config, db, store, vehicle_context
from maintenance.seed import seed_demo_data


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


class PlateHistoryBlockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        seed_demo_data()
        vehicle_context.refresh_vehicle_context("123")

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_block_has_history_trackings(self):
        """بلوک تاریخچه سمند، رهگیری ارزیابی و خرابی همان پلاک را دارد."""
        block = vehicle_context.build_plate_history_block("123")
        self.assertIn("تاریخچه کامل پلاک 123", block)
        self.assertIn("EV-001", block)
        self.assertIn("FLT-001", block)
        self.assertIn("ارزیابی‌ها:", block)
        self.assertIn("خرابی‌ها:", block)
        self.assertNotIn("extra_data", block)

    def test_02_unknown_plate_is_empty(self):
        """پلاک ناشناس هیچ بلاک تاریخچه‌ای ندارد."""
        self.assertEqual(vehicle_context.build_plate_history_block("XX-UNKNOWN"), "")

    def test_03_row_cap_keeps_newest_and_notes(self):
        """با سقف ردیف، جدیدترین‌ها می‌مانند و خط بریدگی می‌آید."""
        with db.connect() as conn:
            for i in range(3):
                conn.execute(
                    "INSERT INTO evaluations (tracking, equipment_id, subsystem, summary)"
                    " VALUES (?, (SELECT tracking FROM equipment WHERE plate='123'), 'موتور', 'ارزیابی تازه')",
                    (f"EV-T{i}",))
            conn.commit()
        block = vehicle_context.build_plate_history_block("123", max_rows=5)
        self.assertIn("EV-T2", block)
        # خط ارزیابی EV-001 حذف شده (اگرچه FLT-001 هنوز به آن ارجاع می‌دهد)
        self.assertNotIn("- EV-001 |", block)
        self.assertIn("نمایش داده نشد", block)

    def test_04_token_cap_truncates(self):
        """با سقف توکن خیلی کوچک، خط بریدگی می‌آید و بلوک زیر سقف می‌ماند."""
        from maintenance.memory import count_tokens
        block = vehicle_context.build_plate_history_block("123", max_tokens=100)
        self.assertIn("نمایش داده نشد", block)
        self.assertLessEqual(count_tokens(block), 100)

    def test_05_system_prompt_orders_summary_before_history(self):
        """در پرامپت، بلاک خلاصه اول و تاریخچه بعدش می‌آید."""
        prompt = vehicle_context.system_prompt_for_plate("PROMPT", "123")
        self.assertIn("[اطلاعات خودروی فعال]", prompt)
        self.assertIn("[تاریخچه کامل خودروی فعال]", prompt)
        self.assertLess(prompt.index("[اطلاعات خودروی فعال]"),
                        prompt.index("[تاریخچه کامل خودروی فعال]"))

    def test_06_system_prompt_without_plate_is_unchanged(self):
        """بدون پلاک فعال، پرامپت سراسری هیچ بلاکی نمی‌گیرد."""
        self.assertEqual(vehicle_context.system_prompt_for_plate("PROMPT", None), "PROMPT")
        self.assertEqual(vehicle_context.system_prompt_for_plate("PROMPT", ""), "PROMPT")


class PlateHistoryChatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def _chat_with_fake_ask(self, message_text, session_id="s1"):
        """یک پیام به /api/chat بفرست و پیام‌های رسیده به ask را برگردان."""
        captured = {}

        def fake_ask(messages, tools=None, **kwargs):
            captured["messages"] = [dict(m) for m in messages]
            return _fake_response(_fake_message(content="باشه."))

        seed_demo_data()
        vehicle_context.refresh_vehicle_context("123")
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL", "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", side_effect=fake_ask):
            with TestClient(api_module.app) as client:
                res = client.post("/api/chat", json={
                    "message": message_text, "session_id": session_id})
        self.assertEqual(res.status_code, 200)
        system = next(m for m in captured["messages"] if m["role"] == "system")
        return system["content"]

    def test_07_chat_with_active_plate_has_history(self):
        """پیام درباره پلاک ۱۲۳: system prompt تاریخچه همان پلاک را دارد."""
        system = self._chat_with_fake_ask("پلاک 123 چه وضعی دارد؟")
        self.assertIn("[تاریخچه کامل خودروی فعال]", system)
        self.assertIn("FLT-001", system)
        self.assertIn("EV-001", system)

    def test_08_chat_without_plate_has_no_history(self):
        """پیام بدون پلاک: system prompt هیچ بلاک تاریخچه‌ای ندارد."""
        system = self._chat_with_fake_ask("یک سوال دارم")
        self.assertNotIn("[تاریخچه کامل خودروی فعال]", system)
