"""راوند ۵۶ — زنجیره تعمیرکار همیشه اجباری (وحید ۲۰۲۶-۱۲-۱۴).

پرسنل ← تعمیرکار تعمیرگاه ← تعمیرکار حکم کار؛ انتخابی است، نه همه
تعمیرکاران تعمیرگاه. حکم بدون تعمیرگاه تعمیرکار نمی‌گیرد.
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


class Round56MechanicChainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle("45ن445-42", "سمند LX", "سواری", unit="یگان کرمانشاه")
        ev = workflow.register_evaluation_step("45ن445-42")["tracking"]
        workflow.register_fault_step(ev, "گیربکس خراب است", severity="غیر عملیاتی", impact=55)
        req = store.add_repair_request(ev)
        self.request_id = req["tracking"]
        workflow.approve_request_step(self.request_id)
        self.person = store.add_personnel(
            "وحید", "چهره برقی", national_id="1234567890",
            hourly_rate=2000, overtime_rate=3000)

    def tearDown(self):
        self.tmp.cleanup()

    def test_work_order_without_garage_takes_no_mechanic(self):
        wo = store.add_work_order(self.request_id)["tracking"]
        result = workflow.add_mechanic_to_work_order_step(wo, self.person["code"], 2, 1)
        self.assertFalse(result["ok"])
        self.assertIn("تعمیرگاه ندارد", result["message"])
        self.assertEqual(store.list_work_order_mechanics(wo), [])

    def test_chain_personnel_garage_mechanic_work_order_mechanic(self):
        garage = store.add_garage("تعمیرگاه مرکزی")
        wo = store.add_work_order(self.request_id, garage_id=garage["tracking"])["tracking"]
        # هنوز تعمیرکار تعمیرگاه نشده → رد
        result = workflow.add_mechanic_to_work_order_step(wo, self.person["code"], 2, 1)
        self.assertFalse(result["ok"])
        # قدم وسط زنجیره، بعد انتخابی وارد حکم می‌شود
        store.assign_mechanic_to_garage(garage["tracking"], self.person["code"])
        result = workflow.add_mechanic_to_work_order_step(wo, self.person["code"], 2, 1)
        self.assertTrue(result["ok"], result["message"])
        mechanics = store.list_work_order_mechanics(wo)
        self.assertEqual([m["personnel_code"] for m in mechanics], [self.person["code"]])


if __name__ == "__main__":
    unittest.main()
