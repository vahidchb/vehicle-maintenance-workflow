"""تست‌های راوند ۳۴ — دیدن کوئری‌ها + بازبینی و بهینه‌سازی مدل پیش از اجرا.

اجرا:
    python -m unittest discover -s tests -v

قانون وحید (۲۰۲۶-۱۲-۰۲): «یه تابع یا تول اضافه کنی که کویری ها رو
قبل از اجرا تو دیتابیس بره خوده مدل بررسی کنه و کاملا بهینه کنه بدونه
اینکه به بیزینس و خواسته طرف دستی ببره» — پس: (۱) هر کوئری مسیر
گزارش/سرچ با SQL و زمان و ردیف و نقشه اجرا لاگ می‌شود (کنسول بک‌اند +
GET /api/debug/queries)؛ (۲) پیش از اجرای کوئری گزارش، مدل آن را
بازبینی و بهینه می‌کند — فقط با همان فیلترها/ستون‌ها/ترتیب، بدون تغییر
معنا؛ اگر بهینه رد شد یا خطا داد، کوئری اصلی اجرا می‌شود.

مدل واقعی در سندباکس نیست — بازبینی با ask_fn جعلی تست می‌شود
(مدل جعلی R2: MAX(rowid) همبسته را به GROUP BY تبدیل می‌کند).
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import (config, db, query_log, query_optimizer,
                         report_builder, store)

SLOW_SPEC = {
    "entity": "equipment",
    "filters": [
        {"field": "status", "op": "eq", "value": "عملیاتی مشروط"},
        {"field": "readiness", "op": "gt", "value": 70},
    ],
}

# تکه همبسته‌ای که بازنویسی R2 حذفش می‌کند — با \s+ تا جای خط/فاصله فرقی نکند.
_CORRELATED = re.compile(
    r"LEFT JOIN evaluations ev ON ev\.rowid = \(\s*"
    r"SELECT MAX\(rowid\) FROM evaluations\s*"
    r"WHERE equipment_id = e\.tracking\)",
    re.DOTALL)
_R2_JOINS = (
    "LEFT JOIN (SELECT equipment_id, MAX(rowid) AS rid FROM evaluations "
    "GROUP BY equipment_id) latest ON latest.equipment_id = e.tracking\n"
    "            LEFT JOIN evaluations ev ON ev.rowid = latest.rid")


def _stub_optimize_r2(messages):
    """مدل جعلی: SQL را از پرامپت کاربر دربیاور و بازنویسی R2 را بده."""
    user_text = messages[1]["content"]
    match = re.search(r"کوئری:\n(.*?)\nستون‌های خروجی", user_text, re.DOTALL)
    sql = match.group(1)
    new = _CORRELATED.sub(_R2_JOINS, sql)
    assert new != sql, "stub: تکه همبسته در کوئری پیدا نشد"
    return new


def _seed_slow_case(conn):
    """۱۰ خودرو؛ هر کدام ۲ ارزیابی — آخری ملاک است. ۵ تای فرد
    «عملیاتی مشروط» با آمادگی ۹۵ هستند و در فیلتر می‌افتند."""
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    for i in range(1, 11):
        plate = f"P-{i:02d}"
        conn.execute(
            "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
            " VALUES (?, ?, ?, 'سواری', '01')",
            (f"EQ-{i:03d}", plate, f"خودرو {i}"))
        conn.execute(
            "INSERT INTO evaluations (tracking, equipment_id, date, readiness,"
            " status, summary) VALUES (?, (SELECT tracking FROM equipment WHERE plate=?), '1405/09/01', 40,"
            " 'غیر عملیاتی', '')",
            (f"EV-{i:03d}A", plate))
        readiness = 95 if i % 2 == 1 else 60
        status = "عملیاتی مشروط" if i % 2 == 1 else "عملیاتی"
        conn.execute(
            "INSERT INTO evaluations (tracking, equipment_id, date, readiness,"
            " status, summary) VALUES (?, (SELECT tracking FROM equipment WHERE plate=?), '1405/09/02', ?, ?, '')",
            (f"EV-{i:03d}B", plate, readiness, status))
        conn.execute(
            "INSERT INTO faults (tracking, evaluation_id, description,"
            " subsystem, status, severity, impact)"
            " VALUES (?, ?, 'خرابی تست', 'موتور', 'باز',"
            " 'عملیاتی مشروط', 5)",
            (f"FLT-{i:03d}", f"EV-{i:03d}B"))


def _all_rows(spec):
    """همه ردیف‌های iter_report_rows — ژنراتور دسته‌دسته می‌دهد، صافش کن."""
    return [row for chunk in report_builder.iter_report_rows(spec)
            for row in chunk]


class Round34Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        query_log.clear()
        query_optimizer.clear_cache()
        query_optimizer.review_calls = 0

    def tearDown(self):
        query_optimizer.clear_cache()
        self.tmp.cleanup()

    def _core(self):
        """کوئری هسته مورد کند وحید + ستون‌ها + پارامترها."""
        spec = report_builder.normalize_spec(SLOW_SPEC)
        view = report_builder._view(spec["entity"])
        core_sql, params = report_builder._core_sql(spec, view["sql"])
        columns = [c["key"] for c in view["columns"]]
        return core_sql, columns, params

    # (الف) لاگ کوئری: SQL + زمان + ردیف + نقشه اجرا
    def test_a_query_log_records_sql_ms_rows_plan(self):
        """count_report_rows یک ورودی لاگ با SQL و ms و rows و plan می‌سازد."""
        with db.connect() as conn:
            _seed_slow_case(conn)
        with patch.object(config, "QUERY_REVIEW", "off"):
            self.assertEqual(report_builder.count_report_rows(SLOW_SPEC), 5)
        entries = query_log.recent(10)
        self.assertTrue(entries)
        entry = entries[0]
        self.assertIn("SELECT COUNT(*)", entry["sql"])
        self.assertIn("عملیاتی مشروط", [str(p) for p in entry["params"]])
        self.assertGreaterEqual(entry["ms"], 0)
        self.assertEqual(entry["rows"], 1)
        self.assertTrue(entry["plan"])
        self.assertEqual(entry["kind"], "select")
        self.assertIn("report_builder", entry["source"])
        self.assertTrue(entry["ts"])

    def test_a_ring_buffer_bounded_to_100(self):
        """حلقه فقط ۱۰۰ ورودی آخر را نگه می‌دارد."""
        for i in range(105):
            query_log.record(f"SELECT {i}", (), ms=0.0, rows=0)
        self.assertEqual(len(query_log.recent(200)), 100)
        self.assertEqual(query_log.recent(1)[0]["sql"], "SELECT 104")

    # (ب) اندپوینت دیباگ
    def test_b_debug_endpoint_returns_recent_queries(self):
        """GET /api/debug/queries آخرین کوئری‌ها را با sql/ms/rows/plan می‌دهد."""
        with db.connect() as conn:
            _seed_slow_case(conn)
        with patch.object(config, "QUERY_REVIEW", "off"):
            report_builder.count_report_rows(SLOW_SPEC)
        with TestClient(api_module.app) as client:
            resp = client.get("/api/debug/queries?limit=5")
        self.assertEqual(resp.status_code, 200)
        queries = resp.json()["queries"]
        self.assertTrue(queries)
        first = queries[0]
        for key in ("sql", "params", "ms", "rows", "plan", "ts", "source"):
            self.assertIn(key, first)
        # ورود به TestClient چرخه عمر اپ را می‌چرخاند و seed_demo_data
        # (list_vehicles + latest_readiness_by_plate) را هم لاگ می‌کند،
        # پس COUNT را جستجو می‌کنیم، نه اینکه فرض کنیم تازه‌ترین است.
        counts = [q for q in queries if "SELECT COUNT(*)" in q["sql"]]
        self.assertTrue(counts)
        self.assertIn("عملیاتی مشروط",
                      [str(p) for p in counts[0]["params"]])
        # حد limit به ۱۰۰ بسته می‌شود
        with TestClient(api_module.app) as client:
            resp = client.get("/api/debug/queries?limit=500")
        self.assertLessEqual(len(resp.json()["queries"]), 100)

    # (ج) راوند ۴۴ — هسته گزارش همان SQL اصلی است: «sql_fast»
    # حذف شد؛ _deterministic_core همان «sql» را برای COUNT و ردیف‌ها
    # می‌دهد (core == original، optimized=False) و تست ردیف‌به‌ردیفِ
    # کامل در test_round42 است.
    def test_c_report_core_is_original_sql(self):
        """هسته گزارش: COUNT و ردیف‌ها دقیقاً کوئری اصلی (۵ ردیف، همان ترتیب)."""
        with db.connect() as conn:
            _seed_slow_case(conn)
        spec = report_builder.normalize_spec(SLOW_SPEC)
        view = report_builder._view(spec["entity"])
        order_sql = report_builder._order_sql(spec)
        core, params, original = report_builder._deterministic_core(spec)
        orig_sql, _ = report_builder._core_sql(spec, view["sql"])
        self.assertEqual(core, orig_sql)
        self.assertEqual(core, original)
        self.assertFalse(
            report_builder.prepare_report_query(SLOW_SPEC)["optimized"])
        with db.connect() as conn:
            cur = conn.execute(f"{core} {order_sql}", tuple(params))
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, row)) for row in cur.fetchall()]
        self.assertEqual(len(rows), 5)
        self.assertEqual([r["plate"] for r in rows],
                         ["P-01", "P-03", "P-05", "P-07", "P-09"])
        self.assertEqual(report_builder.count_report_rows(SLOW_SPEC), 5)

    # (د) SQL زباله/ناامن → برگشت به اصلی
    def test_d_garbage_sql_falls_back(self):
        """مدل DROP یا کوئری با ستون اشتباه بدهد → اصل اجرا می‌شود."""
        core_sql, columns, params = self._core()
        bad_answers = [
            "DROP TABLE equipment; --",
            "SELECT * FROM units",  # جدولِ بیرونِ نما + ستون‌های اشتباه
            "DELETE FROM evaluations WHERE 1=1",
            "SELECT plate FROM equipment WHERE 1=1",  # ستون‌ها کم‌اند
        ]
        for bad in bad_answers:
            query_optimizer.clear_cache()
            with patch.object(query_optimizer, "ask_text",
                              return_value=bad):
                info = query_optimizer.optimize(core_sql, columns, params)
            self.assertFalse(info["changed"], bad)
            self.assertEqual(info["sql"], core_sql, bad)
            self.assertIsNotNone(info["fallback"], bad)

    def test_d_execution_error_falls_back_to_original(self):
        """هسته‌ای که موقع اجرا خطا می‌دهد → ردیف‌ها/COUNT اصلی
        برمی‌گردند (راوند ۴۴: ساختار برگشت می‌ماند — هسته خراب را
        مستقیم جای _deterministic_core می‌گذاریم، چون «sql_fast»
        دیگر نیست)."""
        with db.connect() as conn:
            _seed_slow_case(conn)
        spec = report_builder.normalize_spec(SLOW_SPEC)
        _core, params, original_core = (
            report_builder._deterministic_core(spec))
        bad_core = ("SELECT * FROM (SELECT plate FROM nope_table) "
                    "WHERE \"status\" = ? AND \"readiness\" > ?")
        with patch.object(report_builder, "_deterministic_core",
                         return_value=(bad_core, params, original_core)):
            rows = _all_rows(SLOW_SPEC)
            count = report_builder.count_report_rows(SLOW_SPEC)
        self.assertEqual([r["plate"] for r in rows],
                         ["P-01", "P-03", "P-05", "P-07", "P-09"])
        self.assertEqual(count, 5)

    # (هـ) کوئریِ از پیش بهینه → بدون تغییر
    def test_e_unchanged_when_already_optimal(self):
        """مدل همان SQL را برگرداند (حتی با ```sql) → changed=False."""
        core_sql, columns, params = self._core()
        for answer in (core_sql, f"```sql\n{core_sql}\n```"):
            query_optimizer.clear_cache()
            with patch.object(query_optimizer, "ask_text",
                              return_value=answer):
                info = query_optimizer.optimize(core_sql, columns, params)
            self.assertFalse(info["changed"])
            self.assertEqual(info["sql"], core_sql)
            self.assertIsNone(info["fallback"])

    # (و) نقشه اجرا بهتر می‌شود: زیرکوئری همبسته حذف، MATERIALIZE می‌آید
    def test_f_explain_improves(self):
        """R2 جعلی: CORRELATED SCALAR SUBQUERY می‌رود، MATERIALIZE می‌آید."""
        core_sql, columns, params = self._core()
        with patch.object(query_optimizer, "ask_text",
                          _stub_optimize_r2):
            info = query_optimizer.optimize(core_sql, columns, params)
        self.assertTrue(info["changed"])
        original = " ".join(info["original_plan"])
        optimized = " ".join(info["optimized_plan"])
        # زیرکوئری ۲ (MAX(rowid) همبسته) می‌رود؛ زیرکوئری ۱ (شمارش
        # خرابی‌های باز) سر جایش است — R2 فقط ۲ را بازنویسی می‌کند.
        self.assertIn("CORRELATED SCALAR SUBQUERY 2", original)
        self.assertNotIn("CORRELATED SCALAR SUBQUERY 2", optimized)
        self.assertIn("MATERIALIZE", optimized)

    # (ز) راوند ۴۲ — مسیر گزارش هیچ‌وقت مدل را صدا نمی‌زند (بازبینی
    # مدل حذف شد؛ SQL دست‌نویس قطعی است). اگر جایی هنوز optimize را
    # صدا بزند، تست با AssertionError می‌میرد.
    def test_g_report_path_never_calls_model(self):
        """COUNT + ردیف‌های گزارش و جستجوهای ایندکس‌دار، بدون هیچ
        فراخوانی به مدل (review_calls صفر می‌ماند)."""
        with db.connect() as conn:
            _seed_slow_case(conn)
        query_optimizer.review_calls = 0
        with patch.object(query_optimizer, "optimize",
                          side_effect=AssertionError(
                              "مسیر گزارش نباید بهینه‌ساز/مدل را صدا بزند")):
            with patch.object(query_optimizer, "ask_text",
                              side_effect=AssertionError(
                                  "مسیر گزارش نباید مدل را صدا بزند")):
                self.assertEqual(
                    report_builder.count_report_rows(SLOW_SPEC), 5)
                rows = _all_rows(SLOW_SPEC)
                self.assertEqual([r["plate"] for r in rows],
                                 ["P-01", "P-03", "P-05", "P-07", "P-09"])
                store.get_vehicle("P-01")
                with TestClient(api_module.app) as client:
                    resp = client.get("/api/records/evaluations/EV-001B")
                self.assertEqual(resp.status_code, 200)
        self.assertEqual(query_optimizer.review_calls, 0)


if __name__ == "__main__":
    unittest.main()
