"""راوند ۷۰ — برداشتن تعمیرکار از تعمیرگاه، چت و فرم (وحید ۲۰۲۶-۱۲-۱۵).

add_mechanic_to_garage بود ولی برداشتنش هیچ سطحی نداشت؛ اشتباهی
اضافه می‌شد گیر می‌کرد. حالا: ابزار چت + API فرم + لیست فرم، با
نگهبان حکم باز همان تعمیرگاه.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import db, store, tools, workflow  # noqa: E402
from maintenance.tool_select import select_tools, tool_names  # noqa: E402


class Round70RemoveGarageMechanicTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        self.garage = store.add_garage("شهید همت")
        self.mohsen = store.add_personnel(
            "محسن", "نقلی", national_id="1234567891",
            hourly_rate=3000, overtime_rate=4000)
        store.assign_mechanic_to_garage(
            self.garage["tracking"], self.mohsen["code"])

    def tearDown(self):
        self.tmp.cleanup()

    def _seed_work_order(self, status=None):
        store.add_vehicle("45ن445-42", "سمند LX", "سواری", unit="یگان کرمانشاه")
        ev = workflow.register_evaluation_step("45ن445-42")["tracking"]
        workflow.register_fault_step(ev, "گیربکس خراب است",
                                     severity="غیر عملیاتی", impact=55)
        req = store.add_repair_request(ev)
        workflow.approve_request_step(req["tracking"])
        wo = store.add_work_order(
            req["tracking"], garage_id=self.garage["tracking"])["tracking"]
        workflow.add_mechanic_to_work_order_step(
            wo, self.mohsen["code"], 5, 3)
        if status:
            with db.connect() as conn:
                conn.execute("UPDATE work_orders SET status = ?"
                             " WHERE tracking = ?", (status, wo))
        return wo

    def test_remove_by_name_personnel_record_stays(self):
        result = workflow.remove_mechanic_from_garage_step(
            "شهید همت", "محسن نقلی")
        self.assertTrue(result["ok"], result["message"])
        self.assertIn("برداشته شد", result["message"])
        self.assertFalse(store.is_garage_mechanic(
            self.garage["tracking"], self.mohsen["code"]))
        self.assertIsNotNone(store.get_personnel(self.mohsen["code"]))

    def test_remove_by_codes_and_not_member(self):
        result = workflow.remove_mechanic_from_garage_step(
            self.garage["tracking"], self.mohsen["code"])
        self.assertTrue(result["ok"], result["message"])
        again = workflow.remove_mechanic_from_garage_step(
            self.garage["tracking"], self.mohsen["code"])
        self.assertFalse(again["ok"])
        self.assertIn("نیست", again["message"])

    def test_duplicate_name_lists_per_codes(self):
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO personnel (code, first_name, last_name,"
                " hourly_rate) VALUES ('PER-900', 'محسن', 'نقلی', 1000)")
        store.assign_mechanic_to_garage(self.garage["tracking"], "PER-900")
        result = workflow.remove_mechanic_from_garage_step(
            "شهید همت", "محسن نقلی")
        self.assertFalse(result["ok"])
        self.assertIn(self.mohsen["code"], result["message"])
        self.assertIn("PER-900", result["message"])
        # با کد، دقیق همان یکی برداشته می‌شود
        result = workflow.remove_mechanic_from_garage_step(
            "شهید همت", "PER-900")
        self.assertTrue(result["ok"], result["message"])
        self.assertTrue(store.is_garage_mechanic(
            self.garage["tracking"], self.mohsen["code"]))

    def test_open_work_order_blocks_with_number(self):
        wo = self._seed_work_order()
        result = workflow.remove_mechanic_from_garage_step(
            "شهید همت", "محسن نقلی")
        self.assertFalse(result["ok"])
        self.assertIn(wo, result["message"])
        self.assertTrue(store.is_garage_mechanic(
            self.garage["tracking"], self.mohsen["code"]))

    def test_closed_work_order_does_not_block(self):
        self._seed_work_order(status="بسته شده")
        result = workflow.remove_mechanic_from_garage_step(
            "شهید همت", "محسن نقلی")
        self.assertTrue(result["ok"], result["message"])

    def test_forms_api_list_and_remove_and_guard(self):
        from fastapi.testclient import TestClient
        import api
        wo = self._seed_work_order()
        with TestClient(api.app) as client:
            res = client.get("/api/forms/garage-mechanics",
                             params={"garage": "شهید همت"})
            self.assertEqual(res.status_code, 200, res.text)
            codes = [m["code"] for m in res.json()["mechanics"]]
            self.assertIn(self.mohsen["code"], codes)
            # حکم باز: رد با شماره حکم
            res = client.post("/api/forms/remove-mechanic-from-garage",
                              json={"garage": self.garage["tracking"],
                                    "personnel": self.mohsen["code"]})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertFalse(res.json()["ok"])
            self.assertIn(wo, res.json()["message"])
            with db.connect() as conn:
                conn.execute("UPDATE work_orders SET status = 'بسته شده'"
                             " WHERE tracking = ?", (wo,))
            res = client.post("/api/forms/remove-mechanic-from-garage",
                              json={"garage": "شهید همت",
                                    "personnel": "محسن نقلی"})
            self.assertTrue(res.json()["ok"], res.text)
            res = client.get("/api/forms/garage-mechanics",
                             params={"garage": "شهید همت"})
            self.assertEqual(res.json()["mechanics"], [])
            res = client.get("/api/forms/garage-mechanics",
                             params={"garage": "نبود"})
            self.assertEqual(res.status_code, 404)

    def test_routing_wording_and_grg_code(self):
        for text in ("محسن رو از تعمیرگاه شهید همت بردار",
                     "تعمیرکار محسن رو از تعمیرگاه حذف کن",
                     f"از {self.garage['tracking']} برش دار"):
            names = tool_names(select_tools(
                [{"role": "user", "content": text}]))
            self.assertIn("remove_mechanic_from_garage", names, text)
        # سلام ابزار را نمی‌آورد
        names = tool_names(select_tools(
            [{"role": "user", "content": "سلام"}]))
        self.assertNotIn("remove_mechanic_from_garage", names)

    def test_dispatch(self):
        import json
        message = tools.run_tool("remove_mechanic_from_garage", json.dumps({
            "garage": "شهید همت", "personnel": "محسن نقلی"}))
        self.assertIn("برداشته شد", message)


if __name__ == "__main__":
    unittest.main()
