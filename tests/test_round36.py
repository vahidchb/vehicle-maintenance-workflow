"""تست‌های راوند ۳۶ — جاب پس‌زمینه PDF با ایزولاسیون کرش.

اجرا:
    python -m unittest discover -s tests -v

نکته spawn: ورکر با start method برابر spawn بالا می‌آید؛ __main__ در
فرزند دوباره ایمپورت می‌شود، پس این فایل هیچ کار جانبی در سطح ماژول
نمی‌کند (فقط تعریف تست) — مثل بقیه تست‌ها.

دیتابیس تست: ۲٬۵۰۱ تجهیز با SQL مستقیم (سریع)؛ آستانه مسیر فوری
۲۰۰۰ ردیف است، پس گزارش بدون فیلتر جاب می‌شود و گزارش با فیلتر
«شامل 12ب00» (دقیقا ۱٬۰۰۰ ردیف) فوری می‌ماند.
"""
import json
import os
import re
import signal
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
from maintenance import config, db, report_jobs, store


def _fake_message(content="سلام"):
    message = SimpleNamespace(content=content, tool_calls=None)

    def model_dump(exclude_none=False):
        return {"content": content} if content is not None else {}

    message.model_dump = model_dump
    return message


def _fake_response(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class Round36Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.jobs_tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        # فایل‌های جاب تست در پوشه موقت بروند، نه data/report-jobs واقعی؛
        # ورکر پوشه را از create_job می‌گیرد (arg + global rebind).
        self._orig_jobs_dir = report_jobs.JOBS_DIR
        report_jobs.JOBS_DIR = Path(self.jobs_tmp.name) / "jobs"
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO units (code, name) VALUES ('99', 'یگان تست')")
            for i in range(2501):
                conn.execute(
                    "INSERT INTO equipment (tracking, plate, name, kind,"
                    " unit_code) VALUES (?, ?, 'سمند LX', 'سواری', '99')",
                    (f"EQ-{i:05d}", f"12ب{i:05d}-11"))

    def tearDown(self):
        report_jobs.JOBS_DIR = self._orig_jobs_dir
        self.jobs_tmp.cleanup()
        self.tmp.cleanup()

    def _client(self):
        return TestClient(api_module.app)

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

    def test_small_report_is_instant(self):
        """گزارش کوچک (۱ ردیف) همان‌جا PDF می‌دهد — ۲۰۰، بدون جاب."""
        with self._client() as client:
            resp = client.post("/api/reports/pdf", json={
                "entity": "equipment",
                "filters": [{"field": "plate", "op": "eq",
                             "value": "12ب00001-11"}]})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/pdf", resp.headers["content-type"])
        self.assertTrue(resp.content.startswith(b"%PDF-"))

    def test_threshold_small_vs_large(self):
        """آستانه ۲۰۰۰: ۱٬۰۰۰ ردیف فوری (۲۰۰) و ۲٬۵۰۱ ردیف جاب (۲۰۲)."""
        self.assertEqual(report_jobs.INSTANT_MAX_ROWS, 2000)
        with self._client() as client:
            small = client.post("/api/reports/pdf", json={
                "entity": "equipment",
                "filters": [{"field": "plate", "op": "contains",
                             "value": "12ب00"}]})
            self.assertEqual(small.status_code, 200, small.text)
            big = client.post("/api/reports/pdf", json={
                "entity": "equipment", "filters": []})
            self.assertEqual(big.status_code, 202, big.text)
            job = big.json()
            self.assertEqual(job["total"], 2501)
            self.assertIn(job["status"], ("preparing", "rendering"))
            self.assertTrue(job["job_id"])
            self._kill_job_worker(job["job_id"])

    def test_job_progress_completes_and_file_downloads(self):
        """جاب بزرگ: پیشرفت جلو می‌رود، ready می‌شود و فایل با GET
        مستقیم (attachment، بدون blob) همه ردیف‌ها را دارد."""
        with self._client() as client:
            resp = client.post("/api/reports/pdf", json={
                "entity": "equipment", "filters": []})
            self.assertEqual(resp.status_code, 202)
            job_id = resp.json()["job_id"]

            seen_rows = []
            status = None
            deadline = time.time() + 90
            while time.time() < deadline:
                resp = client.get(f"/api/reports/jobs/{job_id}")
                self.assertEqual(resp.status_code, 200, resp.text)
                status = resp.json()
                seen_rows.append(status["rows_rendered"])
                if status["status"] in ("ready", "failed"):
                    break
                time.sleep(0.2)
            self.assertEqual(status["status"], "ready", status)
            # پیشرفت واقعا جلو رفته، نه اینکه فقط ۰ و بعد ready:
            # یک مقدار میانی بین ۰ و total دیده شده باشد.
            self.assertTrue(any(0 < v < 2501 for v in seen_rows),
                            f"پیشرفت میانی دیده نشد: {seen_rows[:20]}")
            self.assertEqual(status["rows_rendered"], 2501)
            self.assertEqual(status["file_url"],
                             f"/api/reports/jobs/{job_id}/file")

            files = client.get(f"/api/reports/jobs/{job_id}/file")
            self.assertEqual(files.status_code, 200, files.text)
            self.assertIn("application/pdf",
                          files.headers["content-type"])
            self.assertIn("attachment",
                          files.headers["content-disposition"])
            self.assertTrue(files.content.startswith(b"%PDF-"))
            # ۲٬۵۰۱ ردیف بدون سقف: ~۲۲ ردیف در صفحه یعنی بالای ۱۰۰ صفحه.
            pages = len(re.findall(rb"/Type\s*/Page[^s]", files.content))
            self.assertGreaterEqual(pages, 100,
                                    f"فقط {pages} صفحه — ردیف‌ها کم شده‌اند؟")
            self.assertGreater(len(files.content), 500_000)

    def test_job_file_requires_ready(self):
        """فایل جابی که هنوز آماده نیست 409 می‌دهد، نه 404."""
        with self._client() as client:
            resp = client.post("/api/reports/pdf", json={
                "entity": "equipment", "filters": []})
            job_id = resp.json()["job_id"]
            files = client.get(f"/api/reports/jobs/{job_id}/file")
            self.assertEqual(files.status_code, 409)
            self._kill_job_worker(job_id)

    def test_worker_kill_marks_job_failed_and_backend_survives(self):
        """ایزولاسیون کرش (قلب راوند ۳۶): ورکر را وسط رندر SIGKILL کن —
        جاب «ناموفق» می‌شود با دلیل، ولی بک‌اند زنده می‌ماند و چت و
        health جواب می‌دهند."""
        with self._client() as client:
            resp = client.post("/api/reports/pdf", json={
                "entity": "equipment", "filters": []})
            job_id = resp.json()["job_id"]
            # تا وقتی ورکر واقعا در حال رندر است صبر کن، بعد بکشش.
            rendering = self._poll_until(client, job_id, ("rendering",),
                                         timeout=30)
            self.assertEqual(rendering["status"], "rendering")
            sidecar = json.loads(
                (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                    encoding="utf-8"))
            pid = sidecar["pid"]
            self.assertTrue(pid and pid > 0)
            os.kill(pid, signal.SIGKILL)

            failed = self._poll_until(client, job_id, ("failed",),
                                      timeout=30)
            self.assertEqual(failed["status"], "failed")
            self.assertTrue(failed["error"])

            # بک‌اند هنوز سر جایش است.
            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            fake = _fake_response(_fake_message("سلام"))
            with patch.object(config, "LLM_API_KEY", "test-key"), \
                    patch.object(config, "LLM_BASE_URL",
                                 "https://example.invalid/v1"), \
                    patch("maintenance.chat.ask", return_value=fake):
                chat = client.post("/api/chat",
                                   json={"message": "سلام"})
            self.assertEqual(chat.status_code, 200, chat.text)
            self.assertIn("سلام", chat.json()["reply"])

    def test_render_failure_marks_job_failed(self):
        """خطای رندر در ورکر (مثلا فونت نیست) فقط جاب را ناموفق می‌کند،
        با دلیل — نه بک‌اند را."""
        job = report_jobs.create_job(
            {"entity": "equipment", "filters": []}, 2501,
            fonts_dir=str(Path(self.tmp.name) / "no-fonts"))
        job_id = job["job_id"]
        with self._client() as client:
            failed = self._poll_until(client, job_id, ("failed",),
                                      timeout=30)
        self.assertEqual(failed["status"], "failed")
        self.assertIn("download_fonts.py", failed["error"])

    def test_unknown_job_404_and_bad_id(self):
        """جاب ناشناخته 404؛ شناسه نامعتبر (مثلا traversal) هم 404 است
        و هیچ فایلی خوانده نمی‌شود."""
        self.assertIsNone(report_jobs.get_job_status("../x"))
        self.assertIsNone(report_jobs.get_job_status("x" * 36))
        self.assertIsNone(report_jobs.get_job_status(None))
        with self._client() as client:
            self.assertEqual(
                client.get("/api/reports/jobs/nope").status_code, 404)
            self.assertEqual(
                client.get("/api/reports/jobs/nope/file").status_code, 404)
            missing = "123e4567-e89b-42d3-a456-426614174000"
            self.assertEqual(
                client.get(f"/api/reports/jobs/{missing}").status_code,
                404)

    def test_cleanup_removes_expired_jobs(self):
        """پاک‌سازی: جاب قدیمی (تمام‌شده یا نیمه‌کاره با ورکر مرده)
        پاک می‌شود؛ جاب تازه و جابِ در حال اجرا با ورکر زنده می‌ماند."""
        jobs_dir = report_jobs.JOBS_DIR
        jobs_dir.mkdir(parents=True, exist_ok=True)
        now = time.time()
        old_ready = "11111111-1111-4111-8111-111111111111"
        fresh_ready = "22222222-2222-4222-8222-222222222222"
        old_dead = "33333333-3333-4333-8333-333333333333"
        old_live = "44444444-4444-4444-8444-444444444444"
        for job_id, age, status, pid in (
                (old_ready, 7200, "ready", None),
                (fresh_ready, 60, "ready", None),
                (old_dead, 7200, "rendering", 999999),
                (old_live, 7200, "rendering", os.getpid())):
            data = {"job_id": job_id, "status": status, "entity": "equipment",
                    "title": "تجهیزها", "total": 10, "rows_rendered": 0,
                    "started_at": now - age, "updated_at": now - age,
                    "pid": pid, "error": None}
            (jobs_dir / f"{job_id}.json").write_text(
                json.dumps(data), encoding="utf-8")
            (jobs_dir / f"{job_id}.pdf").write_bytes(b"%PDF-1.4 fake")
        deleted = report_jobs.cleanup_report_jobs()
        self.assertGreaterEqual(deleted, 4)  # ۲ جاب × (json + pdf)
        self.assertFalse((jobs_dir / f"{old_ready}.json").exists())
        self.assertFalse((jobs_dir / f"{old_ready}.pdf").exists())
        self.assertFalse((jobs_dir / f"{old_dead}.json").exists())
        self.assertTrue((jobs_dir / f"{fresh_ready}.json").exists())
        self.assertTrue((jobs_dir / f"{fresh_ready}.pdf").exists())
        self.assertTrue((jobs_dir / f"{old_live}.json").exists())


if __name__ == "__main__":
    unittest.main()
