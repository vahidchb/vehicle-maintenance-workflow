"""راوند ۵۰ — ارزیابی با پلاک خام ذخیره می‌شد و مرحله پیداش نمی‌کرد.

تست وحید (۲۰۲۶-۱۲-۱۴، بعد از راوند ۴۹): خودروی جدید + ارزیابی تازه،
بعد «خرابی: گیربکس و جعبه دنده و باتری خرابه»؛ register_fault دو بار
با «قدم ثبت خرابی الان نوبت نیست؛ قدم بعدی ثبت تجهیز یا ثبت ارزیابی
است» رد شد، در حالی که ارزیابی ثبت شده بود.

علت (بازتولیدشده): add_evaluation پلاک را خام ذخیره می‌کرد؛ مدل
پلاک را با ارقام فارسی/شکل «ایران ۴۱» فرستاده بود، پس
evaluations_for_plate(پلاک کانونی) صفر ردیف می‌داد و قدم خرابی
مجاز نمی‌شد. add_vehicle از قبل نرمال می‌کرد، ارزیابی نه.

رفع راوند ۵۰: نوشتن ارزیابی با پلاک ذخیره‌شده خود خودرو.
رفع ریشه‌ای راوند ۵۱: ارزیابی با equipment_id به تجهیز وصل است و
پلاک اصلاً روی ارزیابی ذخیره نمی‌شود؛ شکل پلاک دیگر مهم نیست.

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

from maintenance import store, workflow
from maintenance.chat import _allowed_chain_steps


class EvaluationPlateCanonicalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store.set_db_path(str(Path(self.tmp.name) / "test.db"))
        store.init_db()
        store.add_vehicle("45ن445-41", "سمند LX", unit="یگان تست")

    def tearDown(self):
        self.tmp.cleanup()

    def test_evaluation_stored_with_canonical_plate(self):
        for raw in ("۴۵ن۴۴۵-۴۱", "45ن445-ایران 41", "45ن44541"):
            res = workflow.register_evaluation_step(raw, summary="ارزیابی")
            self.assertTrue(res["ok"], raw)
            ev = store.get_evaluation(res["tracking"])
            self.assertEqual(ev["plate"], "45ن445-41", raw)
        self.assertEqual(len(store.evaluations_for_plate("45ن445-41")), 3)
        self.assertIn("fault", _allowed_chain_steps(None, "45ن445-41"))

    def test_legacy_raw_plate_rows_still_found(self):
        # راوند ۵۱: ردیف قدیمیِ پلاک خام موقع مهاجرت فارن‌کی با
        # equipment_id به تجهیز وصل می‌شود (تست مهاجرت در
        # test_round51_fk.py)؛ اینجا همان وضعیت بعد از مهاجرت است:
        # رابطه با آیدی است و پلاک DTO کانونی برمی‌گردد.
        from maintenance import db
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO evaluations (tracking, equipment_id,"
                " subsystem, note, date, created_by, readiness, status,"
                " summary, extra_data) VALUES ('EV-900',"
                " (SELECT tracking FROM equipment"
                "  WHERE plate = '45ن445-41'),"
                " '', '', '1405/09/23', 'شما', 100, 'عملیاتی',"
                " 'قدیمی', '{}')")
        found = store.evaluations_for_plate("45ن445-41")
        self.assertEqual([e["tracking"] for e in found], ["EV-900"])
        self.assertEqual(
            store.latest_evaluation_for_plate("45ن445-41")["tracking"],
            "EV-900")
        self.assertIn("fault", _allowed_chain_steps(None, "45ن445-41"))


if __name__ == "__main__":
    unittest.main()
