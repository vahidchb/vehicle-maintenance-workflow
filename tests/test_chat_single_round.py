"""تست‌های زنجیره‌ای شدن چت (راوند ۴۸) — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

فراخوانی به مدل (ask) با unittest.mock جایگزین می‌شود، پس هیچ
فراخوانی واقعی به LLM نمی‌شود و دیتابیس واقعی هم دست نمی‌خورد
(هر تست یک دیتابیس موقت تازه می‌سازد).

قانون تازه (به‌جای تک‌مرحله‌ای «فقط یبار بره»): در هر پیام کاربر تا
«سه دور» به مدل می‌رویم؛ هر دور حداکثر یک قدم از روال (چند خرابی یک
ارزیابی در یک دور، یک قدم است)؛ قدم باید قدم بعدی روال باشد، وگرنه رد
می‌شود و قدم بعدی گفته می‌شود؛ قدم چهارم را کاربر با «ادامه بده»
می‌گوید. گزارش تک‌مرحله‌ای می‌ماند. نام فایل قدیمی مانده تا مسیر
push عوض نشود؛ قانون داخلش عوض شده است.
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


def _text_response(text="انجام شد."):
    """جواب متنی مدل که حلقه زنجیره را می‌بندد."""
    return _fake_response(_fake_message(content=text))


class ChainRoundsTest(unittest.TestCase):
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
            result = chat_one_turn(self._messages("یک سوال دارم"))
        self.assertEqual(mock_ask.call_count, 1)
        self.assertEqual(result["reply"], "سلام! چطور کمک کنم؟")

    def test_tool_call_runs_and_model_is_asked_again(self):
        """یک ابزار: اجرا می‌شود و مدل برای قدم بعدی دوباره صدا می‌شود."""
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_equipment", {
                        "plate": "123", "name": "سمند LX",
                        "kind": "سواری", "unit": "یگان اصفهان",
                    }),
                ])),
                _text_response("تجهیز ثبت شد."),
            ]
            result = chat_one_turn(self._messages("سمند پلاک 123 را ثبت کن"))
        self.assertEqual(mock_ask.call_count, 2)
        self.assertIn("EQ-", result["reply"])
        self.assertIsNotNone(store.get_vehicle("123"))

    def test_parallel_tool_calls_all_run_in_one_round(self):
        """چند ابزار مستقل در یک دور: همه اجرا می‌شوند، بعد مدل دوباره صدا می‌شود."""
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_equipment", {
                        "plate": "123", "name": "سمند LX",
                        "kind": "سواری", "unit": "یگان اصفهان",
                    }, call_id="call-1"),
                    _fake_call("search_vehicle", {"plate": "123"}, call_id="call-2"),
                ])),
                _text_response("ثبت و نمایش داده شد."),
            ]
            result = chat_one_turn(self._messages("سمند 123 را ثبت کن و نشان بده"))
        self.assertEqual(mock_ask.call_count, 2)
        self.assertIsNotNone(store.get_vehicle("123"))
        # جواب، نتایج هر دو ابزار را در بر می‌گیرد.
        self.assertIn("123", result["reply"])
        self.assertIn("تجهیز", result["reply"])

    def test_multiple_fault_calls_create_one_confirmation_with_all_faults(self):
        """چند خرابی یک ارزیابی در یک تاییدیه واحد جمع می‌شوند."""
        store.add_vehicle("123", "سمند LX", "سواری", unit="یگان اصفهان")
        evaluation = store.add_evaluation("123", "موتور", "ارزیابی موتور")
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_fault", {
                        "evaluation_id": evaluation["tracking"],
                        "description": "نشتی روغن", "subsystem": "موتور",
                        "severity": "عملیاتی مشروط", "impact": 20,
                    }, call_id="fault-1"),
                    _fake_call("register_fault", {
                        "evaluation_id": evaluation["tracking"],
                        "description": "صدای غیرعادی موتور", "subsystem": "موتور",
                        "severity": "عملیاتی مشروط", "impact": 20,
                    }, call_id="fault-2"),
                ])),
                _text_response("خرابی‌ها ثبت شدند."),
            ]
            result = chat_one_turn(self._messages("برای پلاک 123 این دو خرابی را ثبت کن"))
        self.assertEqual(mock_ask.call_count, 2)
        self.assertEqual(len(store.list_faults()), 2)
        self.assertIsNotNone(result["pending_confirmation"])
        self.assertEqual(len(result["pending_confirmation"]["faults"]), 2)

    def test_backend_rejects_tool_not_selected_for_current_stage(self):
        """مدل نمی‌تواند ابزار خارج از زیرمجموعه مجاز را با دور زدن انتخاب پویا اجرا کند."""
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("approve_request", {"request_id": "REQ-001"}),
                ])),
                _text_response("باشه."),
            ]
            result = chat_one_turn(self._messages("سلام، درخواست را تایید کن"))
        self.assertIn("رد شد", result["reply"])
        self.assertEqual(store.list_requests(), [])

    def test_kill_switch_does_not_disable_backend_stage_guard(self):
        """TOOL_SELECTION=off فقط نمایش همه ابزارهاست، نه مجوز اجرای همه آن‌ها."""
        with patch.object(chat.config, "TOOL_SELECTION", "off"), \
             patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("approve_request", {"request_id": "REQ-001"}),
                ])),
                _text_response("باشه."),
            ]
            result = chat_one_turn(self._messages("درخواست را تایید کن"))
        self.assertIn("رد شد", result["reply"])
        self.assertEqual(store.list_requests(), [])

    def test_backend_allows_only_one_mutation_per_ask(self):
        """دو عملیات تغییردهنده متفاوت در یک دور اجرا نمی‌شوند."""
        store.add_vehicle("123", "سمند LX", "سواری", unit="یگان اصفهان")
        evaluation = store.add_evaluation("123", "موتور", "ارزیابی موتور")
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_fault", {
                        "evaluation_id": evaluation["tracking"],
                        "description": "نشتی روغن", "subsystem": "موتور",
                        "severity": "عملیاتی مشروط", "impact": 20,
                    }, call_id="fault-1"),
                    _fake_call("register_evaluation", {
                        "plate": "123", "subsystem": "چرخ", "summary": "ارزیابی دوم",
                    }, call_id="evaluation-2"),
                ])),
                _text_response("فقط خرابی ثبت شد."),
            ]
            result = chat_one_turn(self._messages("برای پلاک 123 دو کار انجام بده"))
        self.assertEqual(len(store.list_faults()), 1)
        self.assertEqual(len(store.list_evaluations()), 1)
        self.assertIn("بیش از یک عملیات", result["reply"])

    def test_chain_continues_to_next_step_in_same_turn(self):
        """زنجیره چندقدمی در یک پیام جلو می‌رود: ارزیابی، بعد خرابی."""
        store.add_vehicle("123", "سمند LX", "سواری")
        with patch.object(chat, "ask") as mock_ask:
            # دور ۱: ارزیابی؛ دور ۲: خرابی روی همان ارزیابی (تازه EV-001)؛
            # دور ۳: متن — حلقه بسته می‌شود.
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_evaluation", {
                        "plate": "123", "subsystem": "موتور",
                        "summary": "ارزیابی موتور",
                    }),
                ])),
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_fault", {
                        "evaluation_id": "EV-001",
                        "description": "صدای غیرعادی موتور", "subsystem": "موتور",
                        "severity": "عملیاتی مشروط", "impact": 20,
                    }),
                ])),
                _text_response("ارزیابی و خرابی ثبت شدند."),
            ]
            result = chat_one_turn(self._messages(
                "برای سمند 123 ارزیابی موتور ثبت کن و خرابی صدای غیرعادی موتور را ثبت کن"))
        self.assertEqual(mock_ask.call_count, 3)
        self.assertIn("EV-", result["reply"])
        self.assertEqual(len(store.list_faults()), 1)
        self.assertEqual(store.list_faults()[0]["description"], "صدای غیرعادی موتور")
        self.assertIsNotNone(result["pending_confirmation"])


if __name__ == "__main__":
    unittest.main()
