"""تست‌های راوند ۴۰ — ورکر دائمی گزارش (یک پروسه برای همه جاب‌ها).

چرا این راند: راند ۳۶ تا ۳۸ برای هر جاب یک ورکر تازه spawn می‌کردند؛
روی ویندوز spawn فرزند را وادار می‌کند کل زنجیره ایمپورت را از نو
از دیسک بخواند — چند ثانیه سکوت در ترمینال — و وحید چهار بار پشت
سر هم Ctrl+C زد چون فکر کرد هنگ کرده و هر بار کل بک‌اند مرد
(آخرین‌بار موقع ایمپورت reportlab؛ قبل‌ترش openai — عقب‌انداختن
ایمپورت فقط سکوت را جابه‌جا می‌کرد، نه حذف). حالا یک ورکر دائمی هست:
یک بار موقع استارت بک‌اند بالا می‌آید، ایمپورت‌های سنگین را یک بار
می‌کند و برای همه جاب‌ها زنده می‌ماند؛ اگر بمیرد، بک‌اند همان لحظه
جابِ در حال ساخت را «ناموفق» می‌کند و برای جاب بعدی ورکر تازه
می‌سازد — بدون ری‌استارت بک‌اند.

اجرا:
    python -m unittest discover -s tests -v

نکته spawn: مثل راند ۳۶ — این فایل هیچ کار جانبی در سطح ماژول
نمی‌کند (فقط تعریف تست). ورکر بین تست‌های این فایل (و فایل‌های
دیگر) مشترک است — هر تست که ورکر گرم می‌خواهد اول
`_warm_worker` را صدا می‌زند؛ هر تست که ورکر را می‌کشد، تست بعدی
با ensure_worker دوباره می‌سازدش.

دیتابیس تست: ۲٬۱۰۱ تجهیز با SQL مستقیم (سریع)؛ آستانه مسیر فوری
۲۰۰۰ ردیف است، پس گزارش بدون فیلتر جاب می‌شود.
"""
import ast
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

