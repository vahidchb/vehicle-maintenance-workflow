"""تست آمار ماژول‌ها از مسیر API (راوند ۲۳).

/api/modules باید تعداد هر ماژول را با COUNT(*) برگرداند، نه با خواندن
کل لیست — با ۶ میلیون ارزیابی، خواندن لیست جواب چند گیگابایتی می‌ساخت
و صفحه خانه صفر نشان می‌داد.

اجرا:
    python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TOKEN_HARBOR_API_KEY", "test-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

import api as api_module
from maintenance import db, store


class ModulesCountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def _counts(self):
        with TestClient(api_module.app) as client:
            res = client.get("/api/modules")
        self.assertEqual(res.status_code, 200)
        return {m["key"]: m["count"] for m in res.json()["modules"]}

    def test_01_counts_match_inserted_rows(self):
        """بعد از درج ردیف، تعداد همان ماژول دقیقاً همان‌قدر زیاد شود."""
        before = self._counts()
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO equipment (tracking, plate, name, kind)"
                " VALUES ('EQ-900', '11ب111-11', 'سمند', 'سواری')")
            conn.execute(
                "INSERT INTO evaluations (tracking, equipment_id, subsystem, summary)"
                " VALUES ('EV-900', (SELECT tracking FROM equipment WHERE plate='11ب111-11'), 'موتور', 'تست')")
            conn.execute(
                "INSERT INTO repair_requests (tracking, evaluation_id, description, status)"
                " VALUES ('REQ-900', 'EV-900', 'تست', 'در انتظار تایید')")
            conn.execute(
                "INSERT INTO work_orders (tracking, request_id, shop, parts, status)"
                " VALUES ('WO-900', 'REQ-900', 'تعمیرگاه تست', '[]', 'باز')")
            conn.commit()
        after = self._counts()
        self.assertEqual(after["equipment"], before["equipment"] + 1)
        self.assertEqual(after["evaluations"], before["evaluations"] + 1)
        self.assertEqual(after["requests"], before["requests"] + 1)
        self.assertEqual(after["work_orders"], before["work_orders"] + 1)

    def test_02_no_records_in_response(self):
        """جواب /api/modules فقط تعداد است، نه لیست رکوردها."""
        with TestClient(api_module.app) as client:
            res = client.get("/api/modules")
        self.assertEqual(res.status_code, 200)
        for module in res.json()["modules"]:
            self.assertNotIn("records", module)
            self.assertIn("count", module)

    def test_03_unknown_module_key_raises(self):
        """کلید نامعتبر ماژول، KeyError بدهد (نه کوئری روی جدول دلخواه)."""
        with self.assertRaises(KeyError):
            store.count_module_records("equipment; DROP TABLE equipment")
