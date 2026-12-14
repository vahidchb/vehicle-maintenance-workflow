"""راوند ۵۸ — ابزار حکم کار با شماره رهگیری (وحید ۲۰۲۶-۱۲-۱۴).

«محسن را به WO-… اضافه کن» نباید به پلاک بحث وابسته باشد؛ ثبت قطعه
هم مستقل از کارکرد افراد است.
"""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import store  # noqa: E402
from maintenance.tool_select import select_tools, tool_names  # noqa: E402

import tempfile  # noqa: E402


def names_for(text):
    return tool_names(select_tools(
        [{"role": "user", "content": text}], active_plate=None))


class Round58WorkOrderToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_wo_code_brings_mechanic_and_part_tools(self):
        names = names_for("محسن نقلی را با ۶ ساعت عادی و ۲ ساعت اضافه‌کار به WO-2083854 اضافه کن")
        self.assertIn("add_mechanic_to_work_order", names)
        self.assertIn("add_part_to_work_order", names)

    def test_part_registration_independent_of_mechanic_hours(self):
        names = names_for("یه قطعه به حکم کار اضافه کن")
        self.assertIn("add_part_to_work_order", names)

    def test_req_and_ev_codes_bring_their_stage_tools(self):
        self.assertIn("register_work_order", names_for("برای REQ-001 حکم کار صادر کن"))
        self.assertIn("register_fault", names_for("روی EV-001 خرابی ثبت کن"))


if __name__ == "__main__":
    unittest.main()
