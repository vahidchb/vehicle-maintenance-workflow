"""تست قالب پلاک و اصلاح آن + صفحه ۱۲تایی (راوند ۲۷).

- پلاک رسمی: «12ب345-11» (دو/سه رقم، حرف، سه رقم، خط‌تیره، دو رقم).
- پلاک بدفرم («123») آخر صفحه می‌رود تا کاربر با ابزار چت درستش کند؛
  پلاک واقعی را فقط خود کاربر می‌داند و حدس زده نمی‌شود.
- `update_equipment_plate` پلاک را فقط در equipment عوض می‌کند
  (راوند ۵۱: فرزندها با equipment_id وصل‌اند، cascade نیست).

اجرا:
    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import db, session_memory, store, tool_select, tools, vehicle_context
from maintenance.plates import is_official_plate, normalize_plate


def _seed_plate_123():
    """سمند «123» با یک ارزیابی، خرابی، درخواست، حکم کار، بازدید،
    تاییدیه در انتظار و سشن فعال — برای تست cascade."""
    store.add_vehicle("123", "سمند LX", "سواری")
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO evaluations (tracking, equipment_id, subsystem, summary)"
            " VALUES ('EV-900', (SELECT tracking FROM equipment WHERE plate='123'), 'موتور', 'تست')")
        conn.execute(
            "INSERT INTO faults (tracking, evaluation_id, description,"
            " subsystem, status) VALUES ('FLT-900', 'EV-900',"
            " 'خرابی تست', 'موتور', 'باز')")
        conn.execute(
            "INSERT INTO repair_requests (tracking, evaluation_id,"
            " description, status) VALUES ('REQ-900', 'EV-900',"
            " 'تست', 'در انتظار تایید')")
        conn.execute(
            "INSERT INTO work_orders (tracking, request_id, shop,"
            " parts, status) VALUES ('WO-900', 'REQ-900',"
            " 'تعمیرگاه تست', '[]', 'باز')")
        conn.execute(
            "INSERT INTO inspections (tracking, equipment_id, subsystem, note)"
            " VALUES ('INSP-900', (SELECT tracking FROM equipment WHERE plate='123'), 'موتور', 'تست')")
        conn.execute(
            "INSERT INTO pending_confirmations (confirmation_id, equipment_id,"
            " equipment, evaluation_id, fault_id) VALUES ('CONF-900', (SELECT tracking FROM equipment WHERE plate='123'),"
            " 'سمند LX', 'EV-900', 'FLT-900')")
        conn.commit()
    session_memory.save_session("sess-1", "", [], active_plate="123")
    vehicle_context.refresh_vehicle_context("123")


def _plate_count(table: str, plate: str) -> int:
    """تعداد ردیف‌های یک پلاک در جدول — راوند ۵۱ پلاک فقط در
    equipment است؛ بقیه از DTO (JOIN) شمرده می‌شوند."""
    if table == "equipment":
        with db.connect() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM equipment WHERE plate = ?",
                (plate,)).fetchone()[0]
    if table == "vehicle_context":
        ctx = vehicle_context.load_vehicle_context(plate)
        return 1 if ctx is not None else 0
    if table == "pending_confirmations":
        rows = store.list_pending_confirmations()
    else:
        rows = {
            "evaluations": store.list_evaluations,
            "faults": store.list_faults,
            "repair_requests": store.list_requests,
            "work_orders": store.list_work_orders,
            "inspections": store.list_inspections,
        }[table]()
    return sum(1 for r in rows if r.get("plate") == plate)


class PlateFormatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_normalize_plate(self):
        """ارقام فارسی، فاصله، خط‌تیره جامانده و ي/ك عربی درست شوند."""
        self.assertEqual(normalize_plate("۱۲ب۳۴۵-۱۱"), "12ب345-11")
        self.assertEqual(normalize_plate("12 ب 345 - 11"), "12ب345-11")
        self.assertEqual(normalize_plate("12ب34511"), "12ب345-11")
        self.assertEqual(normalize_plate("33الف18985"), "33الف189-85")
        self.assertEqual(normalize_plate("12ك345-11"), "12ک345-11")
        self.assertEqual(normalize_plate("123"), "123")
        self.assertEqual(normalize_plate(""), "")

    def test_02_is_official_plate(self):
        """رسمی: با خط‌تیره؛ بدفرم: کوتاه، بی‌خط، ارقام فارسیِ خام."""
        self.assertTrue(is_official_plate("12ب345-11"))
        self.assertTrue(is_official_plate("33الف189-85"))
        self.assertTrue(is_official_plate("۱۲ب۳۴۵-۱۱"))
        self.assertFalse(is_official_plate("123"))
        self.assertFalse(is_official_plate("456"))
        self.assertFalse(is_official_plate("12ب34511"))
        self.assertFalse(is_official_plate(""))

    def test_03_add_vehicle_normalizes(self):
        """ثبت تازه با ارقام فارسی، به شکل رسمی ذخیره شود."""
        store.add_vehicle("۱۲ب۳۴۵-۱۱", "سمند", "سواری")
        self.assertIsNotNone(store.get_vehicle("12ب345-11"))
        self.assertIsNotNone(store.get_vehicle("۱۲ب۳۴۵-۱۱"))

    def test_04_malformed_hidden_from_listing(self):
        """راوند ۶۹: بدفرم حذف منطقی — در لیست و تعداد کل نیست؛
        جستجوی دقیق همان پلاک پیدایش می‌کند، جستجوی عمومی نه."""
        store.add_vehicle("12ب345-11", "سمند", "سواری")
        store.add_vehicle("33الف189-85", "پژو", "سواری")
        store.add_vehicle("123", "پراید", "سواری")
        store.add_vehicle("456", "دنا", "سواری")
        _, _, total, page1 = store.list_records_page(
            "equipment", page=1, page_size=10)
        self.assertEqual(total, 2)
        self.assertEqual([r["plate"] for r in page1],
                         ["12ب345-11", "33الف189-85"])
        _, _, _, searched = store.list_records_page(
            "equipment", page=1, page_size=10, q="5")
        self.assertEqual([r["plate"] for r in searched],
                         ["12ب345-11", "33الف189-85"])
        _, _, exact_total, exact = store.list_records_page(
            "equipment", page=1, page_size=10, q="456")
        self.assertEqual(exact_total, 1)
        self.assertEqual([r["plate"] for r in exact], ["456"])
        # رکورد بدفرم در دیتابیس می‌ماند و مستقیم خوانده می‌شود.
        self.assertIsNotNone(store.get_vehicle("123"))

    def test_05_default_page_size_12(self):
        """پیش‌فرض صفحه ۱۲ رکورد است (بک‌اند و API)."""
        _, page_size, _, _ = store.list_records_page("equipment")
        self.assertEqual(page_size, 12)
        with TestClient(api_module.app) as client:
            res = client.get("/api/records/equipment")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["page_size"], 12)

    def test_06_update_plate_cascade(self):
        """پلاک در همه جدول‌ها + کانتکس + سشن فعال عوض شود."""
        _seed_plate_123()
        result = store.update_equipment_plate("123", "12ب345-11")
        self.assertTrue(result["ok"])
        self.assertEqual(result["message"], "پلاک 123 به 12ب345-11 تغییر کرد.")
        for table in ("equipment", "evaluations", "faults",
                      "repair_requests", "work_orders", "inspections",
                      "pending_confirmations", "vehicle_context"):
            self.assertEqual(_plate_count(table, "123"), 0, table)
            self.assertEqual(_plate_count(table, "12ب345-11"), 1, table)
        self.assertEqual(
            session_memory.load_session("sess-1")["active_plate"],
            "12ب345-11")
        # تاریخچه و چت با پلاک تازه کار می‌کنند.
        history = store.vehicle_history("12ب345-11")
        self.assertIsNotNone(history)
        self.assertEqual(
            [e["tracking"] for e in history["evaluations"]], ["EV-900"])
        prompt = vehicle_context.system_prompt_for_plate(
            "BASE", "12ب345-11")
        self.assertIn("تاریخچه کامل پلاک 12ب345-11", prompt)
        self.assertIn("EV-900", prompt)

    def test_07_update_plate_rejections(self):
        """قالب نامعتبر، تکراری و پلاک ناشناس رد شوند."""
        _seed_plate_123()
        store.add_vehicle("12ب345-11", "پژو", "سواری")
        bad_format = store.update_equipment_plate("123", "12")
        self.assertFalse(bad_format["ok"])
        self.assertIn("قالب رسمی", bad_format["message"])
        duplicate = store.update_equipment_plate("123", "12ب345-11")
        self.assertFalse(duplicate["ok"])
        self.assertIn("قبلاً", duplicate["message"])
        unknown = store.update_equipment_plate("999", "12ب345-11")
        self.assertFalse(unknown["ok"])
        self.assertIn("پیدا نشد", unknown["message"])
        self.assertEqual(_plate_count("equipment", "123"), 1)

    def test_08_tool_wiring(self):
        """ابزار چت + allowlist: از هر مرحله‌ای با خودروی فعال در دسترس است."""
        _seed_plate_123()
        message = tools.run_tool(
            "update_equipment_plate",
            json.dumps({"old_plate": "123",
                        "new_plate": "12ب345-11"}))
        self.assertEqual(message, "پلاک 123 به 12ب345-11 تغییر کرد.")
        # راوند ۶۶: با سرنخ «پلاک … اصلاح» می‌آید، نه همیشه با مرحله.
        names = tool_select.tool_names(tool_select.select_tools(
            [{"role": "user", "content": "پلاک 123 را اصلاح کن"}],
            active_plate="12ب345-11"))
        self.assertIn("update_equipment_plate", names)
        self.assertEqual(len(tools.TOOLS), 53)  # راوند ۷۰: remove_mechanic_from_garage هم اضافه شد

    def test_09_get_vehicle_finds_pre_r27_dashless_plate(self):
        """پلاک بی‌خطِ ذخیره‌شده قبل از راوند ۲۷ گم نشود.

        مستقیم با SQL درج می‌شود (add_vehicle حالا نرمال می‌کند)؛
        جستجو با شکل خط‌دار، بی‌خط و ارقام فارسی هر سه پیدایش کنند.
        """
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO equipment (tracking, plate, name, kind)"
                " VALUES ('EQ-901', '12ب34511', 'سمند', 'سواری')")
            conn.commit()
        for query in ("12ب345-11", "12ب34511", "۱۲ب۳۴۵-۱۱"):
            found = store.get_vehicle(query)
            self.assertIsNotNone(found, query)
            self.assertEqual(found["plate"], "12ب34511")

