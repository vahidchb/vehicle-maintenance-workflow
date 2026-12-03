"""تست‌های راوند ۴۱ — رفع ویندوزی `_pid_alive` + مسابقه sidecar.

چرا این راند: دو باگ جدا که وحید ۲۰۲۶-۱۲-۰۳ با لاگ ثابت کرد:

۱) خاموشی سرور روی اولین poll دانلود (دوبار: کرش پنجم با CSV و
خاموشی تارا با PDF — هر دو «poll با ۲۰۰ برگشت → بلافاصله خاموشی
مرتب»، بدون ری‌لودر و بدون traceback). علت `_pid_alive` بود:
روی ویندوز `signal.CTRL_C_EVENT == 0` است، پس `os.kill(pid, 0)`
در CPython شاخه «فقط چک کن زنده است» را ندارد و مستقیم
`GenerateConsoleCtrlEvent(CTRL_C_EVENT, pid)` را صدا می‌زند —
یعنی یک رویداد Ctrl+C به کل کنسول می‌فرستد؛ سرور uvicorn آن را
می‌گیرد و مرتب خاموش می‌شود و ورکر زنده می‌ماند (SIGINT را نادیده
می‌گیرد). رفع: روی ویندوز هرگز os.kill — فقط
`OpenProcess` + `GetExitCodeProcess` از راه ctypes (بررسی خالص
وجود پروسه، بدون سیگنال). مسیر POSIX دست نخورده (آنجا
`os.kill(pid, 0)` واقعا فقط چک می‌کند).

۲) خطای CSV با WinError 2 روی `os.replace` فایل `<id>.json.tmp`:
`_write_sidecar` برای همه نویسنده‌های یک جاب یک tmp ثابت داشت؛
وقتی create_job و ورکر هم‌زمان sidecar می‌نوشتند، جایگزینیِ
دومی می‌مرد چون اولی همان tmp را برده بود. رفع: اسم tmp برای هر
بار نوشتن یکتاست (PID + تصادفی)، و create_job اول PID را در
sidecar می‌نویسد و بعد جاب را در صف می‌گذارد (قبلا برعکس بود و
ورکر همان لحظه شروع می‌کرد).

اجرا:
    python -m unittest discover -s tests -v

نکته: سوئیت روی لینوکس اجرا می‌شود، پس شاخه ویندوز با ماک
شبیه‌سازی می‌شود (os.name جعلی + ctypes.windll جعلی) — هیچ‌وقت
ctypes واقعی ویندوز لمس نمی‌شود و os.kill واقعی هم صدا زده
نمی‌شود.
"""
import json
import os
import tempfile
import threading
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

# کلید و آدرس ساختگی — فقط برای اینکه /api/chat رد نکند؛ ask موک است.
os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys_path = str(Path(__file__).resolve().parent.parent)
import sys
sys.path.insert(0, sys_path)

from maintenance import report_builder, report_jobs, store


class _FakeKernel32:
    """هسته جعلی ویندوز: OpenProcess / GetExitCodeProcess /
    GetLastError / CloseHandle — فقط همان‌قدر که
    `_pid_alive_windows` صدا می‌زند."""

    def __init__(self, live=True, access_denied=False, exited=False):
        self.live = live
        self.access_denied = access_denied
        self.exited = exited
        self.last_error = 0
        self.opened = []
        self.closed = []

    def OpenProcess(self, access, inherit, pid):
        self.opened.append(pid)
        if self.access_denied:
            self.last_error = 5  # ERROR_ACCESS_DENIED
            return 0
        if not self.live:
            self.last_error = 87  # ERROR_INVALID_PARAMETER
            return 0
        self.last_error = 0
        return 1234

    def GetExitCodeProcess(self, handle, ref):
        # پروسه خارج‌شده: هندل هست ولی کد خروج STILL_ACTIVE نیست.
        ref._obj.value = 0 if self.exited else 259
        return 1

    def GetLastError(self):
        return self.last_error

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return 1


