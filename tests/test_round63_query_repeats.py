"""راوند ۶۳ — حذف کوئری‌های تکراری یک دور چت (وحید ۲۰۲۶-۱۲-۱۴).

پیام «حکم کار WO-… رو نشونم بده» روی دیتابیس واقعی ۱۷۱ خط لاگ و
۶۲ کوئری get_vehicle زد و تاریخچه کامل خودرو بی‌دلیل خوانده شد.
حالا: حل پلاک و مرحله یک بار در هر دور، اسکن تاریخچه فقط آخرین راه،
بلوک تاریخچه برای پیام نشان‌دادن رکورد مشخص نمی‌آید و دور
فقط‌خواندنی refresh کانتکس ندارد.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import (chat, query_log, session_memory, store,
                         tool_select, vehicle_context, workflow)
from maintenance.chat import SYSTEM_PROMPT, chat_one_turn

PLATE = "12ن321-91"


def _fake_message(content=None, tool_calls=None):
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
                for c in tool_calls]
        return data

    message.model_dump = model_dump
    return message


def _fake_call(name, arguments, call_id="call-1"):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(
            arguments, ensure_ascii=False)))


def _fake_response(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class Round63Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle(PLATE, "سمند LX", "سواری", unit="یگان کرمانشاه")
        self.ev = workflow.register_evaluation_step(PLATE)["tracking"]
        workflow.register_fault_step(
            self.ev, "گیربکس خراب است", severity="غیر عملیاتی", impact=55)
        req = store.add_repair_request(self.ev)
        workflow.approve_request_step(req["tracking"])
        garage = store.add_garage("شهید همت")
        self.wo = store.add_work_order(
            req["tracking"], garage_id=garage["tracking"])["tracking"]
        vehicle_context.refresh_vehicle_context(PLATE)

    def tearDown(self):
        self.tmp.cleanup()

    def _memory(self):
        recent = []
        for _ in range(6):
            recent.append({"role": "user",
                           "content": f"وضعیت پلاک {PLATE} و حکم کار {self.wo} چیه؟"})
            recent.append({"role": "assistant",
                           "content": f"حکم کار {self.wo} برای پلاک {PLATE} باز است."})
        return {"summary": f"بحث درباره پلاک {PLATE} و {self.wo}",
                "recent": recent, "active_plate": PLATE}

    def test_show_work_order_turn_query_count(self):
        """دور «نشان بده»: چند کوئری، بدون تاریخچه کامل و بدون نوشتن."""
        memory = self._memory()
        user_text = f"حکم کار {self.wo} رو نشونم بده"
        entries = []
        orig_record = query_log.record

        def counting_record(*args, **kwargs):
            entry = orig_record(*args, **kwargs)
            entries.append(entry)
            return entry

        with patch.object(query_log, "record", counting_record):
            turn_cache: dict = {}
            plate = tool_select.resolve_plate_from_memory(
                memory, user_text, cache=turn_cache)
            prompt = vehicle_context.system_prompt_for_plate(
                SYSTEM_PROMPT, plate, user_text=user_text)
            messages, _ = session_memory.build_context(prompt, memory, user_text)
            with patch.object(chat, "ask") as mock_ask:
                mock_ask.side_effect = [
                    _fake_response(_fake_message(tool_calls=[
                        _fake_call("search_work_order", {"query": self.wo})])),
                    _fake_response(_fake_message(content="این حکم کار است.")),
                ]
                result = chat_one_turn(
                    messages, active_plate=memory["active_plate"],
                    turn_cache=turn_cache, resolved_plate=plate)

        self.assertIn(self.wo, result["reply"])
        self.assertNotIn(vehicle_context.HISTORY_HEADER, prompt)
        self.assertIn(vehicle_context.BLOCK_HEADER, prompt)
        history_queries = [e for e in entries
                           if "vehicle_history" in (e.get("source") or "")]
        self.assertEqual(history_queries, [])
        writes = [e for e in entries if e.get("kind") == "write"]
        self.assertEqual(writes, [])
        # قبل از راوند ۶۳ همین سناریو ۱۶۷ کوئری بود (۷۴ تا get_vehicle).
        self.assertLessEqual(len(entries), 30)
        get_vehicle = [e for e in entries
                       if "get_vehicle" in (e.get("source") or "")]
        self.assertLessEqual(len(get_vehicle), 14)

    def test_history_block_rule(self):
        wants = vehicle_context.wants_history_block
        self.assertFalse(wants(f"حکم کار {self.wo} رو نشونم بده"))
        self.assertFalse(wants(f"درخواست REQ-001 را جستجو کن"))
        # پیام ثبت/روال تاریخچه کامل را می‌گیرد.
        self.assertTrue(wants(f"برای {self.wo} تعمیرکار اضافه کن"))
        self.assertTrue(wants("ارزیابی ثبت کن"))
        self.assertTrue(wants(f"وضعیت {self.wo} چیه؟"))

    def test_resolve_cache_never_requeries_same_candidate(self):
        cache: dict = {}
        messages = [{"role": "user", "content": "پلاک 999999 را نشان بده"},
                    {"role": "user", "content": f"حکم کار {self.wo} رو نشونم بده"}]
        entries = []
        orig_record = query_log.record

        def counting_record(*args, **kwargs):
            entry = orig_record(*args, **kwargs)
            entries.append(entry)
            return entry

        with patch.object(query_log, "record", counting_record):
            first = tool_select.resolve_plate(messages, PLATE, cache=cache)
            count_first = len(entries)
            second = tool_select.resolve_plate(messages, PLATE, cache=cache)
        self.assertEqual(first, PLATE)
        self.assertEqual(second, PLATE)
        self.assertEqual(len(entries), count_first)

    def test_mutation_turn_still_refreshes_context(self):
        """دور تغییردهنده مثل قبل کانتکس را به‌روز می‌کند."""
        before = vehicle_context.load_vehicle_context(PLATE)
        messages = [{"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user",
                     "content": f"به حکم کار {self.wo} قطعه اضافه کن"}]
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("add_part_to_work_order", {
                        "work_order_id": self.wo, "part_name": "فیلتر روغن",
                        "quantity": 1, "unit_price": 5000})])),
                _fake_response(_fake_message(content="اضافه شد.")),
            ]
            result = chat_one_turn(messages, active_plate=PLATE)
        self.assertIn("قطعه اضافه شد", result["reply"])
        after = vehicle_context.load_vehicle_context(PLATE)
        self.assertNotEqual(after["updated_at"], before["updated_at"])


if __name__ == "__main__":
    unittest.main()
