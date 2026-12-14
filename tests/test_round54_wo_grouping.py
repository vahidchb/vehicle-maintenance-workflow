"""راوند ۵۴ — گروه‌بندی خرابی‌ها در چند حکم کار (وحید ۲۰۲۶-۱۲-۱۴).

قانون: وقتی کاربر تولید حکم کار خواست، مودال باز می‌شود و خودش
انتخاب می‌کند هر دسته خرابی در کدام حکم کار مشترک باشد (مثال وحید:
درخواست ۴ خرابی دارد؛ ۱ و ۳ در یک حکم، ۲ در حکم دیگر، ۴ در حکم
دیگر). «تبدیل به حکم کار» به تعداد گروه‌ها حکم صادر می‌کند. درخواست
تا اتمام همه حکم‌های وابسته‌اش «در حال انجام» می‌ماند و بعد «اتمام
شده» می‌شود. با اتمام هر حکم، فقط خرابی‌های همان حکم رفع می‌شوند و
ارزیابی سیستمی تازه با خرابی‌های باز باقی‌مانده (بدون خرابی‌های این
حکم) ثبت می‌شود و آمادگی/وضعیت از روی آن‌ها به‌روز می‌شود. حکم
لغوشده خرابی‌هایش را آزاد می‌کند و درخواست تا صدور و اتمام حکم تازه
اتمام نمی‌شود.
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import db, store, tools, workflow  # noqa: E402

PLATE = "12ب345-11"


class Round54GroupingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        workflow.register_equipment_step(PLATE, "سمند LX", "سواری",
                                         unit="یگان تست")
        ev = workflow.register_evaluation_step(PLATE)
        self.evaluation_id = ev["tracking"]
        self.fault_ids = []
        for description, severity, impact in (
                ("گیربکس خراب است", "غیر عملیاتی", 50),
                ("باتری خراب است", "عملیاتی مشروط", 20),
                ("چراغ راهنما سوخته است", "عملیاتی", 5),
                ("ترمز نمی‌گیرد", "غیر عملیاتی", 60)):
            fault = workflow.register_fault_step(
                self.evaluation_id, description,
                severity=severity, impact=impact)
            self.fault_ids.append(fault["tracking"])
        pending = workflow.register_repair_request_step(
            self.evaluation_id, fault_ids=self.fault_ids)
        confirmed = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)
        self.request_id = confirmed["tracking"]

    def tearDown(self):
        self.tmp.cleanup()

    def _group_1_3_2_4(self):
        f1, f2, f3, f4 = self.fault_ids
        return workflow.create_grouped_work_orders_step(self.request_id, [
            {"fault_ids": [f1, f3], "shop": "تعمیرگاه الف"},
            {"fault_ids": [f2]},
            {"fault_ids": [f4], "shop": "تعمیرگاه ب"},
        ])

    def test_prepare_grouping_lists_unassigned_faults(self):
        result = workflow.prepare_work_order_grouping_step(self.request_id)
        self.assertTrue(result["ok"], result["message"])
        self.assertTrue(result["needs_grouping"])
        payload = result["pending_work_order_grouping"]
        self.assertEqual(payload["request_id"], self.request_id)
        self.assertEqual(payload["plate"], PLATE)
        self.assertEqual([f["tracking"] for f in payload["faults"]],
                         self.fault_ids)
        # هنوز حکمی صادر نشده و درخواست تاییدشده مانده است
        self.assertEqual(store.work_orders_for_request(self.request_id), [])
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "تایید شده")

    def test_chat_tool_opens_grouping_instead_of_creating(self):
        tools.clear_work_order_grouping()
        message = tools.register_work_order(self.request_id)
        self.assertIn("مودال گروه‌بندی", message)
        payload = tools.last_work_order_grouping()
        self.assertIsNotNone(payload)
        self.assertEqual(payload["request_id"], self.request_id)
        self.assertEqual(store.work_orders_for_request(self.request_id), [])

    def test_grouping_issues_one_work_order_per_group(self):
        result = self._group_1_3_2_4()
        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(len(result["trackings"]), 3)
        f1, f2, f3, f4 = self.fault_ids
        wo1, wo2, wo3 = result["trackings"]
        self.assertEqual(store.fault_ids_for_work_order(wo1), [f1, f3])
        self.assertEqual(store.fault_ids_for_work_order(wo2), [f2])
        self.assertEqual(store.fault_ids_for_work_order(wo3), [f4])
        self.assertEqual(store.get_work_order(wo1)["shop"], "تعمیرگاه الف")
        self.assertEqual(store.get_work_order(wo2)["shop"], "")
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "در حال انجام")
        # پیگیری: حکم‌های باز تجهیز و حکم‌های درخواست با وضعیت
        text = tools.search_vehicle(PLATE)
        self.assertIn("حکم کارهای باز:", text)
        for wo in result["trackings"]:
            self.assertIn(wo, text)
        detail = store.get_record("requests", self.request_id)
        self.assertEqual([w["tracking"] for w in detail["work_orders"]],
                         result["trackings"])
        self.assertTrue(all(w["status"] == "ثبت شده"
                            for w in detail["work_orders"]))

    def test_completing_one_wo_resolves_only_its_faults(self):
        result = self._group_1_3_2_4()
        wo1, wo2, wo3 = result["trackings"]
        done = workflow.complete_work_order_step(wo1)
        self.assertTrue(done["ok"], done["message"])
        # فقط خرابی‌های حکم اول رفع شدند
        f1, f2, f3, f4 = self.fault_ids
        self.assertEqual(store.get_fault(f1)["status"], "رفع شده")
        self.assertEqual(store.get_fault(f3)["status"], "رفع شده")
        # ارزیابی سیستمی تازه: خرابی‌های باز باقی‌مانده (باتری + ترمز)،
        # بدون خرابی‌های حکم اول؛ آمادگی ۱۰۰-۲۰-۶۰=۲۰ و غیر عملیاتی
        latest = store.latest_evaluation_for_plate(PLATE)
        self.assertEqual(latest["created_by"], "سیستم")
        self.assertEqual(latest["readiness"], 20)
        self.assertEqual(latest["status"], "غیر عملیاتی")
        remaining = store.open_faults_for_evaluation(latest["tracking"])
        self.assertEqual({f["description"] for f in remaining},
                         {"باتری خراب است", "ترمز نمی‌گیرد"})
        # اتصال حکم‌های باز دیگر دنبال خرابی منتقل‌شده آمده است
        self.assertEqual(
            [f["description"] for f in store.faults_for_work_order(wo2)],
            ["باتری خراب است"])
        self.assertEqual(
            [f["description"] for f in store.faults_for_work_order(wo3)],
            ["ترمز نمی‌گیرد"])
        # درخواست هنوز اتمام نشده
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "در حال انجام")
        self.assertIn("هنوز «در حال انجام» است", done["message"])
        self.assertIn(wo2, done["message"])
        self.assertIn(wo3, done["message"])

    def test_request_completes_only_after_last_wo(self):
        result = self._group_1_3_2_4()
        wo1, wo2, wo3 = result["trackings"]
        workflow.complete_work_order_step(wo1)
        workflow.complete_work_order_step(wo2)
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "در حال انجام")
        latest = store.latest_evaluation_for_plate(PLATE)
        # فقط ترمز مانده: ۱۰۰-۶۰=۴۰ ولی غیر عملیاتی یعنی سقف ۲۹
        self.assertEqual(latest["readiness"], 29)
        done = workflow.complete_work_order_step(wo3)
        self.assertTrue(done["ok"], done["message"])
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "اتمام شده")
        self.assertIn("«اتمام شده» شد", done["message"])
        latest = store.latest_evaluation_for_plate(PLATE)
        self.assertEqual(latest["readiness"], 100)
        self.assertEqual(latest["status"], "عملیاتی")
        self.assertEqual(store.open_work_orders_for_plate(PLATE), [])

    def test_cancelled_wo_faults_unassigned_and_block_completion(self):
        result = self._group_1_3_2_4()
        wo1, wo2, wo3 = result["trackings"]
        cancelled = workflow.cancel_work_order_step(wo2, "تعمیرگاه جا ندارد")
        self.assertTrue(cancelled["ok"], cancelled["message"])
        # خرابی باتری بدون حکم شد و در گروه‌بندی بعدی دیده می‌شود
        unassigned = store.unassigned_faults_for_request(self.request_id)
        self.assertEqual([f["description"] for f in unassigned],
                         ["باتری خراب است"])
        workflow.complete_work_order_step(wo1)
        workflow.complete_work_order_step(wo3)
        # همه حکم‌های غیرلغوشده تمام‌اند ولی درخواست اتمام نمی‌شود
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "در حال انجام")
        # صدور دوباره برای خرابی آزادشده و اتمامش درخواست را می‌بندد
        battery = store.unassigned_faults_for_request(self.request_id)[0]
        regrouped = workflow.create_grouped_work_orders_step(
            self.request_id, [{"fault_ids": [battery["tracking"]]}])
        self.assertTrue(regrouped["ok"], regrouped["message"])
        workflow.complete_work_order_step(regrouped["trackings"][0])
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "اتمام شده")

    def test_grouping_validation(self):
        f1, f2, f3, f4 = self.fault_ids
        # خرابی در دو گروه
        result = workflow.create_grouped_work_orders_step(self.request_id, [
            {"fault_ids": [f1, f2]}, {"fault_ids": [f2, f3]}])
        self.assertFalse(result["ok"])
        # خرابی بی‌ربط به درخواست
        result = workflow.create_grouped_work_orders_step(self.request_id, [
            {"fault_ids": ["FLT-999"]}])
        self.assertFalse(result["ok"])
        # گروه خالی / بدون گروه
        self.assertFalse(workflow.create_grouped_work_orders_step(
            self.request_id, [{"fault_ids": []}])["ok"])
        self.assertFalse(workflow.create_grouped_work_orders_step(
            self.request_id, [])["ok"])
        # هیچ حکمی از تلاش‌های ناموفق ساخته نشده است
        self.assertEqual(store.work_orders_for_request(self.request_id), [])
        # خرابیِ در حکم کار باز دوباره گروه‌بندی نمی‌شود
        self._group_1_3_2_4()
        result = workflow.create_grouped_work_orders_step(self.request_id, [
            {"fault_ids": [f1]}])
        self.assertFalse(result["ok"])
        self.assertEqual(len(store.work_orders_for_request(self.request_id)), 3)

    def test_api_endpoint_creates_grouped_work_orders(self):
        from fastapi.testclient import TestClient
        import api as api_module
        f1, f2, f3, f4 = self.fault_ids
        with TestClient(api_module.app) as client:
            res = client.post("/api/work-order-grouping", json={
                "request_id": self.request_id,
                "groups": [
                    {"fault_ids": [f1, f3], "shop": "تعمیرگاه الف"},
                    {"fault_ids": [f2, f4]},
                ],
                "session_id": "round54-test",
            })
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertTrue(body["ok"], body)
        self.assertEqual(len(body["trackings"]), 2)
        self.assertIn("حکم کار ثبت شد", body["message"])
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "در حال انجام")

    def test_direct_issue_links_all_unassigned(self):
        # مسیر فرم‌ها: یک حکم برای همه خرابی‌های بدون حکم
        result = workflow.register_work_order_step(self.request_id,
                                                   "تعمیرگاه مرکزی")
        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(store.fault_ids_for_work_order(result["tracking"]),
                         self.fault_ids)
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "در حال انجام")
        workflow.complete_work_order_step(result["tracking"])
        self.assertEqual(store.get_request(self.request_id)["status"],
                         "اتمام شده")


class Round54BackfillTest(unittest.TestCase):
    def test_legacy_work_orders_get_all_request_faults(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = str(Path(tmp.name) / "legacy.db")
        # دیتابیس قبل از راوند ۵۴: جدول واسط نیست، حکم کار خرابی ندارد
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE equipment (tracking TEXT PRIMARY KEY, plate TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '',
                unit_code TEXT NOT NULL DEFAULT '', date TEXT NOT NULL DEFAULT '',
                extra_data TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE evaluations (tracking TEXT PRIMARY KEY,
                equipment_id TEXT, inspection_id TEXT,
                subsystem TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
                date TEXT NOT NULL DEFAULT '', created_by TEXT NOT NULL DEFAULT 'شما',
                readiness INTEGER NOT NULL DEFAULT 100,
                status TEXT NOT NULL DEFAULT 'عملیاتی', summary TEXT NOT NULL,
                extra_data TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE faults (tracking TEXT PRIMARY KEY,
                evaluation_id TEXT NOT NULL, description TEXT NOT NULL,
                subsystem TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'باز',
                severity TEXT NOT NULL DEFAULT 'عملیاتی',
                impact INTEGER NOT NULL DEFAULT 5, bank_id TEXT NOT NULL DEFAULT '',
                extra_data TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE repair_requests (tracking TEXT PRIMARY KEY,
                evaluation_id TEXT NOT NULL, fault_id TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL, status TEXT NOT NULL,
                date TEXT NOT NULL DEFAULT '', created_by TEXT NOT NULL DEFAULT 'شما',
                extra_data TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE work_orders (tracking TEXT PRIMARY KEY,
                request_id TEXT NOT NULL, shop TEXT NOT NULL, parts TEXT NOT NULL,
                status TEXT NOT NULL, garage_id TEXT NOT NULL DEFAULT '',
                date TEXT NOT NULL DEFAULT '', end_date TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT 'شما',
                extra_data TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE request_faults (request_id TEXT NOT NULL,
                fault_id TEXT NOT NULL, PRIMARY KEY (request_id, fault_id));
            INSERT INTO equipment VALUES ('EQ-001','12ب345-11','سمند','','','','{}');
            INSERT INTO evaluations VALUES ('EV-001','EQ-001',NULL,'','','','شما',40,'غیر عملیاتی','ارزیابی','{}');
            INSERT INTO faults VALUES ('FLT-001','EV-001','گیربکس','','باز','غیر عملیاتی',50,'','{}');
            INSERT INTO faults VALUES ('FLT-002','EV-001','باتری','','باز','عملیاتی مشروط',20,'','{}');
            INSERT INTO repair_requests VALUES ('REQ-001','EV-001','FLT-001','','تایید شده','','شما','{}');
            INSERT INTO request_faults VALUES ('REQ-001','FLT-001');
            INSERT INTO request_faults VALUES ('REQ-001','FLT-002');
            INSERT INTO work_orders VALUES ('WO-001','REQ-001','تعمیرگاه','','ثبت شده','','','','شما','{}');
        """)
        conn.commit()
        conn.close()
        store.set_db_path(path)
        db._initialized.discard(path)
        store.init_db()
        # رفتار قبلی حفظ شد: حکم قدیمی همه خرابی‌های درخواست را دارد
        self.assertEqual(store.fault_ids_for_work_order("WO-001"),
                         ["FLT-001", "FLT-002"])
        # اتمامش هر دو را رفع و درخواست را اتمام می‌کند
        done = workflow.complete_work_order_step("WO-001")
        self.assertTrue(done["ok"], done["message"])
        self.assertEqual(store.get_request("REQ-001")["status"], "اتمام شده")


if __name__ == "__main__":
    unittest.main()
