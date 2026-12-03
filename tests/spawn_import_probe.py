"""Probe راند ۳۷ — زمان ایمپورت report_jobs در یک پروسه spawn تازه.

اجرا: python tests/spawn_import_probe.py
چاپ می‌کند: زمان ایمپورت ماژول ورکر در فرزند + آیا openai لود شده +
زمان کل spawn. ریشه مشکل (باگ ویندوز): report_builder بهینه‌ساز را
در سطح ماژول ایمپورت می‌کرد و زنجیره‌اش (query_optimizer → llm →
openai) هر spawn را ~۲ ثانیه ساکت نگه می‌داشت؛ با ایمپورت تنبل
(راوند ۳۷) ایمپورت ورکر زیر ~۱ ثانیه است و openai لود نمی‌شود.
"""
import multiprocessing
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _child(q):
    t0 = time.time()
    import maintenance.report_jobs  # noqa: F401
    dt = time.time() - t0
    # راوند ۴۰: به‌جز openai، reportlab هم نباید لود شده باشد —
    # زنجیره کرش چهارم از ایمپورت pdf_report در سطح ماژول report_jobs
    # می‌آمد (report_jobs:59 ← pdf_report:34 ← reportlab.platypus).
    q.put({"import_s": round(dt, 2),
           "openai_loaded": "openai" in sys.modules,
           "reportlab_loaded": "reportlab" in sys.modules})


def main():
    ctx = multiprocessing.get_context("spawn")
    q = ctx.SimpleQueue()
    t0 = time.time()
    p = ctx.Process(target=_child, args=(q,))
    p.start()
    result = q.get()
    p.join()
    result["spawn_total_s"] = round(time.time() - t0, 2)
    print(result)


if __name__ == "__main__":
    main()
