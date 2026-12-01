"""تست نگهبان خطای LLM — اگر تماس با مدل شکست، چت ۵۰۰ نمی‌دهد.

اجرا:
    python -m unittest discover -s tests -v

فراخوانی به مدل (ask) با unittest.mock جایگزین می‌شود، پس هیچ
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

from maintenance import chat, store
from maintenance.chat import SYSTEM_PROMPT, chat_one_turn


class LlmErrorTest(unittest.TestCase):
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

    def test_llm_error_returns_persian_reply(self):
        """خطای مدل (مثلا ۴۰۵): جواب فارسی، بدون تاییدیه، بدون ۵۰۰."""
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = Exception("Error code: 405")
            result = chat_one_turn(self._messages("سلام"))
        self.assertEqual(mock_ask.call_count, 1)
        self.assertIn("هوش مصنوعی", result["reply"])
        self.assertIn("405", result["reply"])
        self.assertIn(".env", result["reply"])
        self.assertIsNone(result["pending_confirmation"])


if __name__ == "__main__":
    unittest.main()
