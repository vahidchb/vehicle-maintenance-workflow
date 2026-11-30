"""تست‌های تک‌مرحله‌ای شدن چت — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

فراخوانی به مدل (ask) با unittest.mock جایگزین می‌شود، پس هیچ
فراخوانی واقعی به LLM نمی‌شود و دیتابیس واقعی هم دست نمی‌خورد
(هر تست یک دیتابیس موقت تازه می‌سازد).

قانون: در هر پیام کاربر فقط «یک بار» به مدل می‌رویم. اگر مدل ابزار
خواست، همه ابزارهای همان دور اجرا می‌شوند و نتیجه آخرین ابزار، جواب
نهایی است. کارت چندقدمی در یک پیام تمام نمی‌شود — قدم اول انجام
می‌شود و قدم بعدی را کاربر با «ادامه بده» می‌گوید.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import chat, store
from maintenance.chat import SYSTEM_PROMPT, chat_one_turn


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


class SingleRoundTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def _messages(self, text):
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ]

    def test_text_answer_calls_model_once(self):
        """جواب متنی بدون ابزار: فقط یک فراخوانی مدل."""
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.return_value = _fake_response(
                _fake_message(content="سلام! چطور کمک کنم؟"))
            result = chat_one_turn(self._messages("سلام"))
        self.assertEqual(mock_ask.call_count, 1)
        self.assertEqual(result["reply"], "سلام! چطور کمک کنم؟")

    def test_tool_call_runs_once_and_reply_is_tool_result(self):
        """یک ابزار: فقط یک فراخوانی مدل و جواب = نتیجه ابزار."""
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.return_value = _fake_response(_fake_message(tool_calls=[
                _fake_call("register_equipment", {
                    "plate": "123", "name": "سمند LX",
                    "kind": "سواری", "unit": "یگان اصفهان",
                }),
            ]))
            result = chat_one_turn(self._messages("سمند پلاک 123 را ثبت کن"))
        self.assertEqual(mock_ask.call_count, 1)
        self.assertIn("EQ-", result["reply"])
        self.assertIsNotNone(store.get_vehicle("123"))

    def test_parallel_tool_calls_all_run_in_one_round(self):
        """چند ابزار مستقل در یک دور: همه اجرا می‌شوند، مدل دوباره صدا نمی‌شود."""
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.return_value = _fake_response(_fake_message(tool_calls=[
                _fake_call("register_equipment", {
                    "plate": "123", "name": "سمند LX",
                    "kind": "سواری", "unit": "یگان اصفهان",
                }, call_id="call-1"),
                _fake_call("search_vehicle", {"plate": "123"}, call_id="call-2"),
            ]))
            result = chat_one_turn(self._messages("سمند 123 را ثبت کن و نشان بده"))
        self.assertEqual(mock_ask.call_count, 1)
        self.assertIsNotNone(store.get_vehicle("123"))
        # جواب، نتیجه آخرین ابزار است
        self.assertIn("123", result["reply"])

    def test_multi_step_chain_stops_after_first_step(self):
        """زنجیره چندقدمی در یک پیام تمام نمی‌شود: فقط قدم اول انجام می‌شود."""
        with patch.object(chat, "ask") as mock_ask:
            # مدل فقط ارزیابی را ثبت می‌کند؛ خرابی قدم بعدی است
            mock_ask.return_value = _fake_response(_fake_message(tool_calls=[
                _fake_call("register_evaluation", {
                    "plate": "123", "subsystem": "موتور",
                    "summary": "ارزیابی موتور",
                }),
            ]))
            # تجهیز را اول مستقیم ثبت می‌کنیم تا ارزیابی ممکن شود
            store.add_vehicle("123", "سمند LX", "سواری")
            result = chat_one_turn(self._messages(
                "برای سمند 123 ارزیابی موتور ثبت کن و خرابی صدای غیرعادی موتور را ثبت کن"))
        self.assertEqual(mock_ask.call_count, 1)
        self.assertIn("EV-", result["reply"])
        # خرابی ثبت نشده — قدم بعدی است، در پیام بعد انجام می‌شود
        self.assertEqual(store.list_faults(), [])


if __name__ == "__main__":
    unittest.main()
