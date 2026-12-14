"""راوند ۶۶ — سرعت چت: خلاصه‌سازی پس‌زمینه + بودجه توکن.

- save_turn جواب را منتظر فراخوانی مدل خلاصه‌ساز نمی‌گذارد؛ پیام‌ها
  فوری ذخیره و overflow در pending می‌نشیند، نخ پس‌زمینه خلاصه را
  می‌رساند (flush_pending_summaries برای تست قطعی).
- پرامپت سیستم و اسکیمای ابزار انتخاب‌شده مرحله حکم کار زیر بودجه‌اند.
"""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import memory, session_memory, store, tool_select
from maintenance.chat import SYSTEM_PROMPT
from maintenance.memory import count_tokens


def _msg(role, content):
    return {"role": role, "content": content}


class AsyncSummaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        session_memory.flush_pending_summaries(timeout=5)
        self.tmp.cleanup()

    def _turn(self):
        old_memory = {
            "summary": "خلاصه قدیمی",
            "recent": [_msg("user", f"پیام قدیمی {i}") for i in range(4)],
            "active_plate": "",
            "pending": [],
        }
        messages = (
            [_msg("system", "پرامپت"),
             _msg("user", "خلاصه مکالمه قبلی:\nخلاصه قدیمی")]
            + [_msg("user", f"پیام قدیمی {i}") for i in range(4)]
            + [_msg("user", "پیام تازه"), _msg("assistant", "جواب تازه")]
        )
        return old_memory, messages

    def test_save_turn_returns_before_summary_and_eventually_saves(self):
        old_memory, messages = self._turn()
        release = threading.Event()

        def slow_ask_text(_messages):
            release.wait(10)
            return "خلاصه تازه"

        with patch.object(memory, "ask_text", side_effect=slow_ask_text):
            result = session_memory.save_turn("s1", old_memory, messages, 4)
            # جواب برگشته ولی خلاصه‌ساز هنوز گیر است: pending ذخیره شده.
            self.assertEqual(result["summary"], "خلاصه قدیمی")
            self.assertTrue(result["pending"])
            loaded = session_memory.load_session("s1")
            self.assertEqual(loaded["summary"], "خلاصه قدیمی")
            self.assertTrue(loaded["pending"])
            self.assertEqual(len(loaded["recent"]), 4)
            release.set()
            self.assertTrue(session_memory.flush_pending_summaries(timeout=10))
        loaded = session_memory.load_session("s1")
        self.assertEqual(loaded["summary"], "خلاصه تازه")
        self.assertEqual(loaded["pending"], [])

    def test_pending_raw_in_context_until_summarized(self):
        mem = {"summary": "خلاصه", "recent": [_msg("user", "آخرین")],
               "active_plate": "",
               "pending": [_msg("user", "حرف منتظر خلاصه")]}
        messages, _ = session_memory.build_context("PROMPT", mem, "سلام")
        joined = "\n".join(m["content"] for m in messages)
        self.assertIn("حرف منتظر خلاصه", joined)

    def test_sync_mode_keeps_old_behavior(self):
        old_memory, messages = self._turn()
        with patch.object(memory, "ask_text", return_value="خلاصه همزمان"):
            result = session_memory.save_turn(
                "s2", old_memory, messages, 4, summarize_async=False)
        self.assertEqual(result["summary"], "خلاصه همزمان")
        self.assertEqual(result["pending"], [])


class TokenBudgetTest(unittest.TestCase):
    def test_prompt_budget(self):
        # قبل راوند ۶۶: ۴٬۹۸۳ توکن.
        self.assertLess(count_tokens(SYSTEM_PROMPT), 4300)

    def test_work_order_parts_selection_budget(self):
        # قبل: ۲۳ ابزار، ۷٬۳۳۸ توکن. حالا ابزار راه‌اندازی و تغییر
        # یگان/پلاک فقط با سرنخ می‌آیند.
        sel = tool_select.select_tools(
            [_msg("user", "قطعات ثبت کن: فیلتر روغن 1 عدد به مبلغ 250 هزار تومن")],
            "12ن321-91", stage_key="work_order", has_open=True,
            resolved_plate="12ن321-91", vehicle_known=True)
        names = tool_select.tool_names(sel)
        self.assertIn("add_part_to_work_order", names)
        self.assertNotIn("register_personnel", names)
        self.assertLess(count_tokens(json.dumps(sel, ensure_ascii=False)), 4500)

    def test_setup_hint_still_brings_personnel(self):
        sel = tool_select.select_tools(
            [_msg("user", "پرسنل جدید ثبت کن و تعمیرکار حکم کارش کن")],
            "12ن321-91", stage_key="work_order", has_open=True,
            resolved_plate="12ن321-91", vehicle_known=True)
        self.assertIn("register_personnel", tool_select.tool_names(sel))


if __name__ == "__main__":
    unittest.main()
