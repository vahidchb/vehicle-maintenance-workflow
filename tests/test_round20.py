"""تست‌های رد درخواست و لغو حکم کار (راوند ۲۰) — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

هر تست یک دیتابیس موقت تازه می‌سازد (set_db_path)، پس دیتابیس واقعی
دست نمی‌خورد و هیچ فراخوانی به مدل (LLM) نمی‌شود — همه‌چیز قطعی است.

قانون راوند ۲۰: درخواست اشتباه را می‌شود رد کرد تا بشود ارزیابی تازه
ثبت کرد — اگر هنوز حکم کار صادر نشده، مستقیم رد می‌شود؛ اگر حکم کار
باز دارد، اول باید حکم کار لغو شود و بعد درخواست رد شود. حکم کار
بسته‌شده را نمی‌شود لغو کرد. رد و لغو چیزی را پاک نمی‌کنند: درخواست
ردشده در تاریخچه می‌ماند و خرابی‌هایش «باز» می‌مانند؛ حکم کار لغوشده
تعمیرکاران و قطعاتش را نگه می‌دارد و درخواستش «تایید شده» می‌ماند.
مرحله خودرو بعد از رد به «ثبت ارزیابی» و بعد از لغو به «تایید درخواست»
برمی‌گردد.
"""
import sys
import tempfile
import unittest
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import reports, store, workflow
from maintenance.tools import TOOLS


