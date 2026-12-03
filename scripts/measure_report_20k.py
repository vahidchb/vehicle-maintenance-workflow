"""اندازه‌گیری سرتاسری گزارش روی دیتابیس ۲۰ هزارتایی (تشخیصی — راوند ۴۲).

اجرا (در پوشه پروژه، با venv فعال):
    python scripts/measure_report_20k.py
    python scripts/measure_report_20k.py --db /tmp/demo-20k.db

هدف وحید: هر گزارش تا ~۲۰ هزار ردیف، از کلیک تا فایل، زیر ۳۰ ثانیه —
کوئری + رندر + PDF/Excel/CSV. spec اندازه‌گیری: نمای تجهیزات، بدون
فیلتر (دقیقا ۲۰٬۰۰۰ ردیف). اگر دیتابیس نباشد، همین اسکریپت آن را با
seed_big_demo.py می‌سازد (~۱۵ ثانیه).

برای هر فرمت چاپ می‌کند: COUNT (ثانیه)، خواندن ردیف‌ها (ثانیه)،
رندر مستقیم (ثانیه — شامل خواندن ردیف‌ها)، و سرتاسری کلیک‌تا‌فایل
(ثانیه — از create_job تا ready شدن جاب در ورکر پس‌زمینه، یعنی همان
مسیری که کاربر با دکمه دانلود می‌رود). خروج ۰ یعنی همه فرمت‌ها زیر
۳۰ ثانیه‌اند و رندر PDF زیر ۱۰ ثانیه؛ وگرنه ۱ است.
"""
import argparse
import io
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

PDF_RENDER_TARGET_S = 10.0
TOTAL_TARGET_S = 30.0


def _ensure_db(db_path: Path) -> None:
    if db_path.is_file():
        print(f"DB: {db_path} (موجود)")
        return
    print(f"DB نیست — می‌سازم: {db_path}")
    t0 = time.monotonic()
    subprocess.run(
        [sys.executable, "scripts/seed_big_demo.py", "--db", str(db_path),
         "--equipment", "20000", "--clean"],
        cwd=str(PROJECT_ROOT), check=True)
    print(f"ساخته شد در {time.monotonic() - t0:.1f} ثانیه")


def _poll_ready(job_id, timeout=300):
    from maintenance import report_jobs
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = report_jobs.get_job_status(job_id)
        if status is not None and status["status"] in ("ready", "failed"):
            return status
        time.sleep(0.1)
    raise TimeoutError(f"جاب {job_id} در {timeout} ثانیه ready نشد")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="/tmp/demo-20k.db",
                    help="مسیر فایل دیتابیس (پیش‌فرض: /tmp/demo-20k.db)")
    args = ap.parse_args()
    db_path = Path(args.db)
    _ensure_db(db_path)

    from maintenance import (csv_report, excel_report, pdf_report,
                             report_builder, report_jobs, store)

    store.set_db_path(str(db_path))
    spec = {"entity": "equipment"}
    print(f"spec: نمای تجهیزات، بدون فیلتر")
    print(f"هدف: هر فرمت زیر {TOTAL_TARGET_S:.0f} ثانیه؛ رندر PDF زیر "
          f"{PDF_RENDER_TARGET_S:.0f} ثانیه")
    print()

    # --- COUNT ---
    t0 = time.monotonic()
    total = report_builder.count_report_rows(spec)
    count_s = time.monotonic() - t0
    print(f"COUNT: {total} ردیف در {count_s:.2f} ثانیه")
    assert total == 20000, f"انتظار ۲۰۰۰۰ ردیف بود، {total} آمد"

    # --- خواندن ردیف‌ها (fetchall، مثل مسیر PDF/Excel فوری) ---
    t0 = time.monotonic()
    rows = [r for chunk in report_builder.iter_report_rows(spec)
            for r in chunk]
    fetch_s = time.monotonic() - t0
    print(f"خواندن ردیف‌ها: {len(rows)} ردیف در {fetch_s:.2f} ثانیه")

    # --- رندر مستقیم هر فرمت (شامل خواندن ردیف‌ها) ---
    t0 = time.monotonic()
    pdf_bytes = pdf_report.make_pdf_streaming(spec, total=total)
    pdf_render_s = time.monotonic() - t0
    print(f"رندر PDF مستقیم: {len(pdf_bytes)} بایت در "
          f"{pdf_render_s:.2f} ثانیه")

    t0 = time.monotonic()
    buf = io.BytesIO()
    written = excel_report.write_xlsx(spec, total, buf, use_streaming=False)
    xlsx_render_s = time.monotonic() - t0
    print(f"رندر Excel مستقیم: {written} ردیف، {len(buf.getvalue())} بایت"
          f" در {xlsx_render_s:.2f} ثانیه")

    t0 = time.monotonic()
    buf = io.BytesIO()
    written = csv_report.write_csv(spec, total, buf, use_streaming=False)
    csv_render_s = time.monotonic() - t0
    print(f"رندر CSV مستقیم: {written} ردیف، {len(buf.getvalue())} بایت"
          f" در {csv_render_s:.2f} ثانیه")
    print()

    # --- سرتاسری کلیک‌تا‌فایل: create_job + poll تا ready ---
    results = {}
    for fmt, render_s in (("pdf", pdf_render_s), ("xlsx", xlsx_render_s),
                          ("csv", csv_render_s)):
        t0 = time.monotonic()
        status = report_jobs.create_job(spec, total, fmt=fmt)
        final = _poll_ready(status["job_id"])
        total_s = time.monotonic() - t0
        path, _filename = report_jobs.job_file(status["job_id"])
        size = path.stat().st_size if path is not None else 0
        ok = final["status"] == "ready"
        results[fmt] = (total_s, ok, size)
        print(f"کلیک‌تا‌فایل {fmt.upper()}: {total_s:.2f} ثانیه "
              f"({'ready' if ok else 'FAILED: ' + str(final.get('error'))})"
              f" — فایل {size} بایت")

    print()
    print(f"{'فرمت':<6} {'COUNT':>7} {'خواندن':>7} {'رندر':>7} "
          f"{'کلیک‌تا‌فایل':>11}  {'وضعیت'}")
    for fmt, render_s in (("pdf", pdf_render_s), ("xlsx", xlsx_render_s),
                          ("csv", csv_render_s)):
        total_s, ok, _size = results[fmt]
        verdict = "OK" if ok and total_s < TOTAL_TARGET_S else "MISS"
        if fmt == "pdf" and render_s >= PDF_RENDER_TARGET_S:
            verdict = "MISS (رندر PDF)"
        print(f"{fmt.upper():<6} {count_s:>7.2f} {fetch_s:>7.2f} "
              f"{render_s:>7.2f} {total_s:>11.2f}  {verdict}")
    print()
    all_ok = all(ok and s < TOTAL_TARGET_S
                 for (s, ok, _z) in results.values())
    all_ok = all_ok and pdf_render_s < PDF_RENDER_TARGET_S
    if all_ok:
        print(f"همه فرمت‌ها زیر {TOTAL_TARGET_S:.0f} ثانیه‌اند؛ "
              f"رندر PDF زیر {PDF_RENDER_TARGET_S:.0f} ثانیه است. ✓")
        return 0
    print("هدف محقق نشد — عددهای بالا را ببین.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
