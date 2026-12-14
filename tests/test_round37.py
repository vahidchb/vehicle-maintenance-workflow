"""تست‌های راوند ۳۷ — خروجی CSV گزارش + رفع باگ spawn ویندوز.

دو کار در یک راند (باگ ویندوز موقع ساخت CSV پیدا شد، ولی مسیر جاب
PDF هم همان ماشین را دارد — پس رفعش اینجا، نه راند جدا):
(۱) CSV: همان spec گزارش → فایل CSV با BOM، استریم ردیف‌به‌ردیف،
لینک مستقیم سرور (نه blob)؛ گزارش کوچک (≤۲۰۰۰ ردیف) همان‌جا آماده
می‌شود، بزرگ‌تر جاب پس‌زمینه می‌شود.
(۲) باگ spawn ویندوز: ورکر spawn روی ویندوز کل زنجیره ایمپورت را
از نو می‌خواند و report_builder بهینه‌ساز (→ llm → openai) را
می‌کشید — ~۲ ثانیه سکوت که کاربر Ctrl+C زد و کل بک‌اند افتاد. رفع:
ایمپورت تنبل بهینه‌ساز در report_builder + وضعیت «preparing» از
ثانیه صفر (به‌جای «queued» قدیمی) و ورکر اول sidecar را به
«rendering» می‌برد، پیش از ایمپورت سنگین.

اجرا:
    python -m unittest discover -s tests -v

نکته spawn: مثل راند ۳۶ — این فایل هیچ کار جانبی در سطح ماژول
نمی‌کند (فقط تعریف تست).
"""
import ast
import csv
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# کلید و آدرس ساختگی — فقط برای اینکه /api/chat رد نکند؛ ask موک است.
os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import config, db, report_builder, report_jobs, store, tools

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _fake_message(content=None, tool_calls=None):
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
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(
            arguments, ensure_ascii=False)),
    )