class Round20Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    # --- کمک‌ها ---
    def _make_evaluation(self, plate="123", name="سمند LX"):
        workflow.register_equipment_step(plate, name, "سواری", unit="یگان اصفهان")
        return workflow.register_evaluation_step(
            plate, "موتور", "ارزیابی")["tracking"]

    def _make_request(self, ev):
        workflow.register_fault_step(ev, "خرابی سیلندر", "موتور",
                                     severity="عملیاتی مشروط", impact=20)
        pending = workflow.register_repair_request_step(ev)
        self.assertTrue(pending["needs_confirmation"])
        confirmed = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)
        self.assertTrue(confirmed["ok"])
        return confirmed["tracking"]

    def _make_approved_request(self, ev):
        # تایید مودال درخواست را ثبت و تایید می‌کند (راوند ۵۲)
        return self._make_request(ev)

    def _make_work_order(self, req):
        order = workflow.register_work_order_step(req, garage="شهید همت")
        self.assertTrue(order["ok"])
        return order["tracking"]


    def test_fault_cannot_be_inserted_without_evaluation(self):
        """لایه store اجازه خرابی یتیم نمی‌دهد."""
        with self.assertRaises(ValueError):
            store.add_fault("EV-DOES-NOT-EXIST", "خرابی", "موتور")

    def test_negative_work_order_values_are_rejected(self):
        """ساعت منفی، تعداد صفر و قیمت منفی در DB ثبت نمی‌شوند."""
        ev = self._make_evaluation()
        req = self._make_approved_request(ev)
        wo = self._make_work_order(req)
        person = store.add_personnel("علی", "رضایی")
        with self.assertRaises(ValueError):
            store.add_work_order_mechanic(wo, person["code"], -1, 0)
        with self.assertRaises(ValueError):
            store.add_work_order_part(wo, "فیلتر", 0, 100)
        with self.assertRaises(ValueError):
            store.add_work_order_part(wo, "فیلتر", 1, -100)

    # --- رد درخواست ---
    def test_reject_pending_request_frees_faults_and_stage(self):
        """رد درخواست در انتظار تایید: مرحله به ارزیابی برمی‌گردد تا بشود ارزیابی تازه ثبت کرد."""
        ev = self._make_evaluation()
        req = self._make_request(ev)
        fault_id = store.faults_for_evaluation(ev)[0]["tracking"]
        result = workflow.reject_request_step(req, "خرابی اشتباه ثبت شده بود")
        self.assertTrue(result["ok"])
        record = store.get_request(req)
        self.assertEqual(record["status"], "رد شده")
        self.assertEqual(record["extra"].get("reject_reason"),
                         "خرابی اشتباه ثبت شده بود")
        self.assertEqual(workflow.current_stage("123")["stage_key"], "evaluation")
        # انتخاب خودکار همان خرابی ردشده را دوباره وصل نمی‌کند؛
        # راه درست ارزیابی تازه است — ولی با fault_ids صریح می‌شود.
        again = workflow.register_repair_request_step(ev)
        self.assertFalse(again["ok"])
        explicit = workflow.register_repair_request_step(ev, fault_ids=[fault_id])
        self.assertTrue(explicit["ok"])
        self.assertTrue(explicit["needs_confirmation"])

    def test_reject_approved_request_without_work_order(self):
        """درخواست تاییدشده بدون حکم کار مستقیم رد می‌شود."""
        ev = self._make_evaluation()
        req = self._make_approved_request(ev)
        result = workflow.reject_request_step(req)
        self.assertTrue(result["ok"])
        self.assertEqual(store.get_request(req)["status"], "رد شده")

    def test_reject_blocked_by_open_work_order(self):
        """درخواست با حکم کار باز رد نمی‌شود؛ پیام می‌گوید اول حکم کار را لغو کن."""
        ev = self._make_evaluation()
        req = self._make_approved_request(ev)
        wo = self._make_work_order(req)
        result = workflow.reject_request_step(req)
        self.assertFalse(result["ok"])
        self.assertIn(wo, result["message"])
        self.assertIn("لغو", result["message"])
        # راوند ۵۴: با صدور حکم کار درخواست «در حال انجام» است
        self.assertEqual(store.get_request(req)["status"], "در حال انجام")

    def test_reject_twice_fails(self):
        """درخواست ردشده دوباره رد نمی‌شود."""
        ev = self._make_evaluation()
        req = self._make_request(ev)
        self.assertTrue(workflow.reject_request_step(req)["ok"])
        second = workflow.reject_request_step(req)
        self.assertFalse(second["ok"])
        self.assertIn("قبلاً رد شده", second["message"])

    def test_rejected_request_cannot_be_approved(self):
        """درخواست ردشده را نمی‌شود بعداً تایید کرد."""
        ev = self._make_evaluation()
        req = self._make_request(ev)
        workflow.reject_request_step(req)
        result = workflow.approve_request_step(req)
        self.assertFalse(result["ok"])
        self.assertEqual(store.get_request(req)["status"], "رد شده")

    def test_reject_unknown_request_fails(self):
        """درخواست ناموجود رد نمی‌شود."""
        result = workflow.reject_request_step("REQ-999")
        self.assertFalse(result["ok"])
        self.assertIsNone(store.reject_request("REQ-999"))

    # --- لغو حکم کار ---
    def test_cancel_then_reject_allows_new_evaluation(self):
        """لغو حکم کار بعد رد درخواست: مرحله به ارزیابی برمی‌گردد و ارزیابی تازه ثبت می‌شود."""
        ev = self._make_evaluation()
        req = self._make_approved_request(ev)
        wo = self._make_work_order(req)
        cancelled = workflow.cancel_work_order_step(wo, "تعمیرگاه اشتباه بود")
        self.assertTrue(cancelled["ok"])
        order = store.get_work_order(wo)
        self.assertEqual(order["status"], "لغو شده")
        self.assertEqual(order["extra"].get("cancel_reason"),
                         "تعمیرگاه اشتباه بود")
        # بعد از لغو، مرحله «تایید درخواست» است (درخواست هنوز تاییدشده)
        self.assertEqual(workflow.current_stage("123")["stage_key"], "approval")
        rejected = workflow.reject_request_step(req)
        self.assertTrue(rejected["ok"])
        self.assertEqual(workflow.current_stage("123")["stage_key"], "evaluation")
        # ارزیابی تازه ثبت می‌شود
        new_ev = workflow.register_evaluation_step("123", "موتور", "ارزیابی تازه")
        self.assertTrue(new_ev["ok"])

    def test_cancel_closed_work_order_fails(self):
        """حکم کار بسته‌شده را نمی‌شود لغو کرد."""
        ev = self._make_evaluation()
        req = self._make_approved_request(ev)
        wo = self._make_work_order(req)
        closed = workflow.complete_work_order_step(wo)
        self.assertTrue(closed["ok"])
        result = workflow.cancel_work_order_step(wo)
        self.assertFalse(result["ok"])
        self.assertIn("بسته شده", result["message"])
        self.assertEqual(store.get_work_order(wo)["status"], "بسته شده")

    def test_cancel_twice_fails(self):
        """حکم کار لغوشده دوباره لغو نمی‌شود."""
        ev = self._make_evaluation()
        req = self._make_approved_request(ev)
        wo = self._make_work_order(req)
        self.assertTrue(workflow.cancel_work_order_step(wo)["ok"])
        second = workflow.cancel_work_order_step(wo)
        self.assertFalse(second["ok"])
        self.assertIn("قبلاً لغو شده", second["message"])

    def test_cancel_unknown_work_order_fails(self):
        """حکم کار ناموجود لغو نمی‌شود."""
        result = workflow.cancel_work_order_step("WO-999")
        self.assertFalse(result["ok"])
        self.assertIsNone(store.cancel_work_order("WO-999"))

    def test_cancelled_work_order_cannot_be_completed(self):
        """حکم کار لغوشده را نمی‌شود بست."""
        ev = self._make_evaluation()
        req = self._make_approved_request(ev)
        wo = self._make_work_order(req)
        workflow.cancel_work_order_step(wo)
        result = workflow.complete_work_order_step(wo)
        self.assertFalse(result["ok"])
        self.assertEqual(store.get_work_order(wo)["status"], "لغو شده")

    def test_cannot_add_mechanic_or_part_to_cancelled_work_order(self):
        """به حکم کار لغوشده نه تعمیرکار اضافه می‌شود نه قطعه."""
        ev = self._make_evaluation()
        req = self._make_approved_request(ev)
        wo = self._make_work_order(req)
        workflow.cancel_work_order_step(wo)
        mechanic = workflow.add_mechanic_to_work_order_step(wo, "PER-001")
        self.assertFalse(mechanic["ok"])
        part = workflow.add_part_to_work_order_step(wo, "لاستیک")
        self.assertFalse(part["ok"])

    # --- چرخه کامل بعد از رد ---
    def test_new_cycle_after_reject(self):
        """بعد از رد، چرخه تازه کامل می‌شود: ارزیابی تازه، خرابی، درخواست، تایید، حکم کار، بستن."""
        ev = self._make_evaluation()
        req = self._make_request(ev)
        self.assertTrue(workflow.reject_request_step(req)["ok"])
        new_ev = workflow.register_evaluation_step(
            "123", "موتور", "ارزیابی تازه")["tracking"]
        workflow.register_fault_step(new_ev, "خرابی سیلندر", "موتور",
                                     severity="عملیاتی مشروط", impact=20)
        new_req = self._make_request(new_ev)
        # تایید مودال کافی است (راوند ۵۲)
        wo = self._make_work_order(new_req)
        closed = workflow.complete_work_order_step(wo)
        self.assertTrue(closed["ok"])
        evaluations = store.list_evaluations()
        system_evs = [e for e in evaluations
                      if e.get("created_by") == "سیستم"]
        self.assertEqual(len(system_evs), 1)

    # --- گزارش و ابزار ---
    def test_pending_approvals_excludes_rejected(self):
        """گزارش درخواست‌های در انتظار تایید، درخواست ردشده را نشان نمی‌دهد."""
        ev = self._make_evaluation()
        # درخواست قدیمی در انتظار تایید (تایید مودال از راوند ۵۲ مستقیم
        # تایید می‌کند؛ این وضعیت فقط برای داده‌های قدیمی می‌ماند)
        req = store.add_repair_request(ev, description="خرابی سیلندر")["tracking"]
        before = reports.run_report("pending_approvals")
        self.assertEqual(before["total"], 1)
        workflow.reject_request_step(req)
        after = reports.run_report("pending_approvals")
        self.assertEqual(after["total"], 0)

    def test_tool_schemas(self):
        """ابزارهای رد و لغو با پارامترهای درست وجود دارند."""
        names = {t["function"]["name"]: t["function"] for t in TOOLS}
        self.assertIn("reject_request", names)
        self.assertIn("cancel_work_order", names)
        self.assertEqual(names["reject_request"]["parameters"]["required"],
                         ["request_id"])
        self.assertEqual(names["cancel_work_order"]["parameters"]["required"],
                         ["work_order_id"])
        self.assertIn("reason",
                      names["reject_request"]["parameters"]["properties"])
        self.assertIn("reason",
                      names["cancel_work_order"]["parameters"]["properties"])


if __name__ == "__main__":
    unittest.main()
