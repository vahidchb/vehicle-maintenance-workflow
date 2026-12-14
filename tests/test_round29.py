"""تست‌های راوند ۲۹ — بارگذاری تنبل چت (اصل وحید).

اجرا:
    python -m unittest discover -s tests -v

هر تست یک دیتابیس موقت تازه می‌سازد (set_db_path)، پس دیتابیس واقعی
دست نمی‌خورد و هیچ فراخوانی به مدل (LLM) نمی‌شود — همه‌چیز قطعی است.
فقط کلاس MedDbPerfTest روی /tmp/demo-med.db (۵۰۰۰ تجهیز) کار می‌کند و
اگر آن فایل نباشد، skip می‌شود.

ایده راوند ۲۹: چت تازه بدون کانتکس هیچ‌چیز را از قبل لود نمی‌کند؛ با
هر پیام، از روی حرف کاربر فهمیده می‌شود درباره چه چیزی حرف می‌زند و
فقط همان داده/ابزارها می‌آیند (lookup ایندکس‌دار، نه خواندن کل جدول).
"""
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import chat, config, store, tool_select, tools, vehicle_context, workflow
from maintenance.chat import SYSTEM_PROMPT, chat_one_turn

MED_DB = "/tmp/demo-med.db"


def _fake_message(content=None, tool_calls=None):
    """پیام جعلی مدل: content و/یا tool_calls، با model_dump."""
    message = SimpleNamespace(content=content, tool_calls=tool_calls)

    def model_dump(exclude_none=False):
        data = {"role": "assistant"}
        if content is not None or not exclude_none:
            data["content"] = content
        if tool_calls is not None:
            data["tool_calls"] = [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name,
                              "arguments": c.function.arguments}}
                for c in tool_calls
            ]
        return data

    message.model_dump = model_dump
    return message


def _fake_call(name, arguments, call_id="call-1"):
    """یک tool_call جعلی با آرگومان‌های JSON."""
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(
            arguments, ensure_ascii=False)),
    )


