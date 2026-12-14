"""تست‌های آمادگی و وضعیت تجهیز (راوند ۱۹) — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

هر تست یک دیتابیس موقت تازه می‌سازد (set_db_path)، پس دیتابیس واقعی
دست نمی‌خورد و هیچ فراخوانی به مدل (LLM) نمی‌شود — همه‌چیز قطعی است.

قانون راوند ۱۹ (اصلاح‌شده): دسته خرابی (عملیاتی / عملیاتی مشروط /
غیر عملیاتی) و تاثیرش (چند درصد از آمادگی کم شود، ۰ تا ۱۰۰) را مدل
از روی شرح و اینکه خرابی روی کدام جزء است قضاوت می‌کند — گیربکس/ترمز/
موتور حیاتی‌اند و تاثیر زیاد می‌گیرند، چراغ/بدنه کم‌اهمیت‌اند و تاثیر
کم. آمادگی ارزیابی = ۱۰۰ منهای مجموع تاثیر خرابی‌های بازش (کف صفر)؛
اگر حتی یک خرابی «غیر عملیاتی» باز باشد آمادگی حداکثر ۲۹٪ می‌شود؛
وضعیت = بدترین دسته. تاثیر ثابتِ هر دسته (۵/۲۰/۵۰) میان‌بر اشتباه
راوند ۱۹ بود و حذف شد — عدد را مدل تعیین می‌کند.
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import db, reports, store, vehicle_context, workflow
from maintenance.seed import seed_demo_data
from maintenance.tools import TOOLS


class Round19Test(unittest.TestCase):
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

    # --- فرمول آمادگی ---
    def test_fresh_evaluation_is_100_operational(self):
        """ارزیابی تازه بدون خرابی: ۱۰۰٪ و عملیاتی."""
        ev = self._make_evaluation()
        record = store.get_evaluation(ev)
        self.assertEqual(record["readiness"], 100)
        self.assertEqual(record["status"], "عملیاتی")

    def test_operational_fault_minus_5(self):
        """خرابی عملیاتی: ۹۵٪ و هنوز عملیاتی."""
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "خط و خش بدنه", "بدنه",
                                     severity="عملیاتی", impact=5)
        record = store.get_evaluation(ev)
        self.assertEqual(record["readiness"], 95)
        self.assertEqual(record["status"], "عملیاتی")

    def test_conditional_fault_minus_20(self):
        """خرابی عملیاتی مشروط: ۸۰٪ و وضعیت مشروط."""
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "نشتی کم روغن", "موتور",
                                     severity="عملیاتی مشروط", impact=20)
        record = store.get_evaluation(ev)
        self.assertEqual(record["readiness"], 80)
        self.assertEqual(record["status"], "عملیاتی مشروط")

    def test_nonoperational_fault_caps_at_29(self):
        """خرابی غیر عملیاتی: ۱۰۰-۵۰=۵۰ ولی سقف ۲۹٪ می‌خورد."""
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "ترمز نمی‌گیرد", "چرخ",
                                     severity="غیر عملیاتی", impact=50)
        record = store.get_evaluation(ev)
        self.assertEqual(record["readiness"], 29)
        self.assertEqual(record["status"], "غیر عملیاتی")

    def test_faults_sum_up(self):
        """تاثیر خرابی‌ها جمع می‌شود؛ وضعیت = بدترین دسته."""
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "خط و خش بدنه", "بدنه",
                                     severity="عملیاتی", impact=5)
        workflow.register_fault_step(ev, "نشتی کم روغن", "موتور",
                                     severity="عملیاتی مشروط", impact=20)
        record = store.get_evaluation(ev)
        self.assertEqual(record["readiness"], 75)
        self.assertEqual(record["status"], "عملیاتی مشروط")

    def test_same_class_different_impacts(self):
        """رفتار تازه اصلاح: دو خرابی هم‌دسته تاثیر متفاوت دارند — عدد را مدل می‌دهد، نه دسته."""
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "نشتی کم روغن", "موتور",
                                     severity="عملیاتی مشروط", impact=20)
        workflow.register_fault_step(ev, "صدای غیرعادی گیربکس", "گیربکس",
                                     severity="عملیاتی مشروط", impact=35)
        record = store.get_evaluation(ev)
        self.assertEqual(record["readiness"], 45)
        self.assertEqual(record["status"], "عملیاتی مشروط")

    def test_readiness_floors_at_zero(self):
        """آمادگی از صفر پایین‌تر نمی‌رود."""
        ev = self._make_evaluation()
        for i, desc in enumerate(["ترمز نمی‌گیرد", "موتور روشن نمی‌شود",
                                  "گیربکس قفل کرده"]):
            workflow.register_fault_step(ev, desc, "موتور",
                                         severity="غیر عملیاتی", impact=50)
        record = store.get_evaluation(ev)
        self.assertEqual(record["readiness"], 0)
        self.assertEqual(record["status"], "غیر عملیاتی")

    def test_invalid_severity_defaults_to_operational(self):
        """دسته نامعتبر (یا نداده) = عملیاتی با تاثیر ۵٪؛ تست‌های قدیمی نمی‌شکنند."""
        ev = self._make_evaluation()
        fault = workflow.register_fault_step(ev, "خرابی سیلندر", "موتور")
        self.assertTrue(fault["ok"])
        record = store.get_fault(fault["tracking"])
        self.assertEqual(record["severity"], "عملیاتی")
        self.assertEqual(record["impact"], 5)
        self.assertEqual(store.get_evaluation(ev)["readiness"], 95)

    def test_impact_outside_0_100_is_rejected(self):
        """مقدار خارج از بازه در لایه ذخیره‌سازی هم رد می‌شود."""
        ev = self._make_evaluation()
        with self.assertRaises(ValueError):
            store.add_fault(ev, "خرابی عجیب", "موتور",
                            severity="غیر عملیاتی", impact=150)
        with self.assertRaises(ValueError):
            store.add_fault(ev, "خرابی کوچک", "بدنه",
                            severity="عملیاتی", impact=-10)
        self.assertEqual(store.get_evaluation(ev)["readiness"], 100)

    # --- بانک خرابی دسته و تاثیر را به خاطر می‌سپارد ---
    def test_explicit_bank_id_selects_the_exact_bank_entry(self):
        """شناسه بانک انتخاب‌شده تا workflow و ثبت خرابی حفظ می‌شود."""
        ev = self._make_evaluation()
        bank, _ = store.add_fault_bank_entry(
            "سمند LX", "موتور", "عنوان انتخاب‌شده",
            severity="غیر عملیاتی", impact=65,
        )
        result = workflow.register_fault_step(
            ev, "شرح متفاوت کاربر", "موتور", severity="عملیاتی", impact=5,
            bank_id=bank["tracking"],
        )
        self.assertTrue(result["ok"])
        fault = store.get_fault(result["tracking"])
        self.assertEqual(fault["bank_id"], bank["tracking"])
        self.assertEqual(fault["description"], "عنوان انتخاب‌شده")
        self.assertEqual(fault["severity"], "غیر عملیاتی")
        self.assertEqual(fault["impact"], 65)

    def test_bank_remembers_severity_and_impact(self):
        """دفعه دوم همان خرابی: دسته و تاثیر بانک می‌برند، نه قضاوت تازه."""
        ev = self._make_evaluation()
        first = workflow.register_fault_step(ev, "خرابی سیلندر", "موتور",
                                             severity="عملیاتی مشروط", impact=20)
        self.assertEqual(store.get_fault(first["tracking"])["severity"],
                         "عملیاتی مشروط")
        self.assertEqual(store.get_fault(first["tracking"])["impact"], 20)
        second = workflow.register_fault_step(ev, "سیلندرش خرابه", "موتور",
                                              severity="عملیاتی", impact=5)
        record = store.get_fault(second["tracking"])
        self.assertEqual(record["severity"], "عملیاتی مشروط")
        self.assertEqual(record["impact"], 20)

    def test_bank_entry_stores_severity_on_create(self):
        """ردیف تازه بانک، دسته و تاثیرش را ذخیره می‌کند."""
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "خرابی سیلندر", "موتور",
                                     severity="عملیاتی مشروط", impact=20)
        entries = store.list_fault_bank("سمند LX", "موتور")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["severity"], "عملیاتی مشروط")
        self.assertEqual(entries[0]["impact"], 20)

    def test_old_bank_row_without_severity_gets_filled(self):
        """ردیف قدیمی بانک بدون دسته و تاثیر: با اولین قضاوت تازه پر می‌شود."""
        entry, created = store.add_fault_bank_entry(
            "سمند LX", "موتور", "خرابی سیلندر")
        self.assertTrue(created)
        self.assertIsNone(entry["severity"])
        self.assertIsNone(entry["impact"])
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "خرابی سیلندر", "موتور",
                                     severity="غیر عملیاتی", impact=50)
        filled = store.get_fault_bank_entry(entry["tracking"])
        self.assertEqual(filled["severity"], "غیر عملیاتی")
        self.assertEqual(filled["impact"], 50)

    # --- پیام و وضعیت فعلی خودرو ---
    def test_register_fault_message_reports_readiness(self):
        """پیام ثبت خرابی دسته و آمادگی تازه ارزیابی را می‌گوید."""
        ev = self._make_evaluation()
        result = workflow.register_fault_step(ev, "نشتی کم روغن", "موتور",
                                              severity="عملیاتی مشروط", impact=20)
        self.assertIn("دسته خرابی: عملیاتی مشروط", result["message"])
        self.assertIn("آمادگی فعلی ارزیابی: 80٪", result["message"])
        self.assertIn("وضعیت: عملیاتی مشروط", result["message"])

    def test_vehicle_current_readiness(self):
        """آمادگی فعلی خودرو (آخرین ارزیابی‌اش) روی رکورد تجهیز می‌آید."""
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "ترمز نمی‌گیرد", "چرخ",
                                     severity="غیر عملیاتی", impact=50)
        vehicle = store.get_vehicle("123")
        self.assertEqual(vehicle["readiness"], 29)
        self.assertEqual(vehicle["status"], "غیر عملیاتی")
        listed = [v for v in store.list_vehicles() if v["plate"] == "123"][0]
        self.assertEqual(listed["readiness"], 29)
        # خودروی بدون ارزیابی: آمادگی ندارد
        workflow.register_equipment_step("789", "پراید", "سواری",
                                         unit="یگان اصفهان")
        pride = store.get_vehicle("789")
        self.assertIsNone(pride["readiness"])
        self.assertIsNone(pride["status"])

    # --- چرخه بستن حکم کار ---
    def test_complete_with_remaining_fault_keeps_severity(self):
        """خرابی باقی‌مانده با دسته‌اش به ارزیابی سیستمی می‌رود."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        ev = workflow.register_evaluation_step("123", "موتور", "ارزیابی")["tracking"]
        flt1 = workflow.register_fault_step(
            ev, "خرابی سیلندر", "موتور", severity="عملیاتی مشروط", impact=20)["tracking"]
        flt2 = workflow.register_fault_step(
            ev, "خرابی موتور", "موتور", severity="غیر عملیاتی", impact=50)["tracking"]
        pending = workflow.register_repair_request_step(ev, [flt1])
        req = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)["tracking"]
        # تایید مودال درخواست را ثبت و تایید کرده است (راوند ۵۲)
        wo = workflow.register_work_order_step(req, "شهید همت")["tracking"]
        result = workflow.complete_work_order_step(wo)
        self.assertTrue(result["ok"])
        self.assertIn("آمادگی فعلی: 29٪", result["message"])
        self.assertIn("غیر عملیاتی", result["message"])
        new_evaluations = [e for e in store.list_evaluations()
                           if e["created_by"] == "سیستم"]
        self.assertEqual(len(new_evaluations), 1)
        self.assertEqual(new_evaluations[0]["readiness"], 29)
        self.assertEqual(new_evaluations[0]["status"], "غیر عملیاتی")
        new_faults = store.faults_for_evaluation(new_evaluations[0]["tracking"])
        self.assertEqual(len(new_faults), 1)
        self.assertEqual(new_faults[0]["severity"], "غیر عملیاتی")
        self.assertEqual(new_faults[0]["impact"], 50)
        # ارزیابی منبع عکسِ لحظه ثبت می‌ماند و دست نمی‌خورد
        self.assertEqual(store.get_evaluation(ev)["readiness"], 29)

    def test_complete_all_fixed_creates_100_operational(self):
        """اگر همه خرابی‌ها رفع شدند، ارزیابی سیستمی ۱۰۰٪ و عملیاتی است."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        ev = workflow.register_evaluation_step("123", "موتور", "ارزیابی")["tracking"]
        flt1 = workflow.register_fault_step(
            ev, "خرابی سیلندر", "موتور", severity="عملیاتی مشروط", impact=20)["tracking"]
        pending = workflow.register_repair_request_step(ev, [flt1])
        req = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)["tracking"]
        # تایید مودال درخواست را ثبت و تایید کرده است (راوند ۵۲)
        wo = workflow.register_work_order_step(req, "شهید همت")["tracking"]
        result = workflow.complete_work_order_step(wo)
        self.assertTrue(result["ok"])
        self.assertIn("آمادگی فعلی: 100٪", result["message"])
        new_evaluations = [e for e in store.list_evaluations()
                           if e["created_by"] == "سیستم"]
        self.assertEqual(new_evaluations[0]["readiness"], 100)
        self.assertEqual(new_evaluations[0]["status"], "عملیاتی")

    # --- گزارش و خلاصه ---
    def test_equipment_readiness_report(self):
        """گزارش آمادگی: هر خودرو یک ردیف با درصد، وضعیت و خرابی‌های باز."""
        ev1 = self._make_evaluation("123", "سمند LX")
        workflow.register_fault_step(ev1, "نشتی کم روغن", "موتور",
                                     severity="عملیاتی مشروط", impact=20)
        self._make_evaluation("456", "پژو")
        workflow.register_equipment_step("789", "پراید", "سواری",
                                         unit="یگان اصفهان")
        result = reports.run_report("equipment_readiness")
        self.assertTrue(result["ok"])
        by_plate = {row["plate"]: row for row in result["rows"]}
        self.assertEqual(by_plate["123"]["readiness"], 80)
        self.assertEqual(by_plate["123"]["status"], "عملیاتی مشروط")
        self.assertEqual(by_plate["123"]["open_faults"], 1)
        self.assertEqual(by_plate["456"]["readiness"], 100)
        self.assertEqual(by_plate["456"]["status"], "عملیاتی")
        self.assertEqual(by_plate["456"]["open_faults"], 0)
        self.assertIsNone(by_plate["789"]["readiness"])

    def test_vehicle_history_shows_readiness(self):
        """سابقه خودرو آمادگی ارزیابی و دسته خرابی را نشان می‌دهد."""
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "نشتی کم روغن", "موتور",
                                     severity="عملیاتی مشروط", impact=20)
        result = reports.run_report("vehicle_history", {"plate": "123"})
        details = [row["detail"] for row in result["rows"]]
        self.assertTrue(any("آمادگی 80٪ · عملیاتی مشروط" in d for d in details))
        self.assertTrue(any("عملیاتی مشروط (−20٪)" in d for d in details))

    def test_summary_includes_readiness(self):
        """خلاصه خودرو آمادگی فعلی را دارد."""
        ev = self._make_evaluation()
        workflow.register_fault_step(ev, "نشتی کم روغن", "موتور",
                                     severity="عملیاتی مشروط", impact=20)
        row = vehicle_context.refresh_vehicle_context("123")
        self.assertIn("آمادگی فعلی: 80٪ · عملیاتی مشروط", row["summary"])

    # --- مهاجرت دیتابیس قدیمی ---
    def test_migrate_old_database_adds_readiness_columns(self):
        """دیتابیس قدیمی بدون ستون‌های راوند ۱۹ مهاجرت می‌کند؛ پیش‌فرض‌ها سالم‌اند."""
        path2 = Path(self.tmp.name) / "old19.db"
        conn = sqlite3.connect(str(path2))
        conn.execute("CREATE TABLE evaluations (tracking TEXT PRIMARY KEY, plate TEXT NOT NULL, summary TEXT NOT NULL, extra_data TEXT NOT NULL DEFAULT '{}')")
        conn.execute("CREATE TABLE faults (tracking TEXT PRIMARY KEY, evaluation_id TEXT NOT NULL, plate TEXT NOT NULL, description TEXT NOT NULL, subsystem TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'باز', bank_id TEXT NOT NULL DEFAULT '', extra_data TEXT NOT NULL DEFAULT '{}')")
        conn.execute("CREATE TABLE fault_bank (tracking TEXT PRIMARY KEY, vehicle_name TEXT NOT NULL DEFAULT '', vehicle_kind TEXT NOT NULL DEFAULT '', subsystem TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', extra_data TEXT NOT NULL DEFAULT '{}', UNIQUE(vehicle_name, subsystem, title))")
        conn.execute("INSERT INTO evaluations VALUES ('EV-001','123','قدیمی','{}')")
        conn.execute("INSERT INTO faults VALUES ('FLT-001','EV-001','123','خرابی قدیمی','موتور','باز','','{}')")
        conn.commit()
        conn.close()
        store.set_db_path(str(path2))
        db.init_db()
        old_ev = store.get_evaluation("EV-001")
        self.assertEqual(old_ev["readiness"], 100)
        self.assertEqual(old_ev["status"], "عملیاتی")
        old_fault = store.get_fault("FLT-001")
        self.assertEqual(old_fault["severity"], "عملیاتی")
        self.assertEqual(old_fault["impact"], 5)
        # ستون تاثیر بانک هم اضافه شده (NULL برای ردیف قدیمی)
        conn = sqlite3.connect(str(path2))
        bank_columns = {row[1] for row in conn.execute("PRAGMA table_info(fault_bank)")}
        conn.close()
        self.assertIn("severity", bank_columns)
        self.assertIn("impact", bank_columns)

    # --- ابزار ---
    def test_register_fault_tool_requires_severity_and_impact(self):
        """ابزار register_fault دسته و تاثیر را اجباری می‌خواهد؛ تاثیر ۰ تا ۱۰۰."""
        tool = next(t for t in TOOLS
                    if t["function"]["name"] == "register_fault")
        params = tool["function"]["parameters"]
        self.assertIn("severity", params["required"])
        self.assertIn("impact", params["required"])
        self.assertEqual(params["properties"]["severity"]["enum"],
                         ["عملیاتی", "عملیاتی مشروط", "غیر عملیاتی"])
        self.assertEqual(params["properties"]["impact"]["type"], "integer")
        self.assertEqual(params["properties"]["impact"]["minimum"], 0)
        self.assertEqual(params["properties"]["impact"]["maximum"], 100)

    # --- seed ---
    def test_seed_readiness_values(self):
        """seed راوند ۱۹: سمند ۲۹٪ غیر عملیاتی، پژو ۱۰۰٪، پراید بدون ارزیابی."""
        self.assertTrue(seed_demo_data())
        evaluations = {e["tracking"]: e for e in store.list_evaluations()}
        self.assertEqual(evaluations["EV-001"]["readiness"], 80)
        self.assertEqual(evaluations["EV-001"]["status"], "عملیاتی مشروط")
        self.assertEqual(evaluations["EV-002"]["readiness"], 29)
        self.assertEqual(evaluations["EV-002"]["status"], "غیر عملیاتی")
        self.assertEqual(evaluations["EV-005"]["readiness"], 100)
        self.assertEqual(evaluations["EV-005"]["status"], "عملیاتی")
        self.assertIsNone(store.get_vehicle("789")["readiness"])
        result = reports.run_report("equipment_readiness")
        by_plate = {row["plate"]: row for row in result["rows"]}
        self.assertEqual(by_plate["123"]["readiness"], 29)
        self.assertEqual(by_plate["456"]["readiness"], 100)


if __name__ == "__main__":
    unittest.main()
