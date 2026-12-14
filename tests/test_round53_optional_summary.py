"""راوند ۵۳ — «ارزیابی ثبت کن» کافی است (وحید ۲۰۲۶-۱۲-۱۴).

خلاصه، توضیح، زیرمجموعه و تاریخ ارزیابی همه اختیاری‌اند؛ چت‌بات نباید
برای خلاصه بپرسد و تاریخ پیش‌فرض امروز است.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import store, workflow  # noqa: E402
from maintenance.dates import today_shamsi  # noqa: E402
from maintenance.tools import TOOLS  # noqa: E402


class Round53OptionalSummaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle("45ن445-42", "سمند LX", "سواری", unit="یگان کرمانشاه")

    def tearDown(self):
        self.tmp.cleanup()

    def test_evaluation_without_summary_registers_with_today(self):
        result = workflow.register_evaluation_step("45ن445-42")
        self.assertTrue(result["ok"], result["message"])
        record = store.get_evaluation(result["tracking"])
        self.assertEqual(record["summary"], "ارزیابی")
        self.assertEqual(record["date"], today_shamsi())

    def test_tool_schema_summary_not_required(self):
        tool = next(t for t in TOOLS
                    if t["function"]["name"] == "register_evaluation")
        self.assertEqual(tool["function"]["parameters"]["required"], ["plate"])


if __name__ == "__main__":
    unittest.main()