def _fake_response(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _raise_full_scan(*args, **kwargs):
    raise AssertionError("خواندن کل جدول در مسیر چت ممنوع است (راوند ۲۹)")


class DetectPlateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle("12ب345-11", "سمند LX", "سواری")
        store.add_vehicle("123", "سمند LX", "سواری")
        store.add_vehicle("456", "پراید", "سواری")
        store.add_vehicle("33الف189-85", "پژو 206", "سواری")

    def tearDown(self):
        self.tmp.cleanup()

    def test_official_plate_in_sentence(self):
        """پلاک رسمی در جمله پیدا می‌شود."""
        self.assertEqual(
            tool_select.detect_plate("سوابق پلاک 12ب345-11 را بگو"), "12ب345-11")

    def test_persian_digits(self):
        """پلاک با ارقام فارسی هم پیدا می‌شود."""
        self.assertEqual(
            tool_select.detect_plate("سوابق پلاک ۱۲ب۳۴۵-۱۱ را بگو"), "12ب345-11")

    def test_dashless_query_finds_dashed_plate(self):
        """پلاک بی‌خط، خودروی خط‌دار را پیدا می‌کند (مثل get_vehicle)."""
        self.assertEqual(
            tool_select.detect_plate("پلاک 12ب34511 را نشان بده"), "12ب345-11")

    def test_numeric_plate(self):
        """پلاک فقط‌عددی («123» واقعی وحید) پیدا می‌شود."""
        self.assertEqual(tool_select.detect_plate("پلاک 123"), "123")
        self.assertEqual(tool_select.detect_plate("پلاک 456"), "456")

    def test_unknown_plate_returns_none(self):
        """پلاک ثبت‌نشده None می‌دهد (نه حدس)."""
        self.assertIsNone(tool_select.detect_plate("پلاک 999 را بگو"))
        self.assertIsNone(tool_select.detect_plate("پلاک 12ب345-99 را بگو"))

    def test_greeting_returns_none(self):
        """سلام پلاک ندارد."""
        self.assertIsNone(tool_select.detect_plate("سلام"))

    def test_longest_wins(self):
        """اگر چند پلاک در پیام باشد، بلندترین برنده است."""
        self.assertEqual(
            tool_select.detect_plate("پلاک 12ب345-11 است"), "12ب345-11")
        # راوند ۶۵: زیررشته دیگر پلاک نیست — «1234» توکن کامل است و
        # پلاک «123» از دلش درنمی‌آید (همین زیررشته‌سازی «250 هزار»
        # را پلاک «50» می‌کرد و موضوع بحث را می‌دزدید).
        self.assertIsNone(tool_select.detect_plate("پلاک 1234 است"))

    def test_space_separated_plate(self):
        """پلاک با فاصله بین بخش‌ها هم پیدا می‌شود."""
        self.assertEqual(
            tool_select.detect_plate("پلاک 12 ب 345 - 11"), "12ب345-11")

    def test_never_calls_list_vehicles(self):
        """detect_plate هیچ‌وقت کل جدول تجهیزها را نمی‌خواند (گارد راوند ۲۹)."""
        with patch.object(store, "list_vehicles", _raise_full_scan), \
             patch.object(store, "latest_readiness_by_plate", _raise_full_scan):
            self.assertIsNone(tool_select.detect_plate("سلام"))
            self.assertEqual(
                tool_select.detect_plate("سوابق پلاک 12ب345-11 را بگو"),
                "12ب345-11")
            self.assertEqual(tool_select.detect_plate("پلاک 123"), "123")

    def test_explicit_list_keeps_old_behavior(self):
        """اگر لیست صریحاً داده شد، تطابق زیررشته‌ای قدیمی روی همان لیست است."""
        self.assertEqual(
            tool_select.detect_plate("پلاک 123", plates=["123", "456"]), "123")
        self.assertIsNone(tool_select.detect_plate("سلام", plates=["123"]))


class LazyToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        workflow.register_evaluation_step("123", "موتور", "ارزیابی موتور")

    def tearDown(self):
        self.tmp.cleanup()

    def _names(self, text, active_plate=None):
        messages = [{"role": "user", "content": text}]
        return tool_select.tool_names(
            tool_select.select_tools(messages, active_plate=active_plate))

    def test_greeting_gets_core_only(self):
        """سلام فقط core را می‌بیند: ۸ ابزار، نه جستجو، نه راه‌اندازی، نه مرحله."""
        names = self._names("سلام")
        self.assertEqual(set(names), set(tool_select.CORE_TOOLS))
        self.assertEqual(len(names), 8)

    def test_plate_message_gets_stage_tools_no_search(self):
        """پیام پلاک (مرحله ارزیابی): ابزار مرحله هست، جستجو و راه‌اندازی نیست."""
        names = self._names("برای پلاک 123 ارزیابی ثبت کن")
        self.assertIn("register_evaluation", names)
        self.assertIn("register_fault", names)
        # راوند ۶۶: تغییر یگان فقط با سرنخ یگان+عوض می‌آید.
        self.assertNotIn("set_equipment_unit", names)
        self.assertNotIn("search_evaluation", names)
        self.assertNotIn("register_garage", names)

    def test_report_request_gets_search(self):
        """«گزارش» ابزارهای جستجو را می‌آورد (build_report در core هست)."""
        names = self._names("گزارش تجهیزات را بده")
        self.assertIn("build_report", names)
        self.assertIn("search_evaluation", names)
        self.assertIn("search_repair_request", names)
        self.assertNotIn("register_garage", names)

    def test_setup_request_gets_setup(self):
        """«یک تعمیرگاه ثبت کن»: راه‌اندازی + جستجوی تعمیرگاه."""
        names = self._names("یک تعمیرگاه ثبت کن")
        self.assertIn("register_garage", names)
        self.assertIn("register_personnel", names)
        self.assertIn("add_mechanic_to_garage", names)
        self.assertIn("search_garage", names)

    def test_domain_without_verb_gets_search_only(self):
        """حوزه بدون فعل ثبت: فقط جستجوی همان حوزه، نه ثبت."""
        names = self._names("تعمیرگاه شهید همت کجاست؟")
        self.assertIn("search_garage", names)
        self.assertNotIn("register_garage", names)
        self.assertNotIn("register_personnel", names)

    def test_tracking_pattern_gets_search(self):
        """شماره رهگیری (REQ-001) ابزارهای جستجو را می‌آورد."""
        names = self._names("وضعیت درخواست REQ-001 چیست؟")
        self.assertIn("search_repair_request", names)
        self.assertIn("search_evaluation", names)
        # راوند ۵۸+۶۱: شماره رهگیری ابزار قدم و حذف/ویرایش همان رکورد را می‌آورد
        self.assertIn("delete_repair_request", names)
        self.assertIn("edit_repair_request", names)

    def test_zwnj_hint(self):
        """سرنخ با نیم‌فاصله (جست‌وجو) هم کار می‌کند."""
        names = self._names("جست‌وجوی خرابی‌های موتور")
        self.assertIn("search_evaluation", names)

    def test_give_verbs_are_search_hints(self):
        """«بده/بیاور/بگو» هم سرنخ جستجوست — «ارزیابی‌ها را بیاور»."""
        names = self._names("ارزیابی ها را بیاور")
        self.assertIn("search_evaluation", names)
        self.assertIn("build_report", names)
        names = self._names("خرابی های غیر عملیاتی را بده")
        self.assertIn("search_evaluation", names)
        self.assertEqual(len(names), 14)  # core ‏۸ + جستجو ۶

    def test_plate_plus_history_gets_stage_and_search(self):
        """«سوابق پلاک 123»: هم ابزار مرحله، هم جستجو."""
        names = self._names("سوابق پلاک 123 را بگو")
        self.assertIn("register_evaluation", names)
        self.assertIn("search_evaluation", names)

    def test_session_plate_keeps_stage_tools(self):
        """پلاک سشن (بدون پلاک در پیام) هم ابزار مرحله را می‌آورد."""
        names = self._names("ادامه بده", active_plate="123")
        self.assertIn("register_evaluation", names)

    def test_kill_switch_off_returns_all(self):
        """TOOL_SELECTION=off همه ۳۰ ابزار را برمی‌گرداند."""
        with patch.object(config, "TOOL_SELECTION", "off"):
            names = self._names("سلام")
        self.assertEqual(len(names), len(tools.TOOLS))


class ChatPathAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        workflow.register_equipment_step("123", "سمند LX", unit="یگان اصفهان")
        self.ev = workflow.register_evaluation_step(
            "123", "موتور", "ارزیابی موتور")["tracking"]

    def tearDown(self):
        self.tmp.cleanup()

    def _patch_big_lists(self):
        """همه خواندن‌های کل‌جدول را به خطا تبدیل کن (گارد راوند ۲۹)."""
        return (
            patch.object(store, "list_vehicles", _raise_full_scan),
            patch.object(store, "list_evaluations", _raise_full_scan),
            patch.object(store, "list_faults", _raise_full_scan),
            patch.object(store, "list_requests", _raise_full_scan),
            patch.object(store, "list_work_orders", _raise_full_scan),
            patch.object(store, "latest_readiness_by_plate", _raise_full_scan),
        )

    def test_current_stage_never_scans(self):
        """مرحله فعلی خودرو بدون خواندن کل جدول حساب می‌شود."""
        patches = self._patch_big_lists()
        for p in patches:
            p.start()
        try:
            stage = workflow.current_stage("123")
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(stage["stage_key"], "evaluation")

    def test_refresh_never_scans(self):
        """به‌روزرسانی کانتکس خودرو بدون خواندن کل جدول انجام می‌شود."""
        patches = self._patch_big_lists()
        for p in patches:
            p.start()
        try:
            row = vehicle_context.refresh_vehicle_context("123")
        finally:
            for p in patches:
                p.stop()
        self.assertIsNotNone(row)
        self.assertIn("1 ارزیابی", row["summary"])

    def test_search_tools_never_scan(self):
        """هر چهار جستجوی چت بدون خواندن کل جدول کار می‌کنند."""
        patches = self._patch_big_lists()
        for p in patches:
            p.start()
        try:
            self.assertIn("پلاک: 123", tools.search_vehicle("123"))
            self.assertIn("پیدا نشد", tools.search_repair_request("REQ-999"))
            self.assertIn("ارزیابی‌ای پیدا نشد", tools.search_evaluation("EV-999"))
            self.assertIn("حکم کاری پیدا نشد", tools.search_work_order("WO-999"))
        finally:
            for p in patches:
                p.stop()

    def test_chat_turn_never_scans(self):
        """یک دور کامل چت (دو خرابی → یک تاییدیه) بدون خواندن کل جدول."""
        patches = self._patch_big_lists()
        for p in patches:
            p.start()
        try:
            with patch.object(chat, "ask") as mock_ask:
                mock_ask.side_effect = [
                    _fake_response(_fake_message(tool_calls=[
                        _fake_call("register_fault", {
                            "evaluation_id": self.ev,
                            "description": "نشتی روغن", "subsystem": "موتور",
                            "severity": "عملیاتی مشروط", "impact": 20,
                        }, call_id="fault-1"),
                        _fake_call("register_fault", {
                            "evaluation_id": self.ev,
                            "description": "صدای غیرعادی موتور", "subsystem": "موتور",
                            "severity": "عملیاتی مشروط", "impact": 20,
                        }, call_id="fault-2"),
                    ])),
                    # راوند ۴۸: دور دوم متن می‌دهد و حلقه بسته می‌شود.
                    _fake_response(_fake_message(content="خرابی‌ها ثبت شدند.")),
                ]
                result = chat_one_turn([
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": "برای پلاک 123 این دو خرابی را ثبت کن"},
                ], active_plate="123")
        finally:
            for p in patches:
                p.stop()
        self.assertIsNotNone(result["pending_confirmation"])
        self.assertEqual(len(result["pending_confirmation"]["faults"]), 2)

    def test_complete_work_order_auto_confirmation(self):
        """بستن حکم کار: خرابی باقی‌مانده به ارزیابی سیستمی می‌رود و تاییدیه می‌سازد."""
        flt1 = workflow.register_fault_step(
            self.ev, "خرابی سیلندر", "موتور")["tracking"]
        flt2 = workflow.register_fault_step(
            self.ev, "خرابی رادیاتور", "موتور")["tracking"]
        garage = store.add_garage("شهید همت", city="مشهد", unit="یگان اصفهان")
        person = store.add_personnel("علی", "رضایی", unit="یگان اصفهان",
                                     role="مکانیک", specialty="موتور",
                                     hourly_rate=200000, overtime_rate=300000)
        workflow.assign_mechanic_to_garage_step(garage["tracking"], person["code"])
        # درخواست فقط برای خرابی اول؛ دومی باید به ارزیابی سیستمی برود.
        pending = workflow.register_repair_request_step(self.ev, [flt1])
        req = workflow.confirm_repair_request_step(
            pending["confirmation_id"], True)["tracking"]
        # تایید مودال درخواست را ثبت و تایید کرده است (راوند ۵۲)
        wo = workflow.register_work_order_step(req, "شهید همت")["tracking"]
        # ارزیابی تازه بدون خرابی تا مرحله «حکم کار» شود (تا وقتی خرابی
        # بدون درخواست روی آخرین ارزیابی هست، مرحله «ثبت خرابی» است و
        # بستن حکم کار مجاز نیست).
        workflow.register_evaluation_step("123", "موتور", "ارزیابی دوم")
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.side_effect = [
                _fake_response(_fake_message(tool_calls=[
                    _fake_call("complete_work_order", {"work_order_id": wo}),
                ])),
                # راوند ۴۸: دور دوم متن می‌دهد و حلقه بسته می‌شود.
                _fake_response(_fake_message(content="حکم کار بسته شد.")),
            ]
            result = chat_one_turn([
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"حکم کار {wo} را ببند"},
            ], active_plate="123")
        self.assertIsNotNone(result["pending_confirmation"])
        self.assertEqual(len(result["pending_confirmation"]["faults"]), 1)
        self.assertIn("رادیاتور",
                      result["pending_confirmation"]["faults"][0]["description"])

    def test_next_tracking_caches_counter(self):
        """next_tracking شمارنده را در حافظه نگه می‌دارد و هر بار ستون را نمی‌خواند."""
        first = store.next_tracking("EV")
        self.assertEqual(first, "EV-002")  # EV-001 در setUp ساخته شد
        seed_flt = store.next_tracking("FLT")
        self.assertEqual(seed_flt, "FLT-001")
        with patch.object(store, "_max_suffix", _raise_full_scan):
            self.assertEqual(store.next_tracking("EV"), "EV-003")
            self.assertEqual(store.next_tracking("EV"), "EV-004")
            self.assertEqual(store.next_tracking("FLT"), "FLT-002")


