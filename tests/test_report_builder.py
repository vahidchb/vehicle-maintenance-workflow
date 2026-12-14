"""تست‌های گزارش‌ساز (راوند ۲۱) — فقط کتابخانه استاندارد.

اجرا:
    python -m unittest discover -s tests -v

هر تست یک دیتابیس موقت تازه می‌سازد (set_db_path)، پس دیتابیس واقعی
دست نمی‌خورد و هیچ فراخوانی به مدل (LLM) نمی‌شود — همه‌چیز قطعی است.
داده تستی: ۳ تجهیز، ۳ ارزیابی، ۳ خرابی، ۱ درخواست، ۱ حکم کار با
قطعه و دستمزد (جمع هزینه‌اش ۱٬۸۶۰٬۰۰۰ است — همان عدد سید نمایشی).
"""
import sys
import tempfile
import unittest
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import db, report_builder, store
from maintenance.report_builder import ReportError, normalize_spec


def _seed(conn):
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    conn.execute("INSERT INTO units (code, name) VALUES ('02', 'یگان تهران')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-1', '123', 'سمند LX', 'سواری', '01')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-2', '789', 'پراید', 'سواری', '01')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-3', '456', 'پژو', 'سواری', '02')")
    conn.execute("INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
                 " VALUES ('EV-1', (SELECT tracking FROM equipment WHERE plate='123'), '1405/09/01', 80, 'عملیاتی مشروط', '')")
    conn.execute("INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
                 " VALUES ('EV-2', (SELECT tracking FROM equipment WHERE plate='789'), '1405/09/02', 29, 'غیر عملیاتی', '')")
    conn.execute("INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
                 " VALUES ('EV-3', (SELECT tracking FROM equipment WHERE plate='123'), '1405/09/05', 100, 'عملیاتی', '')")
    conn.execute("INSERT INTO faults (tracking, evaluation_id, description, subsystem, status, severity, impact)"
                 " VALUES ('FLT-1', 'EV-1', 'ترمز نمی‌گیرد', 'ترمز', 'باز', 'غیر عملیاتی', 70)")
    conn.execute("INSERT INTO faults (tracking, evaluation_id, description, subsystem, status, severity, impact)"
                 " VALUES ('FLT-2', 'EV-1', 'لاستیک ساییده', 'چرخ', 'باز', 'عملیاتی مشروط', 20)")
    conn.execute("INSERT INTO faults (tracking, evaluation_id, description, subsystem, status, severity, impact)"
                 " VALUES ('FLT-3', 'EV-2', 'موتور روشن نمی‌شود', 'موتور', 'باز', 'غیر عملیاتی', 71)")
    conn.execute("INSERT INTO garages (tracking, name, city, province, unit_code)"
                 " VALUES ('GRG-1', 'شهید همت', 'مشهد', 'خراسان رضوی', '01')")
    conn.execute("INSERT INTO personnel (code, first_name, last_name, hourly_rate, overtime_rate, active)"
                 " VALUES ('PER-1', 'علی', 'رضایی', 200000, 300000, 1)")
    conn.execute("INSERT INTO personnel (code, first_name, last_name, hourly_rate, overtime_rate, active)"
                 " VALUES ('PER-2', 'حسن', 'محمدی', 180000, 270000, 1)")
    conn.execute("INSERT INTO repair_requests (tracking, evaluation_id, description, status, date)"
                 " VALUES ('REQ-1', 'EV-2', '', 'تایید شده', '1405/09/03')")
    conn.execute("INSERT INTO request_faults (request_id, fault_id) VALUES ('REQ-1', 'FLT-3')")
    conn.execute("INSERT INTO work_orders (tracking, request_id, shop, parts, status, garage_id, date, end_date)"
                 " VALUES ('WO-1', 'REQ-1', '', '', 'بسته شده', 'GRG-1', '1405/09/04', '1405/09/06')")
    conn.execute("INSERT INTO work_order_parts (work_order_id, part_name, quantity, unit_price)"
                 " VALUES ('WO-1', 'لاستیک بارز', 1, 1500000)")
    conn.execute("INSERT INTO work_order_mechanics (work_order_id, personnel_code, hours_normal, hours_overtime)"
                 " VALUES ('WO-1', 'PER-2', 2, 0)")


class ReportBuilderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        with db.connect() as conn:
            _seed(conn)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, entity, filters=None, **kw):
        # راوند ۳۳: build_report ردیف نمی‌خواند — ردیف‌ها از iter_report_rows
        # (همان SQL نما + مرتب‌سازی) می‌آیند و total از COUNT.
        spec = {"entity": entity, "filters": filters or [], **kw}
        rows = [row for chunk in report_builder.iter_report_rows(spec)
                for row in chunk]
        total = report_builder.count_report_rows(spec)
        return {"rows": rows, "total": total, "truncated": False}

    def _plates(self, result):
        return [row["plate"] for row in result["rows"]]

    # --- مورد اصلی که گزارش‌ساز برایش ساخته شد ---
    def test_equipment_readiness_below_50(self):
        result = self._run("equipment", [
            {"field": "readiness", "op": "lt", "value": 50}])
        self.assertEqual(self._plates(result), ["789"])
        self.assertEqual(result["rows"][0]["readiness"], 29)
        self.assertEqual(result["total"], 1)

    def test_equipment_unit_and_readiness_combined(self):
        result = self._run("equipment", [
            {"field": "unit", "op": "eq", "value": "یگان اصفهان"},
            {"field": "readiness", "op": "lt", "value": 50}])
        self.assertEqual(self._plates(result), ["789"])

    def test_equipment_name_contains_and_latest_evaluation(self):
        # نام شامل «سمند» + آخرین ارزیابی‌اش ۱۰۰٪ است (EV-3)، نه ۸۰٪ قدیمی
        result = self._run("equipment", [
            {"field": "name", "op": "contains", "value": "سمند"}])
        self.assertEqual(self._plates(result), ["123"])
        self.assertEqual(result["rows"][0]["readiness"], 100)
        self.assertEqual(result["rows"][0]["eval_date"], "1405/09/05")

    def test_equipment_eval_date_range(self):
        result = self._run("equipment", [
            {"field": "eval_date", "op": "ge", "value": "1405/09/05"}])
        self.assertEqual(self._plates(result), ["123"])

    def test_equipment_no_evaluation_is_not_below_50(self):
        # تجهیز بدون ارزیابی آمادگی NULL دارد؛ مقایسه با NULL نادرست است،
        # پس در «زیر ۵۰٪» نمی‌آید (نامعلوم است، نه زیر ۵۰).
        with db.connect() as conn:
            conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                         " VALUES ('EQ-4', '999', 'پارس', 'سواری', '01')")
        result = self._run("equipment", [
            {"field": "readiness", "op": "lt", "value": 50}])
        self.assertEqual(self._plates(result), ["789"])

    def test_persian_digits_plate(self):
        result = self._run("equipment", [
            {"field": "plate", "op": "eq", "value": "۷۸۹"}])
        self.assertEqual(self._plates(result), ["789"])

    # --- ارزیابی‌ها و خرابی‌ها ---
    def test_evaluations_date_range(self):
        result = self._run("evaluations", [
            {"field": "date", "op": "ge", "value": "1405/09/01"},
            {"field": "date", "op": "le", "value": "1405/09/02"}])
        self.assertEqual(
            [row["tracking"] for row in result["rows"]], ["EV-1", "EV-2"])

    def test_faults_description_contains(self):
        result = self._run("faults", [
            {"field": "description", "op": "contains", "value": "ترمز"}])
        self.assertEqual(
            [row["tracking"] for row in result["rows"]], ["FLT-1"])

    def test_faults_severity_and_impact(self):
        result = self._run("faults", [
            {"field": "severity", "op": "eq", "value": "غیر عملیاتی"},
            {"field": "impact", "op": "ge", "value": 70}])
        self.assertEqual(
            [row["tracking"] for row in result["rows"]], ["FLT-1", "FLT-3"])

    # --- درخواست‌ها و حکم کارها ---
    def test_requests_by_date(self):
        result = self._run("requests", [
            {"field": "date", "op": "eq", "value": "1405/09/03"}])
        self.assertEqual(
            [row["tracking"] for row in result["rows"]], ["REQ-1"])
        self.assertIn("موتور روشن نمی‌شود", result["rows"][0]["faults"])

    def test_work_orders_total_cost_matches_store(self):
        # جمع هزینه در SQL باید با store.work_order_cost یکی باشد:
        # قطعه ۱٬۵۰۰٬۰۰۰ + دستمزد ۲ ساعت × ۱۸۰٬۰۰۰ = ۱٬۸۶۰٬۰۰۰
        self.assertEqual(store.work_order_cost("WO-1")["total"], 1860000)
        result = self._run("work_orders", [
            {"field": "garage", "op": "eq", "value": "شهید همت"},
            {"field": "total_cost", "op": "ge", "value": 1800000}])
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["rows"][0]["total_cost"], 1860000)

    def test_work_orders_cost_below_threshold_is_empty(self):
        result = self._run("work_orders", [
            {"field": "total_cost", "op": "lt", "value": 1000000}])
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["total"], 0)

    # --- مرتب‌سازی و سقف ---
    def test_sort_by_readiness_asc(self):
        result = self._run("equipment", sort_by="readiness", sort_dir="asc")
        self.assertEqual(self._plates(result), ["789", "123", "456"])

    def test_limit_is_capped_by_normalize_spec(self):
        # راوند ۳۳: limit دیگر در چت کاربردی ندارد (ردیف نشان داده نمی‌شود)،
        # ولی spec هنوز اعتبارسنجی می‌شود — سقف ۲۰۰ و پیش‌فرض ۵۰.
        self.assertEqual(
            normalize_spec({"entity": "equipment", "limit": 500})["limit"], 200)
        self.assertEqual(
            normalize_spec({"entity": "equipment"})["limit"], 50)

    def test_empty_result(self):
        result = self._run("equipment", [
            {"field": "name", "op": "eq", "value": "خودرویی که نیست"}])
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["total"], 0)
        summary = report_builder.build_report_summary(
            {"entity": "equipment",
             "filters": [{"field": "name", "op": "eq",
                          "value": "خودرویی که نیست"}]})
        self.assertEqual(
            report_builder.format_report_summary(summary), "تجهیزها — 0 ردیف")

    # --- متن نمایشی (راوند ۳۳: فقط یک خط) ---
    def test_format_summary_is_one_line_label(self):
        summary = report_builder.build_report_summary(
            {"entity": "equipment",
             "filters": [{"field": "readiness", "op": "lt", "value": 50}]})
        text = report_builder.format_report_summary(summary)
        self.assertEqual(text, "تجهیزها — 1 ردیف")
        self.assertNotIn("آمادگی", text)
        self.assertNotIn("ستون", text)
        self.assertNotIn("789", text)

    # --- خطاها و امنیت ---
    def test_unknown_entity(self):
        with self.assertRaises(ReportError):
            normalize_spec({"entity": "nope"})

    def test_unknown_field(self):
        with self.assertRaises(ReportError):
            normalize_spec({"entity": "equipment",
                            "filters": [{"field": "nope", "op": "eq", "value": "x"}]})

    def test_unknown_op(self):
        with self.assertRaises(ReportError):
            normalize_spec({"entity": "equipment",
                            "filters": [{"field": "plate", "op": "like", "value": "x"}]})

    def test_contains_on_number_field(self):
        with self.assertRaises(ReportError):
            normalize_spec({"entity": "equipment",
                            "filters": [{"field": "readiness", "op": "contains", "value": "5"}]})

    def test_non_numeric_value_for_number(self):
        with self.assertRaises(ReportError):
            normalize_spec({"entity": "equipment",
                            "filters": [{"field": "readiness", "op": "lt", "value": "کم"}]})

    def test_bad_date_value(self):
        with self.assertRaises(ReportError):
            normalize_spec({"entity": "equipment",
                            "filters": [{"field": "eval_date", "op": "ge", "value": "دیروز"}]})

    def test_limit_clamped_to_200(self):
        spec = normalize_spec({"entity": "equipment", "limit": 9999})
        self.assertEqual(spec["limit"], 200)

    def test_sql_injection_value_is_literal(self):
        result = self._run("equipment", [
            {"field": "plate", "op": "contains", "value": "' OR '1'='1"}])
        self.assertEqual(result["rows"], [])
        # جدول‌ها سر جایشان هستند — هیچ DROP/DELETEای اجرا نشده
        with db.connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0]
        self.assertEqual(count, 3)


if __name__ == "__main__":
    unittest.main()
