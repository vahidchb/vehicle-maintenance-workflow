"""تست‌های راوند ۳۸ — چسباندن کد‌محور spec گزارش + زنده‌ماندن ورکر بدون openai.

دو باگ پشت این راوند است (هر دو روی کد کاملا پول‌شده راند ۳۷، روی PC وحید):
۱) قانون پرامپت راوند ۳۵ در عمل شکست خورد: مدل در پیگیری «گزارشش کن»
   دوباره build_report نزد و نوشت «با زدن دکمه گزارش را دانلود کن» بدون
   اینکه دکمه‌ای زیر پیام باشد. پرامپت یک خواهش است، نه تضمین — پس
   بک‌اند حالا خودش spec را می‌چسباند: آخرین spec هر سشن در جدول
   last_report_spec می‌ماند؛ پیگیری گزارش بدون spec، همان spec ذخیره‌شده
   را می‌گیرد؛ و اگر نه spec هست و نه spec ذخیره‌شده، جمله وعده‌دهنده
   دکمه با جمله درست عوض می‌شود.
۲) رفع تنبل راوند ۳۷ ناقص بود: ایمپورت openai فقط از لحظه spawn به
   اولین کوئری ورکر عقب افتاده بود — ورکر موقع اولین ردیف، زنجیره
   _optimized_core ← _optimizer() ← query_optimizer ← llm ← openai را
   لود می‌کرد، چند ثانیه سکوت می‌شد و وحید دوباره Ctrl+C می‌زد و بک‌اند
   می‌مرد. پس بهینه‌سازی به پروسه API منتقل شد (prepare_report_query
   موقع ساخت جاب) و ورکر فقط SQL آماده را می‌گیرد.

اجرا:
    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import (config, db, last_report, query_optimizer,
                         report_builder,
                         report_jobs, store, tools)
from maintenance.chat import SYSTEM_PROMPT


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


def _seed_many_equipment(conn, count: int) -> None:
    """count تجهیز با پلاک یکتا."""
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    for i in range(1, count + 1):
        conn.execute(
            "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
            " VALUES (?, ?, ?, 'سواری', '01')",
            (f"EQ-{i:03d}", f"T-{i:04d}", f"خودرو {i}"))


def _seed_evaluations_mixed(conn) -> None:
    """ارزیابی‌ها برای مورد کند وحید: ۳ تا عملیاتی مشروط بالای ۷۰٪."""
    conn.execute("INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
    conn.execute(
        "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
        " VALUES ('EQ-1', '123', 'سمند LX', 'سواری', '01')")
    rows = [
        ("EV-1", "1405/09/01", 80, "عملیاتی مشروط"),
        ("EV-2", "1405/09/02", 75, "عملیاتی مشروط"),
        ("EV-3", "1405/09/03", 71, "عملیاتی مشروط"),
        ("EV-4", "1405/09/04", 60, "عملیاتی مشروط"),
        ("EV-5", "1405/09/05", 90, "عملیاتی"),
    ]
    for tracking, date, readiness, status in rows:
        conn.execute(
            "INSERT INTO evaluations (tracking, plate, date, readiness, status, summary)"
            " VALUES (?, '123', ?, ?, ?, '')",
            (tracking, date, readiness, status))


class Round38Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.jobs_tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        tools.clear_build_report_entries()
        self._orig_jobs_dir = report_jobs.JOBS_DIR
        report_jobs.JOBS_DIR = Path(self.jobs_tmp.name) / "jobs"

    def tearDown(self):
        tools.clear_build_report_entries()
        report_jobs.JOBS_DIR = self._orig_jobs_dir
        self.jobs_tmp.cleanup()
        self.tmp.cleanup()

    def _post(self, client, message, session_id=None):
        return client.post("/api/chat", json={
            "message": message, "session_id": session_id})

    def _patch_llm(self):
        """پچ‌های لازم برای دور ساختگی چت (کلید + آدرس جعلی + ask)."""
        return (patch.object(config, "LLM_API_KEY", "test-key"),
                patch.object(config, "LLM_BASE_URL",
                             "https://example.invalid/v1"))

    # (الف) دو دور: لیست → spec ذخیره می‌شود؛ «گزارشش کن» متنی → همان spec می‌چسبد
    def test_a_followup_reattaches_stored_spec_text_unchanged(self):
        """پیگیری «گزارشش کن» با جواب متنی: spec ذخیره‌شده می‌چسبد و متن دست نمی‌خورد."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        fake1 = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "equipment"})]))
        fake2 = _fake_response(_fake_message(
            content="از دکمه «دانلود PDF گزارش» زیر این پیام استفاده کن."))
        p_key, p_url = self._patch_llm()
        with p_key, p_url, \
             patch("maintenance.chat.ask", side_effect=[fake1, fake2]):
            with TestClient(api_module.app) as client:
                r1 = self._post(client, "لیست تجهیزات را بده")
                self.assertEqual(r1.status_code, 200)
                self.assertIsNotNone(r1.json()["report"])
                sid = r1.json()["session_id"]
                r2 = self._post(client, "گزارشش کن", session_id=sid)
        self.assertEqual(r2.status_code, 200)
        body = r2.json()
        # spec ذخیره‌شده (همان گزارش دور اول) به جواب چسبیده:
        self.assertIsNotNone(body["report"])
        self.assertEqual(body["report"]["entity"], "equipment")
        self.assertEqual(body["report"]["total"], 60)
        self.assertEqual(body["report"]["filters"], [])
        # نگهبان متنی وارد نمی‌شود — چون spec هست، متن مدل دست نمی‌خورد:
        self.assertEqual(
            body["reply"], "از دکمه «دانلود PDF گزارش» زیر این پیام استفاده کن.")

    # (ب) پیگیری با موجودیت/فیلتر تازه → spec ذخیره‌شده نمی‌چسبد
    def test_b_new_scope_followup_does_not_reattach(self):
        """«لیست خرابی‌ها را بده» بعد از گزارش تجهیز: درخواست تازه است، spec قدیمی نمی‌چسبد."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        fake1 = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "equipment"})]))
        fake2 = _fake_response(_fake_message(
            content="باشه، خرابی‌ها را می‌آورم."))
        p_key, p_url = self._patch_llm()
        with p_key, p_url, \
             patch("maintenance.chat.ask", side_effect=[fake1, fake2]):
            with TestClient(api_module.app) as client:
                r1 = self._post(client, "لیست تجهیزات را بده")
                sid = r1.json()["session_id"]
                r2 = self._post(client, "لیست خرابی‌ها را بده", session_id=sid)
        self.assertEqual(r2.status_code, 200)
        body = r2.json()
        self.assertIsNone(body["report"])
        self.assertEqual(body["reply"], "باشه، خرابی‌ها را می‌آورم.")

    # (ج) نگهبان متنی: دکمه را وعده می‌دهد ولی نه spec هست و نه spec ذخیره‌شده
    def test_c_guard_rewrites_button_mention_without_stored_spec(self):
        """سشن تازه، جواب متنیِ وعده‌دهنده دکمه: جمله با جمله درست عوض می‌شود، report None."""
        fake = _fake_response(_fake_message(
            content="از دکمه «دانلود PDF گزارش» زیر این پیام استفاده کن."))
        p_key, p_url = self._patch_llm()
        with p_key, p_url, patch("maintenance.chat.ask", return_value=fake):
            with TestClient(api_module.app) as client:
                resp = self._post(client, "گزارشش کن")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(
            body["reply"], "برای دانلود، اول گزارش را با فیلترش دوباره بخواه.")
        self.assertIsNone(body["report"])

    def test_c2_rewrite_button_mention_unit(self):
        """rewrite_button_mention: فقط جمله‌ای که هم «دکمه» دارد هم «دانلود» عوض می‌شود."""
        multi = ("سلام. از دکمه «دانلود PDF گزارش» زیر این پیام استفاده کن. "
                 "موفق باشی.")
        self.assertEqual(
            last_report.rewrite_button_mention(multi),
            "سلام. برای دانلود، اول گزارش را با فیلترش دوباره بخواه. موفق باشی.")
        # بدون دکمه/دانلود، متن دست نمی‌خورد:
        self.assertEqual(
            last_report.rewrite_button_mention("سلام. گزارش آماده است."),
            "سلام. گزارش آماده است.")
        # محدودیت شناخته‌شده: وعده‌ای که روی دو جمله پخش شده (یکی «دکمه»،
        # دیگری «دانلود») بازنویسی نمی‌شود — هیچ جمله‌ای هر دو کلمه را ندارد.
        split = "روی دکمه بزن. فایل را دانلود کن."
        self.assertEqual(last_report.rewrite_button_mention(split), split)

    # (د) spec ذخیره‌شده از ری‌استارت بک‌اند جان سالم به در می‌برد (جدول، نه حافظه)
    def test_d_stored_spec_survives_restart(self):
        """spec بعد از init_db دوباره (شبیه‌سازی ری‌استارت) هنوز به پیگیری می‌چسبد."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        fake1 = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "equipment"})]))
        fake2 = _fake_response(_fake_message(
            content="از دکمه «دانلود PDF گزارش» زیر این پیام استفاده کن."))
        p_key, p_url = self._patch_llm()
        with p_key, p_url, \
             patch("maintenance.chat.ask", side_effect=[fake1, fake2]):
            with TestClient(api_module.app) as client:
                r1 = self._post(client, "لیست تجهیزات را بده")
                sid = r1.json()["session_id"]
            # ری‌استارت بک‌اند: پروسه تازه یعنی _initialized خالی و
            # init_db دوباره (migrate جدول را می‌سازد، داده‌ها می‌مانند).
            db._initialized.clear()
            with TestClient(api_module.app) as client2:
                r2 = self._post(client2, "گزارشش کن", session_id=sid)
        self.assertEqual(r2.status_code, 200)
        body = r2.json()
        self.assertIsNotNone(body["report"])
        self.assertEqual(body["report"]["entity"], "equipment")
        self.assertEqual(body["report"]["total"], 60)

    def test_d2_migrate_recreates_table(self):
        """migrate روی دیتابیس قدیمی (بدون جدول) جدول last_report_spec را می‌سازد."""
        with db.connect() as conn:
            conn.execute("DROP TABLE IF EXISTS last_report_spec")
        db._initialized.clear()
        store.init_db()
        with db.connect() as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
                " AND name='last_report_spec'").fetchone()
        self.assertIsNotNone(row)

    # (ه) قانون پرامپت راوند ۳۵ هنوز سر جایش است (لایه اول، نه تنها لایه)
    def test_e_prompt_rules_still_present(self):
        """پرامپت راوند ۳۵ هنوز هست — کد لایه دوم است، نه جایگزین پرامپت."""
        norm = " ".join(SYSTEM_PROMPT.split())
        self.assertIn("دوباره build_report", norm)
        self.assertIn("فقط به پیام قبلی ارجاع نده", norm)
        self.assertIn("همین دور ابزار گزارش را صدا زده‌ای", norm)
        self.assertIn("دانلود آخرین گزارش", norm)
        self.assertIn("سربرگ چت", norm)

    # (و) اگر مدل در پیگیری ابزار زد، spec تازه بر ذخیره‌شده می‌چربد
    def test_f_fresh_spec_wins_over_stored(self):
        """پیگیری «گزارشش کن» با build_report دوباره: spec تازه می‌چسبد، نه ذخیره‌شده."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        fake1 = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "equipment"})]))
        fake2 = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "evaluations"},
                       call_id="call-2")]))
        p_key, p_url = self._patch_llm()
        with p_key, p_url, \
             patch("maintenance.chat.ask", side_effect=[fake1, fake2]):
            with TestClient(api_module.app) as client:
                r1 = self._post(client, "لیست تجهیزات را بده")
                sid = r1.json()["session_id"]
                r2 = self._post(client, "گزارشش کن", session_id=sid)
        self.assertEqual(r2.status_code, 200)
        body = r2.json()
        self.assertEqual(body["report"]["entity"], "evaluations")

    # (ز) تشخیص پیگیری — جدول‌محور
    def test_g_is_report_followup_table(self):
        """is_report_followup: پیگیری گزارش را از درخواست تازه جدا می‌کند."""
        followups = [
            "گزارشش کن", "دانلود کن", "پی‌دی‌افش کن", "دانلودش کن",
            "بفرستش", "گزارشو بده", "همونو بده", "csv", "سی‌اس‌وی",
            "پی دی اف را بفرست", "گزارش را دانلود کن", "دانلودش کن لطفا",
        ]
        for text in followups:
            self.assertTrue(last_report.is_report_followup(text), text)
        fresh = [
            "گزارش تجهیزات را بده", "خرابی‌های غیر عملیاتی را بده",
            "لیست ارزیابی‌ها را بده", "لیست بده", "سلام",
            "هزینه حکم کار WO-001 را بده", "سوابق پلاک 123 را بگو",
            "گزارش ارزیابی‌های عملیاتی مشروط را بده",
        ]
        for text in fresh:
            self.assertFalse(last_report.is_report_followup(text), text)

    # (ح) ذخیره/خواندن spec + spec نامعتبر
    def test_h_save_load_roundtrip_and_invalid(self):
        """save/load: spec کامل برمی‌گردد؛ spec نامعتبر ذخیره نمی‌شود و ردیف خراب پاک می‌شود."""
        spec = {"entity": "equipment",
                "filters": [{"field": "status", "op": "eq",
                             "value": "عملیاتی"}],
                "sort_by": None, "sort_dir": "asc", "limit": 200,
                "total": 42}
        self.assertTrue(last_report.save_last_report_spec("s1", spec))
        loaded = last_report.load_last_report_spec("s1")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["entity"], "equipment")
        self.assertEqual(loaded["filters"][0]["value"], "عملیاتی")
        self.assertEqual(loaded["total"], 42)
        # ذخیره دوباره روی همان سشن، جایگزین می‌شود:
        spec2 = dict(spec, entity="faults", total=7)
        self.assertTrue(last_report.save_last_report_spec("s1", spec2))
        self.assertEqual(
            last_report.load_last_report_spec("s1")["entity"], "faults")
        # spec نامعتبر (نمای ناشناخته) ذخیره نمی‌شود:
        self.assertFalse(last_report.save_last_report_spec(
            "s2", {"entity": "nonsense"}))
        self.assertIsNone(last_report.load_last_report_spec("s2"))
        # ردیف خراب (JSON خراب) موقع خواندن پاک می‌شود و None برمی‌گردد:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO last_report_spec (session_id, spec_json)"
                " VALUES ('s3', 'not json')")
        self.assertIsNone(last_report.load_last_report_spec("s3"))
        with db.connect() as conn:
            row = conn.execute(
                "SELECT session_id FROM last_report_spec"
                " WHERE session_id='s3'").fetchone()
        self.assertIsNone(row)

    # (ط) ورکر — prepared: همان ردیف‌ها، بدون اینکه بهینه‌ساز صدا زده شود
    # (راوند ۴۲: _optimizer دیگر وجود ندارد؛ به‌جایش optimize ماژول
    # query_optimizer پچ می‌شود — مسیر گزارش نباید اصلا به آن برسد.)
    def test_i_prepared_rows_match_and_optimizer_never_called(self):
        """iter_report_rows(_streaming) با prepared همان ردیف‌ها را می‌دهد و بهینه‌ساز/مدل را صدا نمی‌زند."""
        with db.connect() as conn:
            _seed_evaluations_mixed(conn)
        spec = {"entity": "evaluations",
                "filters": [
                    {"field": "status", "op": "eq",
                     "value": "عملیاتی مشروط"},
                    {"field": "readiness", "op": "gt", "value": 70},
                ]}
        rows_plain = [r for chunk in report_builder.iter_report_rows(spec)
                      for r in chunk]
        self.assertEqual(len(rows_plain), 3)
        prepared = report_builder.prepare_report_query(spec)
        self.assertIn("sql", prepared)
        self.assertIn("params", prepared)
        self.assertIn("original_sql", prepared)
        self.assertIn("order_sql", prepared)
        self.assertIsInstance(prepared["params"], list)
        with patch.object(
                query_optimizer, "optimize",
                side_effect=AssertionError(
                    "بهینه‌ساز نباید با prepared صدا زده شود")):
            rows_stream = [r for chunk in
                           report_builder.iter_report_rows_streaming(
                               spec, prepared=prepared) for r in chunk]
            rows_fetch = [r for chunk in report_builder.iter_report_rows(
                spec, prepared=prepared) for r in chunk]
        self.assertEqual(rows_stream, rows_plain)
        self.assertEqual(rows_fetch, rows_plain)

    # (ی) ورکر CSV کامل — بعد از تمام‌شدن جاب، openai در ورکر لود نشده
    def test_j_csv_job_worker_never_imports_openai_and_fast_progress(self):
        """جاب CSV کامل در ورکر spawn: پیشرفت زود می‌آید و openai لود نشده است."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        spec = {"entity": "equipment", "filters": [],
                "sort_by": None, "sort_dir": "asc", "limit": 200}
        started = time.monotonic()
        status = report_jobs.create_job(spec, 60, fmt="csv")
        job_id = status["job_id"]
        # prepared موقع ساخت جاب، در پروسه API، آماده شده و در sidecar است:
        sidecar = json.loads(
            (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                encoding="utf-8"))
        self.assertIn("prepared", sidecar)
        self.assertIn("SELECT", sidecar["prepared"]["sql"])
        first_rendering = None
        first_rows = None
        final = None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            final = report_jobs.get_job_status(job_id)
            now = time.monotonic() - started
            if first_rendering is None and final["status"] in (
                    "rendering", "ready"):
                first_rendering = now
            if first_rows is None and final["rows_rendered"] > 0:
                first_rows = now
            if final["status"] in ("ready", "failed"):
                break
            time.sleep(0.05)
        self.assertEqual(final["status"], "ready", final)
        # بدون پنجره سکوت چندثانیه‌ای: rendering و اولین ردیف زود می‌آیند.
        self.assertIsNotNone(first_rendering)
        self.assertLess(first_rendering, 2.0,
                        "ورکر باید در کمتر از ۲ ثانیه به rendering برسد")
        self.assertIsNotNone(first_rows)
        self.assertLess(first_rows, 3.0,
                        "اولین ردیف‌ها باید در کمتر از ۳ ثانیه بیایند")
        sidecar = json.loads(
            (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                encoding="utf-8"))
        self.assertIs(sidecar.get("openai_loaded"), False,
                      "ورکر نباید openai را ایمپورت کرده باشد")
        csv_path = report_jobs.JOBS_DIR / f"{job_id}.csv"
        self.assertTrue(csv_path.exists())
        lines = csv_path.read_bytes().decode("utf-8-sig").splitlines()
        self.assertEqual(len(lines), 61)  # سرستون + ۶۰ ردیف

    # (ک) ورکر PDF کامل — مثل CSV، openai لود نشده
    def test_k_pdf_job_worker_never_imports_openai(self):
        """جاب PDF کامل در ورکر spawn: ready می‌شود و openai لود نشده است."""
        with db.connect() as conn:
            _seed_many_equipment(conn, 60)
        spec = {"entity": "equipment", "filters": [],
                "sort_by": None, "sort_dir": "asc", "limit": 200}
        started = time.monotonic()
        status = report_jobs.create_job(spec, 60, fmt="pdf")
        job_id = status["job_id"]
        first_rendering = None
        final = None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            final = report_jobs.get_job_status(job_id)
            if first_rendering is None and final["status"] in (
                    "rendering", "ready"):
                first_rendering = time.monotonic() - started
            if final["status"] in ("ready", "failed"):
                break
            time.sleep(0.05)
        self.assertEqual(final["status"], "ready", final)
        self.assertIsNotNone(first_rendering)
        self.assertLess(first_rendering, 2.0,
                        "ورکر PDF باید در کمتر از ۲ ثانیه به rendering برسد")
        sidecar = json.loads(
            (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                encoding="utf-8"))
        self.assertIs(sidecar.get("openai_loaded"), False,
                      "ورکر PDF نباید openai را ایمپورت کرده باشد")
        pdf_path = report_jobs.JOBS_DIR / f"{job_id}.pdf"
        self.assertTrue(pdf_path.exists())
        self.assertTrue(pdf_path.read_bytes().startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
