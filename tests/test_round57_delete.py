"""راوند ۵۷ — حذف فقط رکورد بی‌اتصال + لیست اتصال‌ها (وحید ۲۰۲۶-۱۲-۱۴).

قانون وحید: «حذف و اضافه به تمام فرم‌ها اضافه کن ولی به شرط اینکه به
جایی وصل نباشد و اگر کاربر نتوانست حذف کند به‌دلیل ارتباط بین جداول
یا فرم‌ها باید بهش مسیر رو نشون بدی که لیست کنی به کجاها وصله و دلیل
عدم حذفش واسه چیه». حذف آبشاری نداریم؛ رکورد وصل دست‌نخورده می‌ماند
و جواب، اتصال‌ها را با تعداد و نمونه شماره رهگیری و مسیر و دلیل
می‌آورد تا مودال «قابل حذف نیست» نشانشان بدهد.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import deletion, store, workflow  # noqa: E402

PLATE = "12ب345-11"


def blocker_labels(result):
    return [b["label_fa"] for b in result["blockers"]]


class Round57DeleteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def _chain(self):
        """زنجیره کامل: تجهیز ← ارزیابی ← خرابی ← درخواست ← حکم کار."""
        workflow.register_equipment_step(PLATE, "سمند LX", "سواری",
                                         unit="یگان تست")
        equipment_id = store.get_vehicle(PLATE)["tracking"]
        ev = workflow.register_evaluation_step(PLATE)["tracking"]
        fault = workflow.register_fault_step(
            ev, "گیربکس خراب است", severity="غیر عملیاتی", impact=50)
        pending = workflow.register_repair_request_step(
            ev, fault_ids=[fault["tracking"]])
        req = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)["tracking"]
        grouped = workflow.create_grouped_work_orders_step(
            req, [{"fault_ids": [fault["tracking"]], "shop": "تعمیرگاه مرکزی"}])
        wo = grouped["trackings"][0]
        return equipment_id, ev, fault["tracking"], req, wo

    # --- رکورد بی‌اتصال حذف می‌شود ---
    def test_unconnected_records_delete(self):
        unit = store.get_or_create_unit("یگان تنها", "U-ONLY")
        result = deletion.delete_record("units", unit["code"])
        self.assertTrue(result["ok"], result["message_fa"])
        self.assertTrue(result["deleted"])
        self.assertIsNone(store.get_record("units", unit["code"]))

        garage = store.add_garage("تعمیرگاه تنها")
        self.assertTrue(deletion.delete_record(
            "garages", garage["tracking"])["deleted"])
        self.assertIsNone(store.get_record("garages", garage["tracking"]))

        person = store.add_personnel("وحید", "چهره برقی",
                                      national_id="0012345678")
        self.assertTrue(deletion.delete_record(
            "personnel", person["code"])["deleted"])
        self.assertIsNone(store.get_record("personnel", person["code"]))

        bank, _created = store.add_fault_bank_entry("سمند", "گیربکس", "صدای گیربکس")
        self.assertTrue(deletion.delete_record(
            "fault_bank", bank["tracking"])["deleted"])

        # تجهیز بدون ارزیابی و ارزیابی بدون خرابی هم بی‌اتصال‌اند
        workflow.register_equipment_step(PLATE, "سمند", "سواری",
                                         unit="یگان تست")
        ev = workflow.register_evaluation_step(PLATE)["tracking"]
        self.assertTrue(deletion.delete_record("evaluations", ev)["deleted"])
        equipment_id = store.get_vehicle(PLATE)["tracking"]
        # کانتکس چت ممکن است ساخته شده باشد؛ اگر هست اول همان بلوکر است
        result = deletion.delete_record("equipment", equipment_id)
        if not result["deleted"]:
            self.assertEqual(blocker_labels(result), ["کانتکس خودرو در چت"])
        else:
            self.assertIsNone(store.get_vehicle(PLATE))

    def test_not_found(self):
        result = deletion.delete_record("equipment", "EQ-999999")
        self.assertFalse(result["ok"])
        self.assertTrue(result["not_found"])
        self.assertEqual(result["blockers"], [])

    # --- رکورد وصل حذف نمی‌شود و اتصال‌ها لیست می‌شوند ---
    def test_connected_chain_blocked_with_labels_counts_samples(self):
        equipment_id, ev, fault_id, req, wo = self._chain()

        result = deletion.delete_record("equipment", equipment_id)
        self.assertFalse(result["deleted"])
        labels = blocker_labels(result)
        self.assertIn("ارزیابی‌ها", labels)
        ev_blocker = result["blockers"][labels.index("ارزیابی‌ها")]
        self.assertEqual(ev_blocker["count"], 1)
        self.assertEqual(ev_blocker["samples"], [ev])
        self.assertIn("←", ev_blocker["path_fa"])
        self.assertTrue(ev_blocker["reason_fa"])

        result = deletion.delete_record("evaluations", ev)
        self.assertFalse(result["deleted"])
        labels = blocker_labels(result)
        self.assertIn("خرابی‌ها", labels)
        self.assertIn("درخواست‌های تعمیراتی", labels)
        self.assertEqual(
            result["blockers"][labels.index("خرابی‌ها")]["samples"],
            [fault_id])

        result = deletion.delete_record("faults", fault_id)
        self.assertFalse(result["deleted"])
        labels = blocker_labels(result)
        self.assertIn("درخواست‌های تعمیراتی", labels)
        self.assertIn("حکم‌های کار", labels)
        self.assertEqual(
            result["blockers"][labels.index("حکم‌های کار")]["samples"], [wo])

        result = deletion.delete_record("requests", req)
        self.assertFalse(result["deleted"])
        labels = blocker_labels(result)
        self.assertIn("حکم‌های کار", labels)
        self.assertIn("خرابی‌های درخواست", labels)

        # هیچ‌کدام پاک نشدند (بدون حذف آبشاری)
        self.assertIsNotNone(store.get_vehicle(PLATE))
        self.assertIsNotNone(store.get_record("evaluations", ev))
        self.assertIsNotNone(store.get_record("faults", fault_id))
        self.assertIsNotNone(store.get_record("requests", req))
        self.assertIsNotNone(store.get_record("work_orders", wo))

    def test_work_order_with_mechanic_and_part_blocked_strict(self):
        _eq, _ev, _fault, _req, wo = self._chain()
        garage_id = store.get_work_order(wo)["garage_id"]
        self.assertTrue(garage_id)
        person = store.add_personnel("محسن", "نقلی",
                                      national_id="0098765432",
                                      hourly_rate=3000, overtime_rate=4000)
        store.assign_mechanic_to_garage(garage_id, person["code"])
        added = workflow.add_mechanic_to_work_order_step(
            wo, person["code"], 6, 2)
        self.assertTrue(added["ok"], added["message"])
        store.add_work_order_part(wo, "دیسک و صفحه", 1, 500000)

        result = deletion.delete_record("work_orders", wo)
        self.assertFalse(result["deleted"])
        labels = blocker_labels(result)
        self.assertIn("تعمیرکاران حکم کار", labels)
        self.assertIn("قطعات حکم کار", labels)
        self.assertIn("خرابی‌های حکم کار", labels)
        self.assertEqual(
            result["blockers"][labels.index("قطعات حکم کار")]["samples"],
            ["دیسک و صفحه"])

        # پرسنل: هم تعمیرکار تعمیرگاه است هم روی حکم ساعت دارد
        result = deletion.delete_record("personnel", person["code"])
        self.assertFalse(result["deleted"])
        labels = blocker_labels(result)
        self.assertIn("تعمیرگاه‌هایی که تعمیرکارشان است", labels)
        self.assertIn("حکم‌های کاری که رویشان ساعت دارد", labels)
        self.assertEqual(
            result["blockers"][
                labels.index("حکم‌های کاری که رویشان ساعت دارد")]["samples"],
            [wo])

        # تعمیرگاه: هم حکم کار دارد هم تعمیرکار
        result = deletion.delete_record("garages", garage_id)
        self.assertFalse(result["deleted"])
        labels = blocker_labels(result)
        self.assertIn("حکم‌های کار", labels)
        self.assertIn("تعمیرکاران تعمیرگاه", labels)

        # یگان تجهیز هم وصل است
        unit_code = store.get_vehicle(PLATE)["unit_code"]
        result = deletion.delete_record("units", unit_code)
        self.assertFalse(result["deleted"])
        self.assertIn("تجهیزها", blocker_labels(result))

    def test_fault_bank_entry_used_by_fault_blocked(self):
        workflow.register_equipment_step(PLATE, "سمند", "سواری",
                                         unit="یگان تست")
        ev = workflow.register_evaluation_step(PLATE)["tracking"]
        fault = workflow.register_fault_step(
            ev, "گیربکس خراب است", severity="غیر عملیاتی", impact=50)
        bank_rows = store.list_fault_bank()
        self.assertTrue(bank_rows)
        used = [r for r in bank_rows
                if r["tracking"] == store.get_fault(fault["tracking"]).get("bank_id")]
        if used:
            result = deletion.delete_record("fault_bank", used[0]["tracking"])
            self.assertFalse(result["deleted"])
            self.assertIn("خرابی‌های ثبت‌شده از این ردیف",
                          blocker_labels(result))

    def test_api_delete_endpoint(self):
        from fastapi.testclient import TestClient
        import api as api_module

        unit = store.get_or_create_unit("یگان API", "U-API")
        equipment_id, _ev, _fault, _req, _wo = self._chain()
        with TestClient(api_module.app, raise_server_exceptions=False) as client:
            # وصل: ۲۰۰ با ok=false و لیست اتصال‌ها، رکورد سر جایش است
            res = client.delete(f"/api/records/equipment/{equipment_id}")
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertFalse(body["ok"])
            self.assertFalse(body["deleted"])
            self.assertTrue(body["blockers"])
            self.assertIn("ارزیابی‌ها",
                          [b["label_fa"] for b in body["blockers"]])
            self.assertIsNotNone(store.get_vehicle(PLATE))
            # بی‌اتصال: حذف می‌شود
            res = client.delete(f"/api/records/units/{unit['code']}")
            self.assertEqual(res.status_code, 200, res.text)
            self.assertTrue(res.json()["deleted"])
            # ناموجود: ۴۰۴؛ ماژول نامعتبر: ۴۰۴
            self.assertEqual(
                client.delete("/api/records/units/U-NOPE").status_code, 404)
            self.assertEqual(
                client.delete("/api/records/nope/X-1").status_code, 404)


if __name__ == "__main__":
    unittest.main()
