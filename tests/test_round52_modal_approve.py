"""راوند ۵۲ — سه اصلاح از تست بیزینسی وحید (۲۰۲۶-۱۲-۱۴):

۱. تایید در مودال یعنی هم ثبت درخواست هم تایید آن؛ تایید دوباره لازم
   نیست و قدم بعدی مستقیم حکم کار است.
۲. نتیجه جستجوی داخلی بانک خرابی (ردیف‌های خودروهای دیگر) در جواب
   چت کاربر دیده نمی‌شود.
۳. پیام وضعیت خودرو وضعیت/آمادگی آخرین ارزیابی و آخرین مرحله چرخه
   را دارد تا ویزارد همان چرخه زیر جواب بیاید.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import chat, store, tools, workflow  # noqa: E402
from maintenance.chat import chat_one_turn  # noqa: E402
from tests.test_round48 import _fake_call, _fake_message, _fake_response, _text_response  # noqa: E402


class Round52ModalApprovesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle("45ن445-42", "سمند LX", "سواری", unit="یگان کرمانشاه")
        ev = workflow.register_evaluation_step("45ن445-42", summary="ارزیابی اولیه")
        self.evaluation_id = ev["tracking"]
        fault = workflow.register_fault_step(
            self.evaluation_id, "گیربکس خراب است", severity="غیر عملیاتی", impact=60)
        self.fault_id = fault["tracking"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_modal_confirm_registers_and_approves(self):
        pending = workflow.register_repair_request_step(
            self.evaluation_id, self.fault_id, "تعمیر گیربکس")
        confirmed = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)
        self.assertTrue(confirmed["ok"])
        self.assertIn("ثبت و تایید شد", confirmed["message"])
        self.assertIn("مرحله بعدی: ثبت حکم کار", confirmed["message"])
        request = store.get_request(confirmed["tracking"])
        self.assertEqual(request["status"], "تایید شده")
        # حکم کار بدون تایید دوباره ثبت می‌شود
        order = workflow.register_work_order_step(confirmed["tracking"], "تعمیرگاه مرکزی")
        self.assertTrue(order["ok"], order["message"])
        self.assertEqual(workflow.last_completed_stage("45ن445-42"), 4)

    def test_last_completed_stage_progression(self):
        self.assertEqual(workflow.last_completed_stage("45ن445-42"), 2)
        pending = workflow.register_repair_request_step(
            self.evaluation_id, self.fault_id, "تعمیر گیربکس")
        workflow.confirm_repair_request_step(pending["confirmation_id"], True)
        self.assertEqual(workflow.last_completed_stage("45ن445-42"), 3)

    def test_status_message_has_evaluation_status_and_cycle(self):
        text = tools.search_vehicle("45ن445-42")
        self.assertIn("وضعیت ارزیابی", text)
        self.assertIn("غیر عملیاتی", text)
        self.assertIn("آمادگی:", text)
        self.assertIn("آخرین مرحله چرخه: ثبت خرابی", text)

    def test_fault_bank_search_result_not_in_user_reply(self):
        dump = "- FB-004 | گیربکس خراب است | خودرو: پراید | زیرمجموعه: گیربکس"
        messages = [{"role": "user", "content": "خرابی باتری هم هست"}]
        with patch.object(chat, "ask") as mock_ask, \
                patch.object(chat, "run_tool") as mock_run:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("search_fault_bank", {"query": "باتری"}),
                ])),
                _text_response("بررسی کردم."),
            ]
            mock_run.return_value = dump
            result = chat_one_turn(messages, active_plate="45ن445-42")
        self.assertNotIn("FB-004", result["reply"])
        self.assertNotIn("پراید", result["reply"])
        self.assertIn("بررسی کردم.", result["reply"])


if __name__ == "__main__":
    unittest.main()