def _fake_response(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class Round37Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.jobs_tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        self._orig_jobs_dir = report_jobs.JOBS_DIR
        report_jobs.JOBS_DIR = Path(self.jobs_tmp.name) / "jobs"
        tools.clear_build_report_entries()

    def tearDown(self):
        report_jobs.JOBS_DIR = self._orig_jobs_dir
        tools.clear_build_report_entries()
        self.jobs_tmp.cleanup()
        self.tmp.cleanup()

    def _client(self):
        return TestClient(api_module.app)

    def _seed_equipment(self, conn, count: int) -> None:
        """count تجهیز با پلاک یکتا (executemany — سریع)."""
        conn.execute(
            "INSERT INTO units (code, name) VALUES ('99', 'یگان تست')")
        conn.executemany(
            "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
            " VALUES (?, ?, 'سمند LX', 'سواری', '99')",
            [(f"EQ-{i:05d}", f"12ب{i:05d}-11") for i in range(count)])

    def _seed_one_vehicle_with_evaluation(self, conn) -> None:
        """یک خودرو + یک ارزیابی (آمادگی ۸۰، عملیاتی مشروط)."""
        conn.execute(
            "INSERT INTO units (code, name) VALUES ('99', 'یگان تست')")
        conn.execute(
            "INSERT INTO equipment (tracking, plate, name, kind, unit_code)"
            " VALUES ('EQ-00001', '12ب00001-11', 'سمند LX', 'سواری', '99')")
        conn.execute(
            "INSERT INTO evaluations (tracking, equipment_id, date, readiness,"
            " status, summary) VALUES ('EV-1', (SELECT tracking FROM equipment WHERE plate='12ب00001-11'), '1405/09/01',"
            " 80, 'عملیاتی مشروط', '')")

    def _seed_evaluations_mixed(self, conn) -> None:
        """ارزیابی‌ها برای مورد کند وحید: ۳ تا عملیاتی مشروط بالای ۷۰٪."""
        conn.execute(
            "INSERT INTO units (code, name) VALUES ('01', 'یگان اصفهان')")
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
                "INSERT INTO evaluations (tracking, equipment_id, date, readiness,"
                " status, summary) VALUES (?, (SELECT tracking FROM equipment WHERE plate='123'), ?, ?, ?, '')",
                (tracking, date, readiness, status))

    def _poll_until(self, client, job_id, wanted, timeout=90):
        """وضعیت جاب را بپرس تا یکی از wanted شود؛ آخرین وضعیت را بده."""
        status = None
        deadline = time.time() + timeout
        while time.time() < deadline:
            resp = client.get(f"/api/reports/jobs/{job_id}")
            self.assertEqual(resp.status_code, 200, resp.text)
            status = resp.json()
            if status["status"] in wanted:
                return status
            time.sleep(0.2)
        self.fail(f"جاب {job_id} در {timeout} ثانیه به {wanted} نرسید؛ "
                  f"آخرین وضعیت: {status}")

    def _kill_job_worker(self, job_id):
        """ورکر یک جاب را بکش (برای تست‌هایی که منتظر تمام‌شدن جاب
        نمی‌مانند — وگرنه ورکر در پس‌زمینه CPU می‌خورد)."""
        try:
            sidecar = json.loads(
                (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                    encoding="utf-8"))
            if sidecar.get("pid"):
                os.kill(sidecar["pid"], signal.SIGTERM)
        except (OSError, ValueError, KeyError):
            pass

    def _read_csv(self, content: bytes):
        """بایت‌های CSV را بخوان: (هدر، ردیف‌های داده) — با BOM."""
        self.assertTrue(content.startswith(b"\xef\xbb\xbf"),
                        "سه بایت اول BOM نیست (EF BB BF) — اکسل فارسی را خراب می‌خواند.")
        text = content.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text)))
        return rows[0], rows[1:]

    # (الف) CSV کوچک: آماده در همان درخواست + BOM + فارسی + عددها عدد
    def test_a_small_csv_is_ready_with_bom_and_persian(self):
        """گزارش ۱ ردیفی: ۲۰۰ با جاب ready + file_url؛ فایل BOM دارد،
        سرستون فارسی است، عددها عدد می‌مانند (نه «۱۰۰٪»)."""
        with db.connect() as conn:
            self._seed_one_vehicle_with_evaluation(conn)
        with self._client() as client:
            resp = client.post("/api/reports/csv", json={
                "entity": "equipment",
                "filters": [{"field": "plate", "op": "eq",
                             "value": "12ب00001-11"}]})
            self.assertEqual(resp.status_code, 200, resp.text)
            body = resp.json()
            self.assertEqual(body["status"], "ready")
            self.assertEqual(body["format"], "csv")
            self.assertEqual(body["total"], 1)
            self.assertEqual(body["file_url"],
                             f"/api/reports/jobs/{body['job_id']}/file")
            files = client.get(body["file_url"])
        self.assertEqual(files.status_code, 200, files.text)
        self.assertIn("text/csv", files.headers["content-type"])
        self.assertIn("attachment", files.headers["content-disposition"])
        self.assertIn(".csv", files.headers["content-disposition"])
        header, rows = self._read_csv(files.content)
        self.assertEqual(header, ["پلاک", "نام خودرو", "یگان", "آمادگی ٪",
                                  "وضعیت", "تاریخ ارزیابی", "خرابی باز"])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row[0], "12ب00001-11")
        self.assertEqual(row[1], "سمند LX")
        self.assertEqual(row[2], "یگان تست")
        self.assertEqual(row[3], "80")  # عدد، نه «۸۰٪» — اکسل جمع می‌گیرد
        self.assertEqual(row[4], "عملیاتی مشروط")
        self.assertEqual(row[5], "1405/09/01")
        self.assertEqual(row[6], "0")

    # (ب) استریم واقعی: فایل وسط ساخت رشد می‌کند + پیک حافظه ورکر محدود است
    def test_b_streaming_writes_incrementally_with_bounded_memory(self):
        """CSV پنجاه‌هزار ردیفی: فایل موقت وسط رندر رشد می‌کند (نه اینکه
        آخر سر یک‌جا بیاید) و پیک حافظه ورکر (VmHWM خود ورکر، خوانده‌شده
        از /proc) زیر ۸۰MB می‌ماند — با fetchall همان گزارش ~۹۲MB بود
        (و ۵۰۰ هزار ردیف ~۵۰۰MB+).
        نکته اندازه‌گیری: ru_maxrss را نمی‌شود از پروسه پدر خواند —
        بعد از fork+exec مقدار پدر را به ارث می‌برد (تاییدشده با آزمایش:
        فرزند ۹MBای ru_maxrss ‏۳۰۵MB نشان داد)؛ VmHWM در /proc همان
        پروسه درست است."""
        with db.connect() as conn:
            self._seed_equipment(conn, 50000)
        with self._client() as client:
            resp = client.post("/api/reports/csv", json={
                "entity": "equipment", "filters": []})
            self.assertEqual(resp.status_code, 202, resp.text)
            job_id = resp.json()["job_id"]
            # فایل موقت وسط رندر رشد می‌کند — چند اندازه متفاوت ببین؛
            # هم‌زمان پیک حافظه ورکر (VmHWM) را از /proc بخوان.
            seen_sizes = set()
            worker_peak_mb = 0.0
            deadline = time.time() + 90
            status = None
            while time.time() < deadline:
                tmp_files = list(report_jobs.JOBS_DIR.glob("*.csv.tmp"))
                for tmp in tmp_files:
                    seen_sizes.add(tmp.stat().st_size)
                try:
                    sidecar = json.loads(
                        (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                            encoding="utf-8"))
                    pid = sidecar.get("pid")
                    if pid:
                        proc_status = Path(
                            f"/proc/{pid}/status").read_text()
                        for line in proc_status.splitlines():
                            if line.startswith("VmHWM:"):
                                worker_peak_mb = max(
                                    worker_peak_mb,
                                    int(line.split()[1]) / 1024.0)
                except (OSError, ValueError, KeyError):
                    pass
                status = client.get(
                    f"/api/reports/jobs/{job_id}").json()
                if status["status"] in ("ready", "failed"):
                    break
                time.sleep(0.1)
            self.assertEqual(status["status"], "ready", status)
            growing = sorted(s for s in seen_sizes if s > 0)
            self.assertGreaterEqual(
                len(growing), 2,
                f"فایل موقت وسط ساخت رشد نکرد (اندازه‌های دیده‌شده: "
                f"{sorted(seen_sizes)[:10]}) — استریم نیست.")
            self.assertEqual(status["rows_rendered"], 50000)
            self.assertGreater(
                worker_peak_mb, 0,
                "پیک حافظه ورکر اصلا خوانده نشد (pid در sidecar نبود؟).")
            self.assertLess(
                worker_peak_mb, 80,
                f"پیک حافظه ورکر استریم {worker_peak_mb:.0f}MB است — "
                "با fetchall همان گزارش ۹۲MB بود.")

    # (ج) ردیف‌های CSV عین ردیف‌های PDF است (همان منبع: iter_report_rows)
    def test_c_csv_rows_match_pdf_source_for_filtered_spec(self):
        """همان spec فیلتردار: ردیف‌های CSV (ستون شماره) عین ردیف‌های
        iter_report_rows است — یعنی همان چیزی که PDF می‌گیرد."""
        with db.connect() as conn:
            self._seed_evaluations_mixed(conn)
        spec = {"entity": "evaluations", "filters": [
            {"field": "status", "op": "eq", "value": "عملیاتی مشروط"},
            {"field": "readiness", "op": "gt", "value": 70}]}
        expected = [r["tracking"]
                    for chunk in report_builder.iter_report_rows(spec)
                    for r in chunk]
        self.assertEqual(expected, ["EV-1", "EV-2", "EV-3"])
        with self._client() as client:
            resp = client.post("/api/reports/csv", json=spec)
            self.assertEqual(resp.status_code, 200, resp.text)
            files = client.get(resp.json()["file_url"])
        self.assertEqual(files.status_code, 200)
        header, rows = self._read_csv(files.content)
        self.assertEqual(header[0], "شماره")
        self.assertEqual([r[0] for r in rows], expected)

    # (د) استریم‌خوان: همان ردیف‌ها، همان ترتیب، دسته‌دسته
    def test_d_streaming_iterator_matches_fetchall(self):
        """iter_report_rows_streaming همان ردیف‌ها و ترتیب fetchall را
        می‌دهد — فقط بدون اینکه همه را یک‌جا در حافظه بریزد."""
        with db.connect() as conn:
            self._seed_evaluations_mixed(conn)
        spec = {"entity": "evaluations", "filters": [
            {"field": "status", "op": "eq", "value": "عملیاتی مشروط"}]}
        fetched = [r for chunk in report_builder.iter_report_rows(spec)
                   for r in chunk]
        streamed = [r for chunk in report_builder.iter_report_rows_streaming(
            spec, chunk_size=2) for r in chunk]
        self.assertEqual(streamed, fetched)
        self.assertEqual(len(streamed), 4)
        # دسته‌دسته می‌آید، نه یک‌جا: اولین next فقط ۲ ردیف می‌دهد.
        gen = report_builder.iter_report_rows_streaming(spec, chunk_size=2)
        self.assertEqual(len(next(gen)), 2)

    # (هـ) چرخه جاب CSV بزرگ: ۲۰۲ → پیشرفت → ready → فایل مستقیم
    def test_e_large_csv_job_lifecycle(self):
        """CSV بزرگ (۵۰٬۰۰۰ ردیف): ۲۰۲ با جاب، پیشرفت جلو می‌رود، ready
        می‌شود و فایل با GET مستقیم (attachment، بدون blob) همه ردیف‌ها
        را دارد."""
        with db.connect() as conn:
            self._seed_equipment(conn, 50000)
        with self._client() as client:
            resp = client.post("/api/reports/csv", json={
                "entity": "equipment", "filters": []})
            self.assertEqual(resp.status_code, 202, resp.text)
            job = resp.json()
            self.assertEqual(job["format"], "csv")
            self.assertEqual(job["total"], 50000)
            self.assertIn(job["status"], ("preparing", "rendering"))
            seen_rows = []
            status = None
            deadline = time.time() + 90
            while time.time() < deadline:
                resp = client.get(f"/api/reports/jobs/{job['job_id']}")
                self.assertEqual(resp.status_code, 200, resp.text)
                status = resp.json()
                seen_rows.append(status["rows_rendered"])
                if status["status"] in ("ready", "failed"):
                    break
                time.sleep(0.2)
            self.assertEqual(status["status"], "ready", status)
            self.assertTrue(any(0 < v < 50000 for v in seen_rows),
                            f"پیشرفت میانی دیده نشد: {seen_rows[:20]}")
            self.assertEqual(status["rows_rendered"], 50000)
            self.assertEqual(status["file_url"],
                             f"/api/reports/jobs/{job['job_id']}/file")
            files = client.get(status["file_url"])
            self.assertEqual(files.status_code, 200, files.text)
            self.assertIn("text/csv", files.headers["content-type"])
            self.assertIn("attachment",
                          files.headers["content-disposition"])
            header, rows = self._read_csv(files.content)
            self.assertEqual(len(rows), 50000)

    # (و) جواب چت برای لیست عوض نشده — یک خط، صفر ردیف
    def test_f_chat_reply_unchanged_for_list(self):
        """لیست در چت هنوز فقط یک خط است («تجهیزها — 60 ردیف») — دکمه
        CSV محتوای چت نیست، فقط دکمه دوم زیر همان پیام است."""
        with db.connect() as conn:
            self._seed_equipment(conn, 60)
        fake = _fake_response(_fake_message(tool_calls=[
            _fake_call("build_report", {"entity": "equipment"})]))
        with patch.object(config, "LLM_API_KEY", "test-key"), \
             patch.object(config, "LLM_BASE_URL",
                          "https://example.invalid/v1"), \
             patch("maintenance.chat.ask", return_value=fake):
            with TestClient(api_module.app) as client:
                resp = client.post("/api/chat",
                                   json={"message": "لیست تجهیزات را بده"})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["reply"], "تجهیزها — 60 ردیف")
        self.assertEqual(body["report"]["entity"], "equipment")
        self.assertEqual(body["report"]["total"], 60)
        self.assertNotIn("CSV", body["reply"])
        self.assertNotIn("دانلود", body["reply"])

    # (ز) ایمپورت spawn ورکر دیگر openai را نمی‌کشد و سریع است (باگ ویندوز)
    def test_g_spawn_import_is_light_and_no_openai(self):
        """در یک پروسه spawn تازه، ایمپورت maintenance.report_jobs نباید
        openai را لود کند و باید زیر ~۱٫۵ ثانیه تمام شود — قبل از رفع،
        ۱٫۲–۲٫۱ ثانیه بود و openai لود می‌شد (سکوت موقع spawn روی
        ویندوز که کاربر Ctrl+C زد)."""
        proc = subprocess.run(
            [sys.executable,
             str(PROJECT_ROOT / "tests" / "spawn_import_probe.py")],
            capture_output=True, text=True, timeout=60,
            cwd=str(PROJECT_ROOT))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = ast.literal_eval(proc.stdout.strip())
        self.assertFalse(result["openai_loaded"],
                         "ایمپورت ورکر هنوز openai را لود می‌کند.")
        self.assertLessEqual(result["import_s"], 1.5,
                             f"ایمپورت ورکر {result['import_s']} ثانیه "
                             "طول کشید — باید زیر ~۱٫۵ ثانیه باشد.")

    # (ط) آستانه مسیر فوری CSV: ۱٬۰۰۰ ردیف ۲۰۰، ۲٬۰۰۱ ردیف ۲۰۲
    def test_i_csv_instant_threshold(self):
        """آستانه ۲۰۰۰ ردیف (مشترک با PDF): تا ۲۰۰۰ ردیف CSV همان‌جا
        آماده می‌شود (۲۰۰)، بیشتر جاب پس‌زمینه می‌شود (۲۰۲)."""
        self.assertEqual(report_jobs.INSTANT_MAX_ROWS, 2000)
        with db.connect() as conn:
            self._seed_equipment(conn, 2001)
        with self._client() as client:
            small = client.post("/api/reports/csv", json={
                "entity": "equipment",
                "filters": [{"field": "plate", "op": "starts_with",
                             "value": "12ب00"}]})
            self.assertEqual(small.status_code, 200, small.text)
            self.assertEqual(small.json()["status"], "ready")
            self.assertEqual(small.json()["total"], 1000)
            big = client.post("/api/reports/csv", json={
                "entity": "equipment", "filters": []})
            self.assertEqual(big.status_code, 202, big.text)
            self.assertEqual(big.json()["total"], 2001)
            self.assertIn(big.json()["status"], ("preparing", "rendering"))
            self._kill_job_worker(big.json()["job_id"])

    # (ح) جاب از ثانیه صفر «preparing» است — هیچ پنجره سکوتی نیست
    def test_h_job_is_preparing_immediately(self):
        """بعد از ساخت جاب، همان لحظه وضعیت preparing/rendering است
        (نه queued ساکت): total و elapsed از اول هست و پیشرفت دیده
        می‌شود — فرانت‌اند «در حال آماده‌سازی…» را نشان می‌دهد."""
        with db.connect() as conn:
            self._seed_equipment(conn, 2501)
        with self._client() as client:
            resp = client.post("/api/reports/csv", json={
                "entity": "equipment", "filters": []})
            self.assertEqual(resp.status_code, 202, resp.text)
            job_id = resp.json()["job_id"]
            # sidecar همان لحظه ساخت: preparing (ورکر هنوز استارت نخورده).
            sidecar = json.loads(
                (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                    encoding="utf-8"))
            self.assertIn(sidecar["status"], ("preparing", "rendering"))
            # poll در همان ۱ ثانیه اول هم همین را نشان می‌دهد.
            status = client.get(f"/api/reports/jobs/{job_id}").json()
            self.assertIn(status["status"], ("preparing", "rendering"))
            self.assertEqual(status["total"], 2501)
            self.assertIn("rows_rendered", status)
            self.assertIn("elapsed_seconds", status)
            self.assertIsNone(status["file_url"])
            self._kill_job_worker(job_id)


if __name__ == "__main__":
    unittest.main()
