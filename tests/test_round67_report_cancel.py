"""تست راوند ۶۷ — دکمه «توقف» دانلود گزارش.

لغو جاب در حال ساخت (وضعیت cancelled + پاک‌شدن فایل نیمه‌کاره)،
همکاری ورکر وسط رندر (progress_cb لغو را می‌بیند و رها می‌کند)،
لغو جاب ناشناخته/تمام‌شده و مسیر API.
"""
import os
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import csv_report, report_jobs, store


class ReportCancelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test.db")
        store.set_db_path(self.db_path)
        store.init_db()
        self._orig_jobs_dir = report_jobs.JOBS_DIR
        report_jobs.JOBS_DIR = Path(self.tmp.name) / "jobs"
        report_jobs.JOBS_DIR.mkdir(parents=True)

    def tearDown(self):
        report_jobs.JOBS_DIR = self._orig_jobs_dir
        self.tmp.cleanup()

    def _make_job(self, status="rendering", fmt="csv"):
        job_id = str(uuid.uuid4())
        now = time.time()
        report_jobs._write_sidecar(job_id, {
            "job_id": job_id, "status": status, "format": fmt,
            "entity": "equipment", "title": "تجهیزها",
            "filename": "report.csv", "total": 5000,
            "rows_rendered": 1000, "started_at": now,
            "updated_at": now, "pid": os.getpid(), "error": None,
        })
        return job_id

    def test_cancel_running_job_removes_partial_file(self):
        job_id = self._make_job()
        tmp_file = report_jobs.JOBS_DIR / f"{job_id}.csv.tmp"
        tmp_file.write_bytes(b"partial")
        status = report_jobs.cancel_job(job_id)
        self.assertEqual(status["status"], "cancelled")
        self.assertFalse(tmp_file.exists())
        # poll بعدی هم cancelled می‌ماند، failed نمی‌شود
        self.assertEqual(
            report_jobs.get_job_status(job_id)["status"], "cancelled")
        # فایل جاب لغوشده داده نمی‌شود
        self.assertEqual(report_jobs.job_file(job_id), (None, None))

    def test_cancel_unknown_and_done_job(self):
        self.assertIsNone(report_jobs.cancel_job(str(uuid.uuid4())))
        self.assertIsNone(report_jobs.cancel_job("not-a-job"))
        job_id = self._make_job(status="ready")
        (report_jobs.JOBS_DIR / f"{job_id}.csv").write_bytes(b"done")
        status = report_jobs.cancel_job(job_id)
        self.assertEqual(status["status"], "ready")  # دست نخورد
        self.assertTrue((report_jobs.JOBS_DIR / f"{job_id}.csv").exists())

    def test_worker_stops_mid_render_on_cancel(self):
        """ورکر وسط نوشتن، لغو را در progress_cb می‌بیند و رها می‌کند."""
        job_id = self._make_job(status="preparing")
        spec = {"entity": "equipment", "filters": []}

        def fake_write_csv(spec_, total, f, progress_cb=None, **kw):
            f.write(b"row\n")
            report_jobs.cancel_job(job_id)  # کاربر «توقف» زد
            progress_cb(1000, total)  # باید ReportCancelled بدهد
            return total

        with patch.object(csv_report, "write_csv", fake_write_csv):
            report_jobs._csv_job_worker(
                job_id, spec, 5000, self.db_path,
                str(report_jobs.JOBS_DIR))
        data = report_jobs._read_sidecar(job_id)
        self.assertEqual(data["status"], "cancelled")
        self.assertFalse((report_jobs.JOBS_DIR / f"{job_id}.csv").exists())
        self.assertFalse(
            (report_jobs.JOBS_DIR / f"{job_id}.csv.tmp").exists())

    def test_worker_skips_job_cancelled_while_queued(self):
        job_id = self._make_job(status="preparing")
        report_jobs.cancel_job(job_id)
        spec = {"entity": "equipment", "filters": []}
        with patch.object(csv_report, "write_csv") as write:
            report_jobs._csv_job_worker(
                job_id, spec, 5000, self.db_path,
                str(report_jobs.JOBS_DIR))
        write.assert_not_called()
        self.assertEqual(
            report_jobs._read_sidecar(job_id)["status"], "cancelled")

    def test_cancel_api(self):
        client = TestClient(api_module.app)
        job_id = self._make_job()
        res = client.post(f"/api/reports/jobs/{job_id}/cancel")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "cancelled")
        res = client.post(f"/api/reports/jobs/{uuid.uuid4()}/cancel")
        self.assertEqual(res.status_code, 404)


if __name__ == "__main__":
    unittest.main()