class Round41Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.jobs_tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        self._orig_jobs_dir = report_jobs.JOBS_DIR
        report_jobs.JOBS_DIR = Path(self.jobs_tmp.name) / "jobs"

    def tearDown(self):
        report_jobs.JOBS_DIR = self._orig_jobs_dir
        self.jobs_tmp.cleanup()
        self.tmp.cleanup()

    def _sidecar(self, job_id):
        return json.loads(
            (report_jobs.JOBS_DIR / f"{job_id}.json").read_text(
                encoding="utf-8"))

    def _windows(self, kernel32):
        """شاخه nt را اجبار کن: os.name جعلی + ctypes.windll جعلی +
        os.kill که اگر صدا زده شد منفجر می‌شود. (context manager
        نیست — با ExitStack استفاده می‌شود.)

        ترتیب عمدی است: اول ctypes.windll پچ می‌شود (و ctypes با
        os.name واقعی «posix» ایمپورت می‌شود) و بعد os.name به nt
        می‌رود — اگر os.name اول nt می‌شد، ایمپورت تازه ctypes شاخه
        ویندوزی را می‌گرفت و `from _ctypes import FormatError` روی
        لینوکس می‌مرد.
        """
        fake_windll = types.SimpleNamespace(kernel32=kernel32)
        stack = []
        stack.append(mock.patch("ctypes.windll", fake_windll,
                                create=True))
        stack.append(mock.patch("os.name", "nt"))
        stack.append(mock.patch.object(
            os, "kill",
            side_effect=AssertionError(
                "os.kill روی مسیر ویندوز ممنوع است")))
        return stack

    def _run_windows(self, kernel32, fn):
        """fn را زیر سه پچ ویندوزی اجرا کن و stack را جمع کن."""
        import contextlib
        with contextlib.ExitStack() as stack:
            for p in self._windows(kernel32):
                stack.enter_context(p)
            return fn()

    # --- (الف) شاخه ویندوزی _pid_alive: هرگز os.kill، فقط OpenProcess ---

    def test_a1_windows_live_pid_is_true_and_never_calls_os_kill(self):
        kernel32 = _FakeKernel32(live=True)
        result = self._run_windows(
            kernel32, lambda: report_jobs._pid_alive(7900))
        self.assertTrue(result)
        self.assertEqual(kernel32.opened, [7900])
        self.assertEqual(kernel32.closed, [1234])

    def test_a2_windows_dead_pid_is_false(self):
        # پروسه خارج‌شده: OpenProcess هندل می‌دهد ولی کد خروج
        # STILL_ACTIVE نیست → False؛ هندل هم بسته می‌شود.
        kernel32 = _FakeKernel32(live=True, exited=True)
        result = self._run_windows(
            kernel32, lambda: report_jobs._pid_alive(7900))
        self.assertFalse(result)
        self.assertEqual(kernel32.closed, [1234])

    def test_a2b_windows_missing_pid_is_false_without_handle(self):
        # پروسه اصلا نیست: OpenProcess صفر برمی‌گرداند → False و
        # هندلی نیست که بسته شود.
        kernel32 = _FakeKernel32(live=False)
        result = self._run_windows(
            kernel32, lambda: report_jobs._pid_alive(7900))
        self.assertFalse(result)
        self.assertEqual(kernel32.closed, [])

    def test_a3_windows_access_denied_means_alive(self):
        kernel32 = _FakeKernel32(access_denied=True)
        result = self._run_windows(
            kernel32, lambda: report_jobs._pid_alive(7900))
        self.assertTrue(result)

    def test_a4_windows_openprocess_failure_is_false(self):
        # OpenProcess صفر برمی‌گرداند و GetLastError غیر از ۵ است
        # (نه دسترسی) → پروسه نیست.
        kernel32 = _FakeKernel32(live=False)
        result = self._run_windows(
            kernel32, lambda: report_jobs._pid_alive(7900))
        self.assertFalse(result)

    def test_a5_windows_invalid_pid_is_false_without_touching_kernel32(self):
        kernel32 = _FakeKernel32(live=True)
        for bad in (None, "", "abc"):
            result = self._run_windows(
                kernel32, lambda bad=bad: report_jobs._pid_alive(bad))
            self.assertFalse(result, f"pid={bad!r}")
        self.assertEqual(kernel32.opened, [])

    def test_a6_posix_path_unchanged_and_still_uses_os_kill(self):
        # مسیر POSIX دست نخورده: پروسه زنده True، مرده False، و
        # os.kill واقعا صدا زده می‌شود (نه ctypes).
        import subprocess
        proc = subprocess.Popen(["true"])
        proc.wait()
        dead_pid = proc.pid
        real_kill = os.kill
        with mock.patch.object(os, "kill", wraps=real_kill) as kill_mock:
            self.assertTrue(report_jobs._pid_alive(os.getpid()))
            self.assertFalse(report_jobs._pid_alive(dead_pid))
        self.assertTrue(kill_mock.called)

    # --- (ب) نوشتن هم‌زمان sidecar: بدون خطا، sidecar سالم ---

    def test_b1_concurrent_sidecar_writes_never_fail(self):
        job_id = str(uuid.uuid4())
        report_jobs._write_sidecar(job_id, {
            "job_id": job_id, "status": "preparing", "format": "pdf",
            "entity": "equipment", "title": "تجهیزها",
            "filename": "x.pdf", "total": 5000, "rows_rendered": 0,
            "started_at": time.time(), "error": None, "pid": None,
        })
        errors = []
        n_threads, n_rounds = 16, 40
        barrier = threading.Barrier(n_threads)

        def worker(n):
            try:
                for i in range(n_rounds):
                    barrier.wait(timeout=30)
                    report_jobs._update_sidecar(
                        job_id, rows_rendered=n * 1000 + i)
            except Exception as exc:  # noqa: BLE001 — جمع خطا برای assert
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(n,))
                   for n in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        self.assertFalse([t for t in threads if t.is_alive()],
                         "نخی گیر کرد")
        self.assertEqual(errors, [])
        data = self._sidecar(job_id)
        self.assertEqual(data["job_id"], job_id)
        self.assertIn("rows_rendered", data)

    def test_b2_no_tmp_files_left_after_writes(self):
        job_id = str(uuid.uuid4())
        for i in range(5):
            report_jobs._write_sidecar(job_id, {
                "job_id": job_id, "status": "preparing",
                "format": "csv", "rows_rendered": i,
                "started_at": time.time()})
        leftovers = list(report_jobs.JOBS_DIR.glob("*.json.tmp*"))
        self.assertEqual(leftovers, [])
        self.assertEqual(self._sidecar(job_id)["rows_rendered"], 4)

    # --- (ج) create_job: اول PID در sidecar، بعد put در صف ---

    def test_c_create_job_writes_pid_before_queue_put(self):
        spec = {"entity": "equipment", "filters": [],
                "sort_by": None, "sort_dir": "asc", "limit": 200}
        seen = {}

        class FakeQueue:
            def put(self, item):
                # ورکر همین لحظه جاب را برمی‌دارد — PID باید از قبل
                # در sidecar باشد، نه بعد از put.
                data = json.loads(
                    (report_jobs.JOBS_DIR
                     / f"{item['job_id']}.json").read_text(
                        encoding="utf-8"))
                seen["pid_at_put"] = data.get("pid")
                seen["item"] = item

        orig_pid = report_jobs._worker_pid
        orig_queue = report_jobs._worker_job_queue
        report_jobs._worker_pid = 4242
        report_jobs._worker_job_queue = FakeQueue()
        self.addCleanup(setattr, report_jobs, "_worker_pid", orig_pid)
        self.addCleanup(setattr, report_jobs, "_worker_job_queue",
                        orig_queue)
        with mock.patch.object(report_jobs, "ensure_worker",
                               return_value=True), \
                mock.patch.object(
                    report_builder, "prepare_report_query",
                    return_value={"sql": "SELECT 1", "params": [],
                                  "original_sql": "SELECT 1",
                                  "optimized": False, "order_sql": ""}):
            status = report_jobs.create_job(spec, total=5000,
                                            fmt="pdf",
                                            fonts_dir="/tmp")
        self.assertEqual(seen["pid_at_put"], 4242)
        self.assertEqual(status["status"], "preparing")

    # --- (د) cleanup: tmpهای یکتای sidecar هم پاک می‌شوند ---

    def test_d_cleanup_removes_unique_suffix_sidecar_tmps(self):
        old = time.time() - report_jobs.JOB_TTL_SECONDS - 100

        def _old_sidecar(job_id, status="ready"):
            report_jobs._write_sidecar(job_id, {
                "job_id": job_id, "status": status, "format": "pdf",
                "entity": "equipment", "title": "تجهیزها",
                "filename": "x.pdf", "total": 0, "rows_rendered": 0,
                "started_at": old, "error": None, "pid": None,
            })
            data = self._sidecar(job_id)
            data["updated_at"] = old
            data["started_at"] = old
            (report_jobs.JOBS_DIR / f"{job_id}.json").write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8")

        # جاب A منقضی: sidecar + tmp یکتا + tmp قدیمی با اسم ثابت.
        job_a = str(uuid.uuid4())
        _old_sidecar(job_a)
        tmp_a = report_jobs.JOBS_DIR / f"{job_a}.json.tmp.1234.abcd1234"
        tmp_a.write_text("{}", encoding="utf-8")
        os.utime(tmp_a, (old, old))
        legacy_a = report_jobs.JOBS_DIR / f"{job_a}.json.tmp"
        legacy_a.write_text("{}", encoding="utf-8")
        os.utime(legacy_a, (old, old))

        # جاب B تازه: sidecar + tmp باید بمانند.
        job_b = str(uuid.uuid4())
        report_jobs._write_sidecar(job_b, {
            "job_id": job_b, "status": "ready", "format": "pdf",
            "entity": "equipment", "title": "تجهیزها",
            "filename": "x.pdf", "total": 0, "rows_rendered": 0,
            "started_at": time.time(), "error": None, "pid": None,
        })
        tmp_b = report_jobs.JOBS_DIR / f"{job_b}.json.tmp.5678.efef5678"
        tmp_b.write_text("{}", encoding="utf-8")

        # tmp یتیم قدیمی بدون sidecar.
        orphan = report_jobs.JOBS_DIR / (
            f"{uuid.uuid4()}.json.tmp.9999.deadbeef")
        orphan.write_text("{}", encoding="utf-8")
        os.utime(orphan, (old, old))

        deleted = report_jobs.cleanup_report_jobs()
        self.assertGreater(deleted, 0)
        self.assertFalse(
            (report_jobs.JOBS_DIR / f"{job_a}.json").exists())
        self.assertFalse(tmp_a.exists())
        self.assertFalse(legacy_a.exists())
        self.assertTrue(
            (report_jobs.JOBS_DIR / f"{job_b}.json").exists())
        self.assertTrue(tmp_b.exists())
        self.assertFalse(orphan.exists())


if __name__ == "__main__":
    unittest.main()