# کلید و آدرس ساختگی — فقط برای اینکه /api/chat رد نکند؛ ask موک است.
os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import db, report_builder, report_jobs, store

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Round40Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.jobs_tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        self._orig_jobs_dir = report_jobs.JOBS_DIR
        report_jobs.JOBS_DIR = Path(self.jobs_tmp.name) / "jobs"
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO units (code, name) VALUES ('99', 'یگان تست')")
            conn.executemany(
                "INSERT INTO equipment (tracking, plate, name, kind,"
                " unit_code) VALUES (?, ?, 'سمند LX', 'سواری', '99')",
                [(f"EQ-{i:05d}", f"12ب{i:05d}-11")
                 for i in range(2101)])

    def tearDown(self):
        report_jobs.JOBS_DIR = self._orig_jobs_dir
        self.jobs_tmp.cleanup()
        self.tmp.cleanup()

    def _spec(self):
        return {"entity": "equipment", "filters": [],
                "sort_by": None, "sort_dir": "asc", "limit": 200}

    def _warm_worker(self, timeout=15):
        """ورکر را گرم کن (اگر مرده، تازه بساز) و تا ready صبر کن؛
        وضعیت نهایی را بده. بدون این، اولین جاب هر تست spawn سرد
        می‌خورد و اندازه‌گیری «پیشرفت زیر ۱ ثانیه» معنا ندارد."""
        self.assertTrue(report_jobs.ensure_worker())
        deadline = time.monotonic() + timeout
        status = report_jobs.worker_status()
        while time.monotonic() < deadline:
            if status["ready"]:
                return status
            time.sleep(0.1)
            status = report_jobs.worker_status()
        self.fail(f"ورکر در {timeout} ثانیه ready نشد: {status}")

    def _warm_optimizer_cache(self, spec):
        """کش بازبینی بهینه‌ساز را برای این spec گرم کن — وگرنه اولین
        prepare_report_query در create_job تلاش ناموفقِ بازبینی مدل
        را می‌کند (~۲ ثانیه در سندباکس، بدون کلید) و زمان‌سنجی
        «پیشرفت ورکر» را آلوده می‌کند. آن هزینه مال راند ۳۸ است،
        نه ورکر؛ روی PC وحید کش را COUNT چت گرم کرده."""
        report_builder.prepare_report_query(spec)

    def _sidecar(self, job_id):
        return json.loads(
            (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                encoding="utf-8"))

    def _poll_status(self, job_id, wanted, timeout=90):
        """وضعیت جاب را (بدون HTTP) بپرس تا یکی از wanted شود."""
        status = None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = report_jobs.get_job_status(job_id)
            self.assertIsNotNone(status, f"جاب {job_id} ناپدید شد")
            if status["status"] in wanted:
                return status
            time.sleep(0.1)
        self.fail(f"جاب {job_id} در {timeout} ثانیه به {wanted} نرسید؛ "
                  f"آخرین وضعیت: {status}")

    def _kill_pid(self, pid, sig=signal.SIGKILL):
        try:
            os.kill(pid, sig)
        except OSError:
            pass

    # (الف) استفاده دوباره ورکر + پیشرفت زیر ۱ ثانیه روی ورکر گرم
    def test_a_worker_reused_and_first_progress_under_one_second(self):
        """دو جاب پشت سر هم (PDF بعد CSV) در همان ورکر با همان PID
        ساخته می‌شوند و اولین پیشرفت جاب روی ورکر گرم زیر ۱ ثانیه
        می‌آید — راند ۳۸ با spawn تازه ۱٫۲۵–۱٫۴۹ ثانیه بود."""
        self._warm_worker()
        spec = self._spec()
        self._warm_optimizer_cache(spec)
        before = report_jobs.worker_status()
        pid0 = before["pid"]
        self.assertTrue(pid0 and pid0 > 0)

        t0 = time.monotonic()
        job1 = report_jobs.create_job(spec, 2101, fmt="pdf")
        job1_id = job1["job_id"]
        first_rendering = None
        final1 = None
        while time.monotonic() - t0 < 60:
            final1 = report_jobs.get_job_status(job1_id)
            if first_rendering is None and final1["status"] in (
                    "rendering", "ready"):
                first_rendering = time.monotonic() - t0
            if final1["status"] in ("ready", "failed"):
                break
            time.sleep(0.05)
        self.assertEqual(final1["status"], "ready", final1)
        self.assertEqual(final1["rows_rendered"], 2101)
        self.assertIsNotNone(first_rendering)
        self.assertLess(
            first_rendering, 1.0,
            f"اولین پیشرفت روی ورکر گرم {first_rendering:.2f} ثانیه "
            "طول کشید — باید زیر ۱ ثانیه باشد.")
        self.assertEqual(self._sidecar(job1_id)["pid"], pid0)

        # جاب دوم (CSV) همان ورکر را می‌گیرد — PID همان، spawn تازه نیست.
        job2 = report_jobs.create_job(spec, 2101, fmt="csv")
        final2 = self._poll_status(job2["job_id"], ("ready", "failed"))
        self.assertEqual(final2["status"], "ready", final2)
        self.assertEqual(final2["rows_rendered"], 2101)
        self.assertEqual(self._sidecar(job2["job_id"])["pid"], pid0)
        after = report_jobs.worker_status()
        self.assertEqual(after["pid"], pid0)
        self.assertEqual(after["spawn_count"], before["spawn_count"])
        self.assertIs(self._sidecar(job1_id).get("openai_loaded"), False)
        self.assertIs(self._sidecar(job2["job_id"]).get("openai_loaded"),
                      False)

    # (ب) کشتن ورکر وسط رندر → جاب ناموفق + بک‌اند زنده + جاب بعدی کار می‌کند
    def test_b_kill_mid_render_then_next_job_works_after_respawn(self):
        """قلب راند ۴۰: ورکر را وسط رندر SIGKILL کن — جاب «ناموفق»
        می‌شود با دلیل، بک‌اند زنده می‌ماند (health + chat) و جاب
        بعدی بدون ری‌استارت بک‌اند با ورکر تازه (PID تازه) کامل
        می‌شود. این همان سناریویی است که قبلاً چهار بار کل بک‌اند
        را می‌کشت."""
        self._warm_worker()
        spec = self._spec()
        job1 = report_jobs.create_job(spec, 2101, fmt="pdf")
        job1_id = job1["job_id"]
        rendering = self._poll_status(job1_id, ("rendering",), timeout=30)
        self.assertEqual(rendering["status"], "rendering")
        old_pid = self._sidecar(job1_id)["pid"]
        self.assertTrue(old_pid and old_pid > 0)
        spawn_before = report_jobs.worker_status()["spawn_count"]

        self._kill_pid(old_pid, signal.SIGKILL)
        failed = self._poll_status(job1_id, ("failed",), timeout=30)
        self.assertEqual(failed["status"], "failed")
        self.assertTrue(failed["error"])

        # بک‌اند هنوز سر جایش است.
        with TestClient(api_module.app) as client:
            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)

        # جاب بعدی — بدون ری‌استارت بک‌اند — با ورکر تازه کامل می‌شود.
        job2 = report_jobs.create_job(spec, 2101, fmt="csv")
        final2 = self._poll_status(job2["job_id"], ("ready", "failed"),
                                   timeout=60)
        self.assertEqual(final2["status"], "ready", final2)
        self.assertEqual(final2["rows_rendered"], 2101)
        new_pid = self._sidecar(job2["job_id"])["pid"]
        self.assertTrue(new_pid and new_pid != old_pid,
                        f"ورکر تازه ساخته نشد (PID هنوز {new_pid})")
        after = report_jobs.worker_status()
        self.assertEqual(after["pid"], new_pid)
        self.assertGreater(after["spawn_count"], spawn_before)

    # (ج) ایمپورت spawn ورکر نه openai می‌خواهد نه reportlab
    def test_c_spawn_import_is_light_no_openai_no_reportlab(self):
        """در یک پروسه spawn تازه، ایمپورت maintenance.report_jobs
        نه openai را لود می‌کند نه reportlab را و زیر ~۱٫۵ ثانیه
        تمام می‌شود — زنجیره کرش چهارم (report_jobs:59 ←
        pdf_report:34 ← reportlab.platypus) از سطح ماژول حذف شده."""
        proc = subprocess.run(
            [sys.executable,
             str(PROJECT_ROOT / "tests" / "spawn_import_probe.py")],
            capture_output=True, text=True, timeout=60,
            cwd=str(PROJECT_ROOT))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = ast.literal_eval(proc.stdout.strip())
        self.assertFalse(result["openai_loaded"],
                         "ایمپورت ورکر هنوز openai را لود می‌کند.")
        self.assertFalse(result["reportlab_loaded"],
                         "ایمپورت ورکر هنوز reportlab را لود می‌کند.")
        self.assertLessEqual(result["import_s"], 1.5,
                             f"ایمپورت ورکر {result['import_s']} ثانیه "
                             "طول کشید — باید زیر ~۱٫۵ ثانیه باشد.")

    # (د) جاب تمام‌شده بعد از مرگ ورکر هنوز دانلود می‌شود
    def test_d_finished_job_survives_worker_death(self):
        """جاب ready فایلش روی دیسک است: ورکر را بکش (مرگ وسط راه،
        نه ری‌استارت بک‌اند) و فایل جاب تمام‌شده هنوز با GET مستقیم
        دانلود می‌شود — و جاب بعدی هم با ورکر تازه کار می‌کند."""
        self._warm_worker()
        spec = self._spec()
        job1 = report_jobs.create_job(spec, 2101, fmt="csv")
        final1 = self._poll_status(job1["job_id"], ("ready", "failed"))
        self.assertEqual(final1["status"], "ready", final1)
        pid = self._sidecar(job1["job_id"])["pid"]
        self._kill_pid(pid, signal.SIGTERM)
        time.sleep(0.5)
        # جاب بعدی ورکر تازه می‌سازد و کامل می‌شود.
        job2 = report_jobs.create_job(spec, 2101, fmt="csv")
        final2 = self._poll_status(job2["job_id"], ("ready", "failed"))
        self.assertEqual(final2["status"], "ready", final2)
        # فایل جاب اول (تمام‌شده) هنوز دانلود می‌شود.
        with TestClient(api_module.app) as client:
            files = client.get(f"/api/reports/jobs/{job1['job_id']}/file")
        self.assertEqual(files.status_code, 200, files.text)
        self.assertIn("text/csv", files.headers["content-type"])
        self.assertTrue(files.content.startswith(b"\xef\xbb\xbf"))

    # (ه) استارت بک‌اند معطل ورکر نمی‌شود، ولی ورکر زود ready می‌شود
    def test_e_worker_ready_does_not_block_backend_startup(self):
        """ورکر موقع استارت بک‌اند در پس‌زمینه بالا می‌آید: ورود
        TestClient (یعنی Application startup complete) نباید به‌خاطر
        ورکر طول بکشد، و ورکر باید کمی بعد ready شود. (راند ۳۹
        استارت را به ~۱٫۵ ثانیه رساند — ورکر نباید آن را خراب کند.)"""
        report_jobs.shutdown_worker()
        t0 = time.monotonic()
        with TestClient(api_module.app) as client:
            entered_at = time.monotonic() - t0
            self.assertLess(entered_at, 10,
                            f"استارت بک‌اند {entered_at:.1f} ثانیه طول "
                            "کشید — ورکر نباید استارت را معطل کند.")
            ready_at = None
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                st = report_jobs.worker_status()
                if st["ready"]:
                    ready_at = time.monotonic() - t0
                    break
                time.sleep(0.1)
            self.assertIsNotNone(ready_at,
                                 "ورکر بعد از استارت بک‌اند ready نشد.")
            self.assertLess(ready_at, 15,
                            f"ورکر {ready_at:.1f} ثانیه بعد از استارت "
                            "ready شد — باید زودتر گرم شود.")
            self.assertEqual(client.get("/api/health").status_code, 200)

    # (و) ورکر گیرکرده (۱۰ دقیقه بدون پیشرفت) کشته و تازه می‌شود
    def test_f_stalled_worker_is_terminated_and_respawned(self):
        """sidecar جعلی: جاب «rendering» با PID ورکر زنده ولی
        updated_at مال ۱۱ دقیقه پیش — poll باید جاب را «ناموفق»
        کند، ورکر گیرکرده را بکشد و ورکر تازه بسازد تا صف جلو برود."""
        self._warm_worker()
        old = report_jobs.worker_status()
        old_pid = old["pid"]
        spawn_before = old["spawn_count"]
        job_id = "55555555-5555-4555-8555-555555555555"
        now = time.time()
        (report_jobs.JOBS_DIR).mkdir(parents=True, exist_ok=True)
        (report_jobs.JOBS_DIR / f"{job_id}.json").write_text(
            json.dumps({"job_id": job_id, "status": "rendering",
                        "format": "pdf", "entity": "equipment",
                        "title": "تجهیزها", "total": 2101,
                        "rows_rendered": 500, "started_at": now - 700,
                        "updated_at": now - 700, "pid": old_pid,
                        "error": None}),
            encoding="utf-8")
        failed = report_jobs.get_job_status(job_id)
        self.assertIsNotNone(failed)
        self.assertEqual(failed["status"], "failed")
        self.assertIn("۱۰ دقیقه", failed["error"])
        # ورکر قدیمی مرده و ورکر تازه زنده است.
        with self.assertRaises(OSError):
            os.kill(old_pid, 0)
        after = report_jobs.worker_status()
        self.assertTrue(after["alive"])
        self.assertTrue(after["pid"] and after["pid"] != old_pid)
        self.assertGreater(after["spawn_count"], spawn_before)
        # جاب بعدی با ورکر تازه کار می‌کند.
        job2 = report_jobs.create_job(self._spec(), 2101, fmt="csv")
        final2 = self._poll_status(job2["job_id"], ("ready", "failed"))
        self.assertEqual(final2["status"], "ready", final2)

    # (ز) ورکر SIGINT را نادیده می‌گیرد — Ctrl+C مال بک‌اند است، نه ورکر
    def test_g_worker_ignores_sigint(self):
        """Ctrl+C در ترمینال (SIGINT) نباید ورکر را بکشد — همان
        سیگنالی که چهار بار ورکر را موقع ایمپورت کشت و بک‌اند هم
        همراهش مرد. روی POSIX تست می‌شود."""
        if os.name != "posix":
            self.skipTest("SIGINT فقط روی POSIX تست می‌شود.")
        self._warm_worker()
        pid = report_jobs.worker_status()["pid"]
        self.assertTrue(pid and pid > 0)
        self._kill_pid(pid, signal.SIGINT)
        time.sleep(0.5)
        after = report_jobs.worker_status()
        self.assertTrue(after["alive"],
                        "ورکر با SIGINT مرد — باید نادیده‌اش بگیرد.")
        self.assertEqual(after["pid"], pid)
        job = report_jobs.create_job(self._spec(), 2101, fmt="csv")
        final = self._poll_status(job["job_id"], ("ready", "failed"))
        self.assertEqual(final["status"], "ready", final)

    # (ح) فونت خراب بعد از جاب خوب هم خطا می‌دهد (کش ثبت فونت)
    def test_h_bad_fonts_dir_fails_even_after_good_job(self):
        """رگرسیون ورکر دائمی: کش `_fonts_registered` در pdf_report
        فقط یک بار چک می‌کرد — جاب اول با فونت خوب، جاب دوم با پوشه
        خالی را هم موفق می‌کرد (در ورکر تک‌مصرف راند ۳۶ هر جاب پروسه
        تازه داشت و این دیده نمی‌شد). حالا پوشه خراب باید «ناموفق»
        شود، حتی بعد از یک جاب خوب در همان ورکر."""
        self._warm_worker()
        spec = self._spec()
        good = report_jobs.create_job(spec, 2101, fmt="pdf")
        final_good = self._poll_status(good["job_id"],
                                       ("ready", "failed"))
        self.assertEqual(final_good["status"], "ready", final_good)
        bad = report_jobs.create_job(
            spec, 2101, fmt="pdf",
            fonts_dir=str(Path(self.tmp.name) / "no-fonts"))
        failed = self._poll_status(bad["job_id"], ("failed",),
                                   timeout=30)
        self.assertEqual(failed["status"], "failed")
        self.assertIn("download_fonts.py", failed["error"])

    # (ط) خاموشی صریح ورکر + جاب بعدی ورکر تازه می‌سازد
    def test_i_shutdown_worker_then_next_job_respawns(self):
        """shutdown_worker ورکر را تمیز خاموش می‌کند؛ جاب بعدی ورکر
        تازه می‌سازد و کامل می‌شود — بدون ری‌استارت بک‌اند."""
        self._warm_worker()
        before = report_jobs.worker_status()
        old_pid = before["pid"]
        report_jobs.shutdown_worker()
        after = report_jobs.worker_status()
        self.assertFalse(after["alive"])
        self.assertIsNone(after["pid"])
        job = report_jobs.create_job(self._spec(), 2101, fmt="csv")
        final = self._poll_status(job["job_id"], ("ready", "failed"))
        self.assertEqual(final["status"], "ready", final)
        new_pid = self._sidecar(job["job_id"])["pid"]
        self.assertTrue(new_pid and new_pid != old_pid)
        self.assertGreater(report_jobs.worker_status()["spawn_count"],
                           before["spawn_count"])


if __name__ == "__main__":
    unittest.main()
