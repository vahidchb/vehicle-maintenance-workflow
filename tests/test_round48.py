"""تست‌های راوند ۴۸ — چسبندگی پلاک + قدم‌های زنجیره‌ای (تا سه قدم در هر پیام).

اجرا:
    python -m unittest discover -s tests -v

فراخوانی به مدل (ask) با unittest.mock جایگزین می‌شود، پس هیچ
فراخوانی واقعی به LLM نمی‌شود و دیتابیس واقعی هم دست نمی‌خورد
(هر تست یک دیتابیس موقت تازه می‌سازد).

قانون وحید (۲۰۲۶-۱۲-۰۵): موضوع گفتگو همان پلاک است، حتی اگر پلاک را
نگویند؛ پلاک تازه یعنی موضوع تازه. در هر پیام تا سه قدم زنجیره‌ای
به ترتیب روال (تجهیز ← ارزیابی ← خرابی ← درخواست ← حکم کار ←
ارزیابی)؛ قدم نامرتب رد می‌شود؛ قدم چهارم با «ادامه بده». گزارش
تک‌مرحله‌ای می‌ماند.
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

from maintenance import chat, store, tool_select, workflow
from maintenance.chat import SYSTEM_PROMPT, chat_one_turn
from maintenance.tool_select import resolve_plate, resolve_plate_from_memory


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


class Round48Test(unittest.TestCase):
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

    def _seed_vehicle_with_evaluation(self, plate="123"):
        store.add_vehicle(plate, "سمند LX", "سواری", unit="یگان اصفهان")
        return store.add_evaluation(plate, "موتور", "ارزیابی موتور")

    # --- سناریوی دمو: ارزیابی + خرابی در یک پیام ---

    def test_demo_scenario_evaluation_and_fault_in_one_turn(self):
        """دموی وحید: «ارزیابی ثبت کن که خرابی سیلندر داشته باشه» —
        ارزیابی و خرابی هر دو در همان پیام ثبت می‌شوند و تاییدیه می‌آید."""
        store.add_vehicle("123", "سمند LX", "سواری", unit="یگان اصفهان")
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
                        "description": "خرابی سیلندر", "subsystem": "موتور",
                        "severity": "عملیاتی مشروط", "impact": 25,
                    }),
                ])),
                _text_response("ارزیابی و خرابی ثبت شدند؛ پنجره تایید باز شد."),
            ]
            result = chat_one_turn(
                self._messages("ارزیابی ثبت کن که خرابی سیلندر داشته باشه"),
                active_plate="123")
        self.assertEqual(mock_ask.call_count, 3)
        self.assertEqual(len(store.list_evaluations()), 1)
        self.assertEqual(len(store.list_faults()), 1)
        self.assertEqual(store.list_faults()[0]["description"], "خرابی سیلندر")
        self.assertIn("EV-", result["reply"])
        self.assertIn("FLT-", result["reply"])
        self.assertIsNotNone(result["pending_confirmation"])
        self.assertEqual(len(result["pending_confirmation"]["faults"]), 1)

    # --- چسبندگی پلاک ---

    def test_plate_stickiness_fault_without_plate(self):
        """پیام خرابی بدون پلاک، وقتی سشن پلاک دارد: register_fault
        در ابزارهاست و خرابی ثبت می‌شود (باگ اصلی دمو)."""
        evaluation = self._seed_vehicle_with_evaluation("123")
        names = tool_select.tool_names(tool_select.select_tools(
            self._messages("خرابی سیلندر ثبت کن"), "123"))
        self.assertIn("register_fault", names)
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_fault", {
                        "evaluation_id": evaluation["tracking"],
                        "description": "خرابی سیلندر", "subsystem": "موتور",
                        "severity": "عملیاتی مشروط", "impact": 25,
                    }),
                ])),
                _text_response("خرابی ثبت شد."),
            ]
            result = chat_one_turn(
                self._messages("خرابی سیلندر ثبت کن"), active_plate="123")
        self.assertEqual(mock_ask.call_count, 2)
        self.assertEqual(len(store.list_faults()), 1)
        self.assertEqual(store.list_faults()[0]["plate"], "123")
        self.assertIsNotNone(result["pending_confirmation"])

    def test_resolve_plate_latest_message_switches_topic(self):
        """پیام آخر پلاک دیگری بگوید، همان پلاک تازه ملاک است."""
        store.add_vehicle("123", "سمند LX", "سواری", unit="یگان اصفهان")
        store.add_vehicle("456", "پژو پارس", "سواری", unit="یگان کاشان")
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "پلاک 123 را بگو"},
            {"role": "user", "content": "پلاک 456 را بگو"},
        ]
        self.assertEqual(resolve_plate(messages, "123"), "456")

    def test_resolve_plate_sticks_to_session_plate(self):
        """پیام آخر پلاک نگوید، موضوع همان پلاک سشن می‌ماند؛ اگر سشن
        هم پلاک نداشت، آخرین پلاک تاریخچه ملاک است."""
        store.add_vehicle("123", "سمند LX", "سواری", unit="یگان اصفهان")
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "پلاک 123 را بگو"},
            {"role": "user", "content": "خرابی ثبت کن"},
        ]
        self.assertEqual(resolve_plate(messages, "123"), "123")
        self.assertEqual(resolve_plate(messages, None), "123")

    def test_resolve_plate_from_tracking_code(self):
        """شماره رهگیری (EV-001) در پیام، به پلاک همان ارزیابی می‌رسد."""
        self._seed_vehicle_with_evaluation("123")
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "ارزیابی EV-001 را بگو"},
        ]
        self.assertEqual(resolve_plate(messages, None), "123")

    def test_resolve_plate_from_memory(self):
        """حل پلاک از روی حافظه سشن + پیام جدید (مسیر api.py و run_chat)."""
        store.add_vehicle("123", "سمند LX", "سواری", unit="یگان اصفهان")
        memory = {"summary": "", "recent": [
            {"role": "user", "content": "پلاک 123 را ثبت کن"},
            {"role": "assistant", "content": "ثبت شد."},
        ], "active_plate": ""}
        self.assertEqual(
            resolve_plate_from_memory(memory, "خرابی ثبت کن"), "123")
        memory2 = {"summary": "", "recent": [], "active_plate": "123"}
        self.assertEqual(resolve_plate_from_memory(memory2, "سلام"), "123")

    def test_chat_topic_switches_to_latest_plate(self):
        """پیام آخر پلاک ۴۵۶ را بگوید، ابزارهای مرحله پلاک ۱۲۳ (که
        درخواست در انتظار تایید دارد) در دسترس نیستند — تایید رد می‌شود."""
        evaluation = self._seed_vehicle_with_evaluation("123")
        fault = workflow.register_fault_step(
            evaluation["tracking"], "خرابی سیلندر", "موتور")["tracking"]
        pending = workflow.register_repair_request_step(
            evaluation["tracking"], [fault])
        request_id = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)["tracking"]
        store.add_vehicle("456", "پژو پارس", "سواری", unit="یگان کاشان")
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("approve_request", {"request_id": request_id}),
                ])),
                _text_response("باشه."),
            ]
            result = chat_one_turn(
                self._messages("برای پلاک 456 درخواست را تایید کن"),
                active_plate="123")
        self.assertIn("رد شد", result["reply"])
        self.assertEqual(store.get_request(request_id)["status"], "در انتظار تایید")

    # --- سلسله‌مراتب قدم‌ها ---

    def test_hierarchy_violation_fault_before_evaluation_blocked(self):
        """خرابی قبل از ارزیابی: رد می‌شود و قدم بعدی (ارزیابی) گفته می‌شود."""
        store.add_vehicle("123", "سمند LX", "سواری", unit="یگان اصفهان")
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_fault", {
                        "evaluation_id": "EV-001",
                        "description": "خرابی سیلندر", "subsystem": "موتور",
                        "severity": "عملیاتی مشروط", "impact": 25,
                    }),
                ])),
                _text_response("باشه."),
            ]
            result = chat_one_turn(
                self._messages("خرابی سیلندر ثبت کن"), active_plate="123")
        self.assertIn("نوبت نیست", result["reply"])
        self.assertIn("ثبت ارزیابی", result["reply"])
        self.assertEqual(store.list_faults(), [])

    def test_three_step_cap_fourth_step_asks_to_continue(self):
        """درخواست چهارقدمی: سه قدم انجام می‌شود و قدم چهارم با
        «ادامه بده» خواسته می‌شود؛ درخواستی ساخته نمی‌شود."""
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_equipment", {
                        "plate": "789", "name": "سمند LX",
                        "kind": "سواری", "unit": "یگان اصفهان",
                    }),
                ])),
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_evaluation", {
                        "plate": "789", "subsystem": "موتور",
                        "summary": "ارزیابی موتور",
                    }),
                ])),
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("register_fault", {
                        "evaluation_id": "EV-001",
                        "description": "خرابی سیلندر", "subsystem": "موتور",
                        "severity": "عملیاتی مشروط", "impact": 25,
                    }),
                ])),
            ]
            result = chat_one_turn(self._messages(
                "سمند پلاک 789 را ثبت کن و ارزیابی و خرابی و درخواستش را هم انجام بده"))
        self.assertEqual(mock_ask.call_count, 3)
        self.assertIsNotNone(store.get_vehicle("789"))
        self.assertEqual(len(store.list_evaluations()), 1)
        self.assertEqual(len(store.list_faults()), 1)
        self.assertEqual(store.list_requests(), [])
        self.assertIn("ادامه بده", result["reply"])

    # --- گزارش تک‌مرحله‌ای می‌ماند ---

    def test_report_ends_turn_single_step(self):
        """گزارش: دور همان‌جا تمام می‌شود؛ مدل دوباره صدا نمی‌شود."""
        store.add_vehicle("123", "سمند LX", "سواری", unit="یگان اصفهان")
        with patch.object(chat, "ask") as mock_ask:
            # فقط یک جواب جعلی: اگر حلقه دور دوم می‌زد، StopIteration
            # می‌خورد و تست خطا می‌داد.
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("build_report", {"entity": "equipment", "filters": []}),
                ])),
            ]
            result = chat_one_turn(self._messages("لیست تجهیزات را بده"))
        self.assertEqual(mock_ask.call_count, 1)
        self.assertIsNotNone(result["report"])
        self.assertEqual(result["report"]["entity"], "equipment")
        self.assertEqual(result["report"]["total"], 1)


if __name__ == "__main__":
    unittest.main()
