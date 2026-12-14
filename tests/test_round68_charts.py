"""تست راوند ۶۸ — گزارش نموداری رنگی قابل دانلود.

درخواست وحید: «قابلیت دانلود گزارش های نمودار های مختلف هم بهش اضافه
کن بر اساس داده ها و خواسته ی کاربر اون گزارش نموداری ساخته بشه رنگی
و خوشگل و دانلود بشه».

پوشش: تجمیع درست روی داده سیدشده (هزینه تعمیرگاه، سهم وضعیت، خرابی
ماهانه، آمادگی یگان، انباشته)، PNG/PDF واقعی، بُعد/سنجه نامعتبر با
خطای فارسی، مسیریابی «نمودار هزینه تعمیرگاه‌ها رو بساز» و ابزار
build_chart در دیسپچ.
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from maintenance import chart_report, db, store, tool_select, tools
from maintenance.chart_report import ChartError


def _seed(conn):
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    conn.execute("INSERT INTO units (code, name) VALUES ('02', 'یگان تهران')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-1', '123', 'سمند', 'سواری', '01')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-2', '789', 'پراید', 'سواری', '01')")
    conn.execute("INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
                 " VALUES ('EQ-3', '456', 'پژو', 'سواری', '02')")
    conn.execute("INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
                 " VALUES ('EV-1', 'EQ-1', '1405/08/01', 80, 'عملیاتی مشروط', '')")
    conn.execute("INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
                 " VALUES ('EV-2', 'EQ-2', '1405/09/02', 29, 'غیر عملیاتی', '')")
    conn.execute("INSERT INTO evaluations (tracking, equipment_id, date, readiness, status, summary)"
                 " VALUES ('EV-3', 'EQ-3', '1405/09/05', 100, 'عملیاتی', '')")
    conn.execute("INSERT INTO faults (tracking, evaluation_id, description, subsystem, status, severity, impact)"
                 " VALUES ('FLT-1', 'EV-1', 'ترمز', 'ترمز', 'باز', 'غیر عملیاتی', 70)")
    conn.execute("INSERT INTO faults (tracking, evaluation_id, description, subsystem, status, severity, impact)"
                 " VALUES ('FLT-2', 'EV-1', 'لاستیک', 'چرخ', 'باز', 'عملیاتی مشروط', 20)")
    conn.execute("INSERT INTO faults (tracking, evaluation_id, description, subsystem, status, severity, impact)"
                 " VALUES ('FLT-3', 'EV-2', 'موتور', 'موتور', 'باز', 'غیر عملیاتی', 71)")
    conn.execute("INSERT INTO garages (tracking, name, city, province, unit_code)"
                 " VALUES ('GRG-1', 'شهید همت', 'مشهد', 'خراسان رضوی', '01')")
    conn.execute("INSERT INTO garages (tracking, name, city, province, unit_code)"
                 " VALUES ('GRG-2', 'مرکزی', 'تهران', 'تهران', '02')")
    conn.execute("INSERT INTO personnel (code, first_name, last_name, hourly_rate, overtime_rate, active)"
                 " VALUES ('PER-1', 'علی', 'رضایی', 200000, 300000, 1)")
    conn.execute("INSERT INTO repair_requests (tracking, evaluation_id, description, status, date)"
                 " VALUES ('REQ-1', 'EV-2', '', 'تایید شده', '1405/09/03')")
    conn.execute("INSERT INTO repair_requests (tracking, evaluation_id, description, status, date)"
                 " VALUES ('REQ-2', 'EV-1', '', 'تایید شده', '1405/08/03')")
    conn.execute("INSERT INTO work_orders (tracking, request_id, shop, parts, status, garage_id, date, end_date)"
                 " VALUES ('WO-1', 'REQ-1', '', '', 'بسته شده', 'GRG-1', '1405/09/04', '1405/09/06')")
    conn.execute("INSERT INTO work_orders (tracking, request_id, shop, parts, status, garage_id, date, end_date)"
                 " VALUES ('WO-2', 'REQ-2', '', '', 'بسته شده', 'GRG-2', '1405/08/04', '1405/08/06')")
    conn.execute("INSERT INTO work_order_parts (work_order_id, part_name, quantity, unit_price)"
                 " VALUES ('WO-1', 'لاستیک', 1, 1500000)")
    conn.execute("INSERT INTO work_order_parts (work_order_id, part_name, quantity, unit_price)"
                 " VALUES ('WO-2', 'فیلتر', 2, 250000)")
    conn.execute("INSERT INTO work_order_mechanics (work_order_id, personnel_code, hours_normal, hours_overtime)"
                 " VALUES ('WO-1', 'PER-1', 2, 0)")


class ChartTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        with db.connect() as conn:
            _seed(conn)

    def tearDown(self):
        self.tmp.cleanup()

    def test_garage_cost_bar_aggregation(self):
        data = chart_report.aggregate({
            "chart_type": "bar", "entity": "work_orders",
            "dimension": "garage", "measure": "sum:total_cost",
            "title": "هزینه تعمیرگاه‌ها"})
        # شهید همت: قطعه ۱٫۵م + دستمزد ۲×۲۰۰هزار = ۱٫۹م؛ مرکزی: ۵۰۰هزار.
        self.assertEqual(data["labels"], ["شهید همت", "مرکزی"])
        self.assertEqual(data["series"][0]["values"], [1900000, 500000])
        self.assertEqual(data["total"], 2400000)

    def test_status_donut_and_unit_readiness(self):
        data = chart_report.aggregate({
            "chart_type": "donut", "entity": "equipment",
            "dimension": "status", "measure": "count"})
        self.assertEqual(sorted(data["labels"]),
                         sorted(["عملیاتی", "عملیاتی مشروط", "غیر عملیاتی"]))
        self.assertEqual(data["total"], 3)
        data = chart_report.aggregate({
            "chart_type": "bar", "entity": "equipment",
            "dimension": "unit", "measure": "avg:readiness"})
        by_unit = dict(zip(data["labels"], data["series"][0]["values"]))
        self.assertEqual(by_unit["یگان اصفهان"], 54.5)  # (80+29)/2
        self.assertEqual(by_unit["یگان تهران"], 100)

    def test_faults_by_month_line_and_stacked(self):
        data = chart_report.aggregate({
            "chart_type": "line", "entity": "faults",
            "dimension": "month", "measure": "count"})
        self.assertEqual(data["labels"], ["1405/08", "1405/09"])
        self.assertEqual(data["series"][0]["values"], [2, 1])
        data = chart_report.aggregate({
            "chart_type": "stacked_bar", "entity": "faults",
            "dimension": "month", "series": "severity",
            "measure": "count"})
        names = {s["name"]: s["values"] for s in data["series"]}
        self.assertEqual(names["غیر عملیاتی"], [1, 1])
        self.assertEqual(names["عملیاتی مشروط"], [1, 0])

    def test_png_and_pdf_produced(self):
        spec = {"chart_type": "bar", "entity": "work_orders",
                "dimension": "garage", "measure": "sum:total_cost",
                "title": "هزینه تعمیرگاه‌ها"}
        png = chart_report.render_png(spec)
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertGreater(len(png), 10000)
        pdf = chart_report.make_chart_pdf(spec)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 10000)

    def test_invalid_dimension_and_measure_persian_error(self):
        with self.assertRaises(ChartError) as ctx:
            chart_report.aggregate({
                "chart_type": "bar", "entity": "work_orders",
                "dimension": "salary", "measure": "count"})
        self.assertIn("بُعد", str(ctx.exception))
        with self.assertRaises(ChartError):
            chart_report.aggregate({
                "chart_type": "bar", "entity": "work_orders",
                "dimension": "garage", "measure": "sum:garage"})
        with self.assertRaises(ChartError):
            chart_report.aggregate({
                "chart_type": "stacked_bar", "entity": "faults",
                "dimension": "month", "measure": "count"})

    def test_tool_dispatch_and_routing(self):
        tools.clear_build_chart_entries()
        result = tools.run_tool("build_chart", (
            '{"chart_type": "bar", "entity": "work_orders",'
            ' "dimension": "garage", "measure": "sum:total_cost",'
            ' "title": "هزینه تعمیرگاه‌ها"}'))
        self.assertIn("هزینه تعمیرگاه‌ها", result)
        entries = tools.last_build_chart_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["spec"]["dimension"], "garage")
        names = tool_select.tool_names(tool_select.select_tools(
            [{"role": "user",
              "content": "نمودار هزینه تعمیرگاه‌ها رو بساز"}]))
        self.assertIn("build_chart", names)
        names = tool_select.tool_names(tool_select.select_tools(
            [{"role": "user", "content": "سلام"}]))
        self.assertNotIn("build_chart", names)


if __name__ == "__main__":
    unittest.main()