@unittest.skipIf(not os.path.exists(MED_DB),
                 "دموی ۵۰۰۰ تجهیز نیست (/tmp/demo-med.db)")
class MedDbPerfTest(unittest.TestCase):
    """سرعت مسیر چت روی دموی ۵۰۰۰ تجهیز / ۶۲٬۴۴۸ ارزیابی (قبلاً ۰٫۱۵ ثانیه
    فقط برای detect_plate؛ روی دیتابیس واقعی ۱۰۰ برابر بدتر بود)."""

    @classmethod
    def setUpClass(cls):
        store.set_db_path(MED_DB)
        store.init_db()
        conn = sqlite3.connect(MED_DB)
        cls.plate = conn.execute(
            "SELECT plate FROM equipment LIMIT 1").fetchone()[0]
        conn.close()

    @classmethod
    def tearDownClass(cls):
        # مسیر دیتابیس را به یک دیتابیس موقت خالی برگردان تا تست‌های
        # بعدی (که خودشان set_db_path می‌کنند) تحت تاثیر نمانند.
        tmp = tempfile.mkdtemp()
        store.set_db_path(str(Path(tmp) / "test.db"))
        store.init_db()

    def test_detect_plate_greeting_is_milliseconds(self):
        """سلام: هیچ lookupای لازم نیست (قبلاً ۰٫۱۵ ثانیه)."""
        start = time.time()
        self.assertIsNone(tool_select.detect_plate("سلام"))
        self.assertLess(time.time() - start, 0.05)

    def test_detect_plate_with_real_plate(self):
        """پیام با پلاک واقعی: lookup ایندکس‌دار، میلی‌ثانیه‌ای."""
        start = time.time()
        found = tool_select.detect_plate(f"سوابق پلاک {self.plate} را بگو")
        self.assertEqual(found, self.plate)
        self.assertLess(time.time() - start, 0.1)

    def test_current_stage_fast(self):
        """مرحله فعلی یک پلاک روی دموی بزرگ، زیر ۰٫۱ ثانیه."""
        start = time.time()
        workflow.current_stage(self.plate)
        self.assertLess(time.time() - start, 0.1)

    def test_refresh_fast(self):
        """به‌روزرسانی کانتکس یک پلاک روی دموی بزرگ، زیر ۰٫۱ ثانیه."""
        start = time.time()
        vehicle_context.refresh_vehicle_context(self.plate)
        self.assertLess(time.time() - start, 0.1)

    def test_search_vehicle_fast(self):
        """جستجوی خودرو با پلاک و با نام، روی دموی بزرگ سریع است."""
        start = time.time()
        result = tools.search_vehicle(self.plate)
        self.assertIn(f"پلاک: {self.plate}", result)
        self.assertLess(time.time() - start, 0.5)
        start = time.time()
        result = tools.search_vehicle("سمند")
        self.assertIn("سمند", result)
        self.assertLess(time.time() - start, 2.0)

    def test_full_chat_turn_with_active_plate_fast(self):
        """یک دور کامل با پلاک فعال (همان سناریوی هنگ وحید)، زیر ۰٫۵ ثانیه."""
        with patch.object(chat, "ask") as mock_ask:
            mock_ask.return_value = _fake_response(
                _fake_message(content="سلام! چطور کمک کنم؟"))
            start = time.time()
            result = chat_one_turn([
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "وضعیت پلاک 123 چطور است؟"},
            ], active_plate=self.plate)
            elapsed = time.time() - start
        self.assertEqual(result["reply"], "سلام! چطور کمک کنم؟")
        self.assertLess(elapsed, 0.5)


if __name__ == "__main__":
    unittest.main()
