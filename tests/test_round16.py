"""تست‌های بیزینس نت v2 (راوند ۱۶) — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

هر تست یک دیتابیس موقت تازه می‌سازد (set_db_path)، پس دیتابیس واقعی
دست نمی‌خورد و هیچ فراخوانی به مدل (LLM) نمی‌شود — همه‌چیز قطعی است.
"""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import dates, db, reports, store, tool_select, tools, workflow
from maintenance.seed import seed_demo_data
from maintenance.tools import run_tool, search_fault_bank


class Round16Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    # --- تاریخ شمسی ---
    def test_shamsi_dates(self):
        """تاریخ امروز شمسی و نرمال‌سازی درست‌اند."""
        today = dates.today_shamsi()
        self.assertRegex(today, r"^14\d\d/\d\d/\d\d$")
        self.assertEqual(dates.normalize_shamsi_date("1405/9/9"), "1405/09/09")
        self.assertEqual(dates.normalize_shamsi_date("1405-09-09"), "1405/09/09")
        self.assertEqual(dates.normalize_shamsi_date("نه آذر"), "")
        self.assertEqual(dates.normalize_shamsi_date("1405/13/40"), "")
        self.assertEqual(dates.or_today(None), today)
        self.assertEqual(dates.or_today("1405/09/09"), "1405/09/09")

    # --- یگان ---
    def test_unit_dedup_by_name(self):
        """یگان با اسم تکراری (حتی با فاصله اضافه) دومی نمی‌سازد."""
        first = store.get_or_create_unit("یگان اصفهان", "01")
        second = store.get_or_create_unit("یگان  اصفهان")
        self.assertEqual(first["code"], second["code"])
        self.assertEqual(len(store.list_units()), 1)

    def test_unit_found_by_code(self):
        """یگانی که با کد آمد و بعد با اسم آمد، همان ردیف است."""
        first = store.get_or_create_unit("یگان تهران", "02")
        second = store.get_or_create_unit("یگان تهران")
        self.assertEqual(first["code"], "02")
        self.assertEqual(second["code"], "02")
        self.assertEqual(len(store.list_units()), 1)

    # --- بانک خرابی ---
    def test_fault_bank_dedup(self):
        """مشابه در بانک خرابی تجمیع می‌شود؛ تکراری ساخته نمی‌شود."""
        entry1, created1 = store.add_fault_bank_entry("سمند LX", "موتور", "خرابی سیلندر")
        entry2, created2 = store.add_fault_bank_entry("سمند LX", "موتور", "خرابی سیلندر")
        self.assertTrue(created1)
        self.assertFalse(created2)
        self.assertEqual(entry1["tracking"], entry2["tracking"])
        self.assertEqual(len(store.list_fault_bank()), 1)

    def test_fault_registration_uses_bank(self):
        """ثبت خرابی اول در بانک جستجو می‌کند؛ مشابه را انتخاب و جدید را ثبت می‌کند."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        ev1 = workflow.register_evaluation_step("123", "موتور", "ارزیابی اول")["tracking"]
        ev2 = workflow.register_evaluation_step("123", "موتور", "ارزیابی دوم")["tracking"]
        # خرابی فقط روی آخرین ارزیابی ثبت می‌شود (نگهبان راوند ۲۱)؛ ev1 قدیمی است
        fault1 = workflow.register_fault_step(ev2, "خرابی سیلندر", "موتور")
        self.assertIn("FB-001", fault1["message"])
        # «سیلندرش خرابه» مشابه «خرابی سیلندر» است → همان بانک، عنوان بانکی
        fault2 = workflow.register_fault_step(ev2, "سیلندرش خرابه", "موتور")
        self.assertIn("خرابی سیلندر", fault2["message"])
        self.assertEqual(len(store.list_fault_bank()), 1)
        # «خرابی رادیاتور» مشابه نیست → بانک جدید
        fault3 = workflow.register_fault_step(ev2, "خرابی رادیاتور", "موتور")
        self.assertIn("FB-002", fault3["message"])
        self.assertEqual(len(store.list_fault_bank()), 2)

    def test_search_fault_bank_tool(self):
        """ابزار جستجوی بانک خرابی، ردیف همان خودرو را نشان می‌دهد."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        ev = workflow.register_evaluation_step("123", "موتور", "ارزیابی")["tracking"]
        workflow.register_fault_step(ev, "خرابی سیلندر", "موتور")
        result = search_fault_bank("سیلندر", "سمند LX")
        self.assertIn("FB-001", result)
        self.assertIn("خرابی سیلندر", result)
        self.assertIn("در بانک خرابی چیزی پیدا نشد", search_fault_bank("رادیاتور"))

    # --- ارزیابی اول (بدون بازدید جدا) ---
    def test_evaluation_first_no_inspection(self):
        """ارزیابی مستقیم بعد از تجهیز می‌آید؛ تاریخ شمسی و ثبت‌کننده دارد."""
        result = workflow.register_evaluation_step("123", "موتور", "خلاصه")
        self.assertFalse(result["ok"])  # هنوز تجهیز نیست
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        result = workflow.register_evaluation_step("123", "موتور", "خلاصه", note="توضیح")
        self.assertTrue(result["ok"])
        evaluation = store.get_evaluation(result["tracking"])
        self.assertEqual(evaluation["subsystem"], "موتور")
        self.assertEqual(evaluation["date"], dates.today_shamsi())
        self.assertEqual(evaluation["created_by"], "شما")
        # بدون بازدید جدا: در دیتابیس NULL است (کلید خارجی روی NULL چک نمی‌شود)
        self.assertIn(evaluation["inspection_id"], ("", None))
        self.assertEqual(workflow.current_stage("123")["stage_key"], "evaluation")

    # --- درخواست چندخرابی ---
    def _make_two_faults(self):
        """سمند با یک ارزیابی و دو خرابی؛ (ev, flt1, flt2) برمی‌گرداند."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        ev = workflow.register_evaluation_step("123", "موتور", "ارزیابی")["tracking"]
        flt1 = workflow.register_fault_step(ev, "خرابی سیلندر", "موتور")["tracking"]
        flt2 = workflow.register_fault_step(ev, "خرابی رادیاتور", "موتور")["tracking"]
        return ev, flt1, flt2

    def test_multi_fault_request(self):
        """یک درخواست می‌تواند دو خرابی داشته باشد (جدول واسط)."""
        ev, flt1, flt2 = self._make_two_faults()
        pending = workflow.register_repair_request_step(ev, [flt1, flt2])
        self.assertTrue(pending["ok"])
        self.assertTrue(pending["needs_confirmation"])
        confirmed = workflow.confirm_repair_request_step(pending["confirmation_id"], True)
        self.assertTrue(confirmed["ok"])
        self.assertEqual(set(store.fault_ids_for_request(confirmed["tracking"])), {flt1, flt2})
        request = store.get_request(confirmed["tracking"])
        self.assertEqual(request["fault_id"], flt1)  # سازگاری قدیمی: اولین خرابی
        self.assertEqual(request["date"], dates.today_shamsi())
        self.assertEqual(request["created_by"], "شما")

    def test_request_defaults_to_all_open_faults(self):
        """اگر خرابی داده نشد، همه خرابی‌های باز ارزیابی وصل می‌شوند."""
        ev, flt1, flt2 = self._make_two_faults()
        pending = workflow.register_repair_request_step(ev)
        self.assertTrue(pending["ok"])
        confirmed = workflow.confirm_repair_request_step(pending["confirmation_id"], True)
        self.assertEqual(set(store.fault_ids_for_request(confirmed["tracking"])), {flt1, flt2})

    # --- تعمیرگاه، پرسنل و حکم کار ---
    def _setup_garage_and_mechanic(self):
        """تعمیرگاه شهید همت + علی رضایی (تعمیرکار آن) را بساز."""
        garage = store.add_garage("شهید همت", city="مشهد", unit="یگان اصفهان")
        person = store.add_personnel("علی", "رضایی", unit="یگان اصفهان",
                                     role="مکانیک", specialty="موتور",
                                     hourly_rate=200000, overtime_rate=300000)
        workflow.assign_mechanic_to_garage_step(garage["tracking"], person["code"])
        return garage, person

    def test_personnel_national_id_unique(self):
        """کد ملی تکراری، پرونده دومی نمی‌سازد."""
        first = store.add_personnel("علی", "رضایی", national_id="0012345678")
        second = store.add_personnel("علی", "رضایی", national_id="0012345678")
        self.assertEqual(first["code"], second["code"])
        self.assertEqual(len(store.list_personnel()), 1)

    def test_mechanic_must_belong_to_garage(self):
        """به حکم کار فقط تعمیرکاران همان تعمیرگاه اضافه می‌شوند."""
        ev, flt1, _ = self._make_two_faults()
        garage, person = self._setup_garage_and_mechanic()
        outsider = store.add_personnel("حسن", "محمدی", role="مکانیک", specialty="چرخ",
                                       hourly_rate=180000, overtime_rate=270000)
        pending = workflow.register_repair_request_step(ev, [flt1])
        req = workflow.confirm_repair_request_step(pending["confirmation_id"], True)["tracking"]
        # تایید مودال درخواست را ثبت و تایید کرده است (راوند ۵۲)
        wo = workflow.register_work_order_step(req, "شهید همت")["tracking"]
        rejected = workflow.add_mechanic_to_work_order_step(wo, outsider["code"], 2, 0)
        self.assertFalse(rejected["ok"])
        self.assertIn("تعمیرکار تعمیرگاه", rejected["message"])
        accepted = workflow.add_mechanic_to_work_order_step(wo, person["code"], 2, 1)
        self.assertTrue(accepted["ok"])
        self.assertIn("700,000", accepted["message"])  # 2×200000 + 1×300000

    def test_work_order_cost(self):
        """هزینه حکم کار = قطعات + ساعت×نرخ تعمیرکاران."""
        ev, flt1, _ = self._make_two_faults()
        _, person = self._setup_garage_and_mechanic()
        pending = workflow.register_repair_request_step(ev, [flt1])
        req = workflow.confirm_repair_request_step(pending["confirmation_id"], True)["tracking"]
        # تایید مودال درخواست را ثبت و تایید کرده است (راوند ۵۲)
        wo = workflow.register_work_order_step(req, "شهید همت")["tracking"]
        workflow.add_mechanic_to_work_order_step(wo, person["code"], 2, 1)
        workflow.add_part_to_work_order_step(wo, "واشر سرسیلندر", 2, 500000)
        cost = store.work_order_cost(wo)
        self.assertEqual(cost["parts_total"], 1000000)
        self.assertEqual(cost["labor_total"], 700000)
        self.assertEqual(cost["total"], 1700000)
        report = reports.run_report("work_order_cost", {"work_order": wo})
        self.assertTrue(report["ok"])
        self.assertEqual(report["rows"][-1]["هزینه"], 1700000)

    def test_register_work_order_tool_new_signature(self):
        """ابزار حکم کار مودال گروه‌بندی را باز می‌کند (راوند ۵۴).

        قبلاً ابزار مستقیم حکم صادر می‌کرد؛ حالا صدور از چت با انتخاب
        کاربر در مودال گروه‌بندی است و تعمیرگاه گفته‌شده پیش‌فرض گروه
        اول می‌شود. صدور مستقیم مسیر فرم‌هاست
        (workflow.register_work_order_step).
        """
        ev, flt1, _ = self._make_two_faults()
        pending = workflow.register_repair_request_step(ev, [flt1])
        req = workflow.confirm_repair_request_step(pending["confirmation_id"], True)["tracking"]
        # تایید مودال درخواست را ثبت و تایید کرده است (راوند ۵۲)
        tools.clear_work_order_grouping()
        result = run_tool("register_work_order", json.dumps(
            {"request_id": req, "garage": "شهید همت"}))
        self.assertIn("مودال گروه‌بندی", result)
        payload = tools.last_work_order_grouping()
        self.assertEqual(payload["request_id"], req)
        self.assertEqual(payload["default_shop"], "شهید همت")
        self.assertEqual([f["tracking"] for f in payload["faults"]], [flt1])
        self.assertEqual(store.work_orders_for_request(req), [])

    # --- بستن حکم کار و ارزیابی سیستمی ---
    def _make_approved_work_order(self):
        """سمند با ارزیابی ۲خرابی، درخواست هر دو، تایید و حکم کار؛ WO برمی‌گردد."""
        ev, flt1, flt2 = self._make_two_faults()
        self._setup_garage_and_mechanic()
        pending = workflow.register_repair_request_step(ev, [flt1, flt2])
        req = workflow.confirm_repair_request_step(pending["confirmation_id"], True)["tracking"]
        # تایید مودال درخواست را ثبت و تایید کرده است (راوند ۵۲)
        wo = workflow.register_work_order_step(req, "شهید همت")["tracking"]
        return ev, flt1, flt2, wo

    def test_complete_moves_remaining_faults_to_system_evaluation(self):
        """بستن حکم کار: خرابی‌هایش رفع‌شده، باقی‌مانده‌ها به ارزیابی سیستمی می‌روند."""
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        ev = workflow.register_evaluation_step("123", "موتور", "ارزیابی")["tracking"]
        flt1 = workflow.register_fault_step(ev, "خرابی سیلندر", "موتور")["tracking"]
        flt2 = workflow.register_fault_step(ev, "خرابی رادیاتور", "موتور")["tracking"]
        self._setup_garage_and_mechanic()
        # درخواست فقط برای خرابی اول است؛ دومی باید به ارزیابی جدید برود.
        pending = workflow.register_repair_request_step(ev, [flt1])
        req = workflow.confirm_repair_request_step(pending["confirmation_id"], True)["tracking"]
        # تایید مودال درخواست را ثبت و تایید کرده است (راوند ۵۲)
        wo = workflow.register_work_order_step(req, "شهید همت")["tracking"]
        result = workflow.complete_work_order_step(wo)
        self.assertTrue(result["ok"])
        self.assertIn("بسته شد", result["message"])
        self.assertEqual(store.get_fault(flt1)["status"], "رفع شده")
        self.assertEqual(store.get_fault(flt2)["status"], "منتقل شده")
        new_evaluations = [e for e in store.list_evaluations() if e["tracking"] != ev]
        self.assertEqual(len(new_evaluations), 1)
        new_ev = new_evaluations[0]
        self.assertEqual(new_ev["created_by"], "سیستم")
        self.assertEqual(new_ev["date"], dates.today_shamsi())
        new_faults = store.faults_for_evaluation(new_ev["tracking"])
        self.assertEqual(len(new_faults), 1)
        self.assertEqual(new_faults[0]["description"], "خرابی رادیاتور")
        self.assertEqual(new_faults[0]["status"], "باز")
        # حکم کار بسته‌شده دیگر تعمیرکار/قطعه نمی‌پذیرد
        self.assertFalse(workflow.add_part_to_work_order_step(wo, "پیچ", 1, 1000)["ok"])
        self.assertFalse(workflow.complete_work_order_step(wo)["ok"])

    def test_complete_all_fixed_creates_fault_free_evaluation(self):
        """اگر همه خرابی‌ها در حکم کار بودند، ارزیابی سیستمی بدون خرابی است."""
        _, flt1, flt2, wo = self._make_approved_work_order()
        result = workflow.complete_work_order_step(wo)
        self.assertTrue(result["ok"])
        self.assertIn("بدون خرابی", result["message"])
        new_evaluations = [e for e in store.list_evaluations()
                           if e["created_by"] == "سیستم"]
        self.assertEqual(len(new_evaluations), 1)
        self.assertEqual(store.faults_for_evaluation(new_evaluations[0]["tracking"]), [])
        self.assertEqual(store.get_fault(flt1)["status"], "رفع شده")
        self.assertEqual(store.get_fault(flt2)["status"], "رفع شده")
        self.assertEqual(workflow.current_stage("123")["stage_key"], "evaluation")

    # --- مهاجرت دیتابیس قدیمی ---
    def test_migrate_old_database(self):
        """دیتابیس قدیمی (inspection_id الزامی) مهاجرت می‌کند و داده‌اش می‌ماند."""
        path2 = Path(self.tmp.name) / "old.db"
        conn = sqlite3.connect(str(path2))
        conn.execute("CREATE TABLE inspections (tracking TEXT PRIMARY KEY, plate TEXT NOT NULL, subsystem TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', extra_data TEXT NOT NULL DEFAULT '{}')")
        conn.execute("CREATE TABLE evaluations (tracking TEXT PRIMARY KEY, plate TEXT NOT NULL, inspection_id TEXT NOT NULL REFERENCES inspections(tracking), summary TEXT NOT NULL, extra_data TEXT NOT NULL DEFAULT '{}')")
        conn.execute("INSERT INTO inspections VALUES ('INSP-001','123','موتور','', '{}')")
        conn.execute("INSERT INTO evaluations VALUES ('EV-001','123','INSP-001','قدیمی','{}')")
        conn.commit()
        conn.close()
        store.set_db_path(str(path2))
        db.init_db()
        old = store.get_evaluation("EV-001")
        self.assertIsNotNone(old)
        self.assertEqual(old["summary"], "قدیمی")
        self.assertEqual(old["inspection_id"], "INSP-001")
        # حالا ارزیابی بدون بازدید هم می‌شود ثبت کرد
        store.add_vehicle("123", "سمند LX")
        new_ev = store.add_evaluation("123", "موتور", "جدید")
        self.assertEqual(new_ev["inspection_id"], "")
        self.assertTrue(store.get_fault_bank_entry("FB-001") is None)  # جدول جدید خالی است
        self.assertEqual(store.list_units(), [])

    # --- seed و انتخاب ابزار ---
    def test_seed_round16(self):
        """seed راوند ۱۶: یگان، تعمیرگاه، پرسنل، بانک خرابی و چرخه کامل پژو."""
        self.assertTrue(seed_demo_data())
        self.assertEqual(len(store.list_units()), 1)
        self.assertEqual(store.list_units()[0]["code"], "01")
        self.assertEqual(len(store.list_garages()), 1)
        self.assertEqual(len(store.list_personnel()), 2)
        self.assertGreaterEqual(len(store.list_fault_bank()), 2)
        # پژو: حکم کار بسته شده + ارزیابی سیستمی بدون خرابی
        peugeot_orders = [w for w in store.list_work_orders() if w["plate"] == "456"]
        self.assertEqual(len(peugeot_orders), 1)
        self.assertEqual(peugeot_orders[0]["status"], "بسته شده")
        system_evals = [e for e in store.list_evaluations() if e["created_by"] == "سیستم"]
        self.assertEqual(len(system_evals), 1)
        self.assertEqual(store.faults_for_evaluation(system_evals[0]["tracking"]), [])
        # سمند: درخواست ثبت و تایید شده (تایید مودال = ثبت + تایید)
        samand_requests = [r for r in store.list_requests() if r["plate"] == "123"]
        self.assertEqual(len(samand_requests), 1)
        self.assertEqual(samand_requests[0]["status"], "تایید شده")
        self.assertEqual(workflow.current_stage("123")["stage_key"], "approval")
        self.assertEqual(workflow.current_stage("456")["stage_key"], "evaluation")

    def test_tool_selection_stages(self):
        """انتخاب پویای ابزار: درخواست تاییدشده → حکم کار؛ بدون پلاک → راه‌اندازی."""
        seed_demo_data()
        messages = [{"role": "user", "content": "درخواست سمند 123 را تایید کن"}]
        names = tool_select.tool_names(tool_select.select_tools(messages))
        # درخواست سمند با تایید مودال تایید شده؛ قدم بعدی حکم کار است
        self.assertIn("register_work_order", names)
        self.assertNotIn("approve_request", names)
        self.assertIn("search_fault_bank", names)  # همیشه‌روشن
        # بدون پلاک: ثبت تعمیرگاه و پرسنل در دسترس است
        names_no_plate = tool_select.tool_names(
            tool_select.select_tools([{"role": "user", "content": "یک تعمیرگاه ثبت کن"}]))
        self.assertIn("register_garage", names_no_plate)
        self.assertIn("register_personnel", names_no_plate)
        # مرحله حکم کار: بستن و اضافه کردن تعمیرکار/قطعه در دسترس است
        # (یک حکم کار باز می‌سازیم؛ در seed حکم کار بازی نیست)
        ev, flt1, flt2, wo = self._make_approved_work_order()
        messages_wo = [{"role": "user", "content": "برای حکم کار سمند 123 تعمیرکار اضافه کن"}]
        names_wo = tool_select.tool_names(tool_select.select_tools(messages_wo))
        self.assertIn("complete_work_order", names_wo)
        self.assertIn("add_part_to_work_order", names_wo)
        self.assertIn("add_mechanic_to_work_order", names_wo)


if __name__ == "__main__":
    unittest.main()
