"""تست نگهبان خلاصه‌سازی — اگر مدل در دسترس نباشد، ذخیره نوبت نباید بمیرد.

اجرا:
    python -m unittest discover -s tests -v

فراخوانی به مدل (ask_text) با unittest.mock جایگزین می‌شود، پس هیچ
فراخوانی واقعی به LLM نمی‌شود و دیتابیس واقعی هم دست نمی‌خورد
(هر تست یک دیتابیس موقت تازه می‌سازد).
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import memory, session_memory, store


def _msg(role, content):
    return {"role": role, "content": content}


class SummaryErrorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_summarize_text_falls_back_to_raw_text(self):
        """مدل خطا بدهد: خود متن کوتاه‌شده برمی‌گردد، نه استثنا."""
        with patch.object(memory, "ask_text") as mock_ask:
            mock_ask.side_effect = Exception("Error code: 404")
            result = memory.summarize_text("متن طولانی برای خلاصه")
        self.assertEqual(result, "متن طولانی برای خلاصه")

    def test_save_turn_survives_failed_summary(self):
        """خلاصه‌سازی شکست بخورد: نوبت ذخیره می‌شود و خلاصه قبلی حفظ می‌شود."""
        old_memory = {
            "summary": "خلاصه قدیمی",
            "recent": [_msg("user", f"پیام قدیمی {i}") for i in range(4)],
            "active_plate": "",
        }
        messages = (
            [_msg("system", "پرامپت")]
            + [_msg("user", "خلاصه مکالمه قبلی:\nخلاصه قدیمی")]
            + [_msg("user", f"پیام قدیمی {i}") for i in range(4)]
            + [_msg("user", "پیام تازه ۱"), {"role": "assistant", "content": "جواب تازه"}]
        )
        with patch.object(memory, "ask_text") as mock_ask:
            mock_ask.side_effect = Exception("Error code: 404")
            result = session_memory.save_turn("s1", old_memory, messages, 4)
        self.assertIn("خلاصه قدیمی", result["summary"])
        self.assertEqual(len(result["recent"]), 4)
        # نوبت واقعاً ذخیره شده و با load برمی‌گردد.
        loaded = session_memory.load_session("s1")
        self.assertIn("خلاصه قدیمی", loaded["summary"])


if __name__ == "__main__":
    unittest.main()
