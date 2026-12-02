"""جاب‌های پس‌زمینه ساخت گزارش (راوند ۳۶: PDF؛ راوند ۳۷: CSV).

چرا این فایل هست: رندر PDF بزرگ (۶۳ هزار ردیف) در پروسه بک‌اند،
همان پروسه را کشت («سیستم کرش کرده بود») و دانلود با خطای وضعیت ۰
(«سرور در دسترس نیست») مرد. اینجا ساخت گزارش در یک پروسه جدا (ورکر
multiprocessing با start method برابر spawn) انجام می‌شود؛ اگر ورکر
بمیرد (OOM، اکسپشن، kill)، بک‌اند زنده می‌ماند، چت جواب می‌دهد و جاب
«ناموفق» می‌شود با دلیل — نه اینکه کل سیستم بیفتد. CSV هم همین جاب
را دارد (راوند ۳۷) چون CSV بزرگ هم نباید چت را قفل کند.

طرح:
- هر جاب یک sidecar فایل JSON دارد (`data/report-jobs/<uuid>.json`) و
  خروجی‌اش `data/report-jobs/<uuid>.pdf` یا `<uuid>.csv` است. sidecar
  تنها منبع حقیقت است (نه dict در حافظه): وضعیت، پیشرفت (ردیف‌های
  ساخته‌شده)، PID ورکر، خطا، فرمت (pdf/csv). فایل با لینک مستقیم
  سرور داده می‌شود (`GET /api/reports/jobs/<id>/file`) — نه blob؛
  IDM نمی‌تواند blob بگیرد («connecting to server» برای همیشه) ولی
  URL واقعی را می‌گیرد و resume هم دارد.
- وضعیت‌ها: preparing (جاب ساخته شده، ورکر هنوز استارت نخورده یا
  دارد ایمپورت می‌کند — راوند ۳۷: به‌جای queued قدیمی، تا هیچ‌وقت
  پنجره سکوت نباشد؛ کاربر از ثانیه صفر «در حال آماده‌سازی…» را
  می‌بیند) → rendering (ورکر شروع کرده؛ اولین کارش همین به‌روزرسانی
  sidecar است، پیش از ایمپورت سنگین pdf_report) → ready | failed.
- راوند ۳۸ — بهینه‌سازی کوئری در پروسه API انجام می‌شود، نه در
  ورکر: create_job موقع ساخت جاب، prepare_report_query را صدا می‌زند
  و SQL آماده را هم در sidecar می‌گذارد و هم به ورکر می‌دهد؛ ورکر
  هیچ‌وقت query_optimizer/llm/openai را نمی‌بیند (ایمپورت تنبل
  راوند ۳۷ فقط ایمپورت را از spawn به اولین کوئری عقب انداخته بود و
  همان سکوت + Ctrl+C تکرار شد). ورکر موقع تمام‌شدن، «openai_loaded»
  را در sidecar ثبت می‌کند تا تست ثابت کند.
- ورکر daemon است: با خاموش/ری‌استارت بک‌اند می‌میرد؛ جابِ در حال اجرا
  در poll بعدی «ناموفق» می‌شود با دلیل روشن («دوباره دانلود را بزن»).
  جابِ تمام‌شده (ready) فایلش روی دیسک است و بعد از ری‌استارت هم
  قابل دانلود است. جایگزینِ daemon=False (ورکر زنده می‌ماند و بک‌اند
  جدید دوباره به آن وصل می‌شود) رد شد: خاموش‌کردن بک‌اند با CTRL+C
  تا پایان رندر گیر می‌کرد و re-attach پیچیدگی PID و zombie داشت؛
  دانلود دوباره یک کلیک است و ارزش آن پیچیدگی را ندارد.
- فایل‌های جاب بعد از ۱ ساعت پاک می‌شوند (cleanup موقع ساخت جاب،
  موقع poll و موقع استارت بک‌اند). شناسه جاب uuid4 است — برای استفاده
  محلی به‌اندازه کافی حدس‌ناپذیر است.
- آستانه مسیر فوری: INSTANT_MAX_ROWS = 2000 — گزارش‌های کوچک‌تر
  همان‌جا در همان درخواست ساخته می‌شوند (PDF مثل قبل با blob؛ CSV
  کوچک به‌صورت فایل ready در همان درخواست نوشته می‌شود تا لینک
  مستقیم داشته باشد — راوند ۳۷)؛ بزرگ‌ترها جاب می‌شوند. توجیه عدد
  در LEARN_FA §45 (برای PDF) و §46 (برای CSV) است.
"""

import json
import multiprocessing
import os
import re
import sys
import time
import uuid
from pathlib import Path

from . import report_builder, store
from .dates import today_shamsi
from .pdf_report import _FONTS_DIR

PROJECT_ROOT = Path(__file__).resolve().parent.parent
JOBS_DIR = PROJECT_ROOT / "data" / "report-jobs"

# گزارش‌های تا این تعداد ردیف در همان درخواست ساخته می‌شوند؛ بیشتر
# از آن جاب پس‌زمینه می‌شود. (توجیه اندازه‌گیری‌شده: LEARN_FA §45)
INSTANT_MAX_ROWS = 2000
# فایل جاب (sidecar و PDF) بعد از این مدت پاک می‌شود.
JOB_TTL_SECONDS = 3600
# ورکر رندر هر دسته ۵۰۰ ردیف را گزارش می‌کند (کمتر از یک ثانیه)؛
# اگر این مدت هیچ پیشرفتی ننویسد، گیر کرده فرض می‌شود.
STALL_SECONDS = 600

_JOB_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


def _valid_job_id(job_id: str | None) -> bool:
    """فقط uuid4 قبول است — جلوی path traversal در اسم فایل را می‌گیرد."""
    return isinstance(job_id, str) and bool(_JOB_ID_RE.match(job_id))


def _sidecar_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.json"


def _pdf_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.pdf"


def _csv_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.csv"


def _job_file_path(job_id: str, fmt: str) -> Path:
    """مسیر فایل خروجی جاب بر اساس فرمتش (pdf/csv)."""
    return _csv_path(job_id) if fmt == "csv" else _pdf_path(job_id)


def _read_sidecar(job_id: str) -> dict | None:
    try:
        return json.loads(_sidecar_path(job_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_sidecar(job_id: str, data: dict) -> None:
    """sidecar را اتمی بنویس (فایل موقت + جایگزینی) تا poll نیمه‌کاره نخواند."""
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    data = dict(data)
    data["updated_at"] = time.time()
    tmp = JOBS_DIR / f"{job_id}.json.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, _sidecar_path(job_id))


def _update_sidecar(job_id: str, **fields) -> dict | None:
    data = _read_sidecar(job_id)
    if data is None:
        return None
    data.update(fields)
    _write_sidecar(job_id, data)
    return data


def _public_status(data: dict) -> dict:
    """شکلی که API برمی‌گرداند — elapsed همان لحظه حساب می‌شود."""
    job_id = data["job_id"]
    return {
        "job_id": job_id,
        "status": data["status"],
        "format": data.get("format", "pdf"),
        "entity": data.get("entity"),
        "title": data.get("title"),
        "total": data.get("total"),
        "rows_rendered": data.get("rows_rendered", 0),
        "elapsed_seconds": round(time.time() - data["started_at"], 1),
        "error": data.get("error"),
        "file_url": (f"/api/reports/jobs/{job_id}/file"
                     if data["status"] == "ready" else None),
    }


def _reap_finished_workers() -> None:
    """ورکرهای تمام‌شده را reap کن تا zombie نمانند (غیرمسدودکننده)."""
    try:
        multiprocessing.active_children()
    except Exception:
        pass


def _pid_alive(pid) -> bool:
    """آیا ورکر با این PID هنوز زنده است؟

    روی POSIX اول waitpid غیرمسدودکننده می‌زنیم: اگر بچه خودمان مرده
    باشد، همین‌جا reap می‌شود و False برمی‌گردد (zombie هم «زنده»
    به‌نظر می‌رسد، پس فقط os.kill کافی نیست). اگر بچه ما نیست
    (مثلا بعد از ری‌استارت بک‌اند)، ChildProcessError می‌گیریم و سراغ
    os.kill می‌رویم؛ PID استفاده‌شده دوباره ممکن است زنده دیده شود،
    برای همین check گیرکردن (STALL_SECONDS) هم هست.
    """
    if not pid:
        return False
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if os.name == "posix":
        try:
            done_pid, _status = os.waitpid(pid, os.WNOHANG)
            if done_pid == pid:
                return False
        except ChildProcessError:
            pass
        except OSError:
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _render_job_worker(job_id: str, spec: dict, total: int,
                       db_path: str, fonts_dir: str | None,
                       jobs_dir: str, prepared: dict | None = None) -> None:
    """ورکر جدا: PDF را بساز و sidecar را به‌روز کن.

    در پروسه spawn اجرا می‌شود (تازه ایمپورت می‌شود، هیچ قفل یا اتصال
    پروسه پدر را به ارث نمی‌برد). هر اکسپشنی اینجا بگیرد، فقط همین
    جاب «ناموفق» می‌شود؛ بک‌اند اصلا خبر نمی‌شود جز از روی sidecar.

    ترتیب عمدی است (راوند ۳۷ — باگ سکوت ویندوز): اولین کار، بردن
    sidecar به «rendering» است — پیش از ایمپورت سنگین pdf_report و
    پیش از اینکه _optimized_core بهینه‌ساز (و زنجیره openai) را لود
    کند؛ پس کاربر از ثانیه صفر پیشرفت می‌بیند و دیگر دلیلی ندارد
    وسط ایمپورت Ctrl+C بزند.

    راوند ۳۸ — prepared: کوئری هسته آماده از پروسه API می‌آید؛ ورکر
    هیچ‌وقت بهینه‌ساز را صدا نمی‌زند (نه موقع spawn، نه موقع اولین
    ردیف). ایمپورت تنبل راوند ۳۷ فقط ایمپورت را عقب انداخته بود و
    همان چند ثانیه سکوت + Ctrl+C + مرگ بک‌اند در اولین کوئری ورکر
    تکرار شد. با prepared، ورکر openai را اصلا نمی‌بیند — و موقع
    تمام‌شدن، همین را با «openai_loaded» در sidecar ثبت می‌کند تا
    تست ثابت کند.
    """
    # ورکر در پروسه تازه ایمپورت شده؛ JOBS_DIR سراسری را روی همان
    # پوشه‌ای بگذار که پدر داده (در تست‌ها پوشه موقت است، وگرنه
    # sidecar را در جای پیش‌فرض می‌نوشت و پدر هیچ‌وقت آماده‌شدن را
    # نمی‌دید).
    global JOBS_DIR
    JOBS_DIR = Path(jobs_dir)
    jobs_dir_path = Path(jobs_dir)
    store.set_db_path(db_path)

    def progress(rows_rendered: int, total_rows: int) -> None:
        _update_sidecar(job_id, status="rendering",
                        rows_rendered=rows_rendered)

    try:
        _update_sidecar(job_id, status="rendering", pid=os.getpid())
        from . import pdf_report

        data = pdf_report.make_pdf_streaming(
            spec, total=total, fonts_dir=fonts_dir, progress_cb=progress,
            prepared=prepared)
        tmp_pdf = jobs_dir_path / f"{job_id}.pdf.tmp"
        tmp_pdf.write_bytes(data)
        os.replace(tmp_pdf, jobs_dir_path / f"{job_id}.pdf")
        _update_sidecar(job_id, status="ready", rows_rendered=total,
                        openai_loaded=("openai" in sys.modules))
    except Exception as exc:  # noqa: BLE001 — دلیلش در sidecar می‌رود
        _update_sidecar(job_id, status="failed",
                        error=f"ساخت PDF ناموفق بود: {exc}",
                        openai_loaded=("openai" in sys.modules))


def _csv_job_worker(job_id: str, spec: dict, total: int,
                    db_path: str, jobs_dir: str,
                    prepared: dict | None = None) -> None:
    """ورکر جدا: CSV را بساز و sidecar را به‌روز کن (راوند ۳۷).

    مثل ورکر PDF ولی استریم واقعی: ردیف‌ها دسته‌دسته از کرسر باز
    می‌آیند (iter_report_rows_streaming) و همان‌جا در فایل نوشته
    می‌شوند — حافظه ورکر با تعداد ردیف رشد نمی‌کند (۵۰ هزار ردیف:
    پیک ~۵۳MB؛ با fetchall ‏~۹۲MB؛ ۵۰۰ هزار ردیف با fetchall
    ~۵۰۰MB+ می‌شد). ترتیب مثل ورکر PDF است: اول sidecar به
    «rendering»، بعد نوشتن — تا پنجره سکوت نباشد.

    راوند ۳۸ — prepared: مثل ورکر PDF، کوئری هسته آماده از پروسه
    API می‌آید و ورکر هیچ‌وقت بهینه‌ساز را صدا نمی‌زند؛ موقع
    تمام‌شدن، «openai_loaded» در sidecar ثبت می‌شود.
    """
    from . import csv_report

    global JOBS_DIR
    JOBS_DIR = Path(jobs_dir)
    jobs_dir_path = Path(jobs_dir)
    store.set_db_path(db_path)

    def progress(rows_written: int, total_rows: int) -> None:
        _update_sidecar(job_id, status="rendering",
                        rows_rendered=rows_written)

    try:
        _update_sidecar(job_id, status="rendering", pid=os.getpid())
        tmp_csv = jobs_dir_path / f"{job_id}.csv.tmp"
        with open(tmp_csv, "wb") as f:
            written = csv_report.write_csv(
                spec, total, f, progress_cb=progress, prepared=prepared)
        os.replace(tmp_csv, jobs_dir_path / f"{job_id}.csv")
        _update_sidecar(job_id, status="ready", rows_rendered=written,
                        openai_loaded=("openai" in sys.modules))
    except Exception as exc:  # noqa: BLE001 — دلیلش در sidecar می‌رود
        _update_sidecar(job_id, status="failed",
                        error=f"ساخت CSV ناموفق بود: {exc}",
                        openai_loaded=("openai" in sys.modules))


def _job_filename(fmt: str, spec: dict) -> str:
    """اسم فایل خروجی جاب بر اساس فرمتش."""
    if fmt == "csv":
        from . import csv_report
        return csv_report.csv_filename(spec)
    title = report_builder.view_info(spec["entity"])["title"]
    return f"گزارش-{title}-{today_shamsi()}.pdf"


def create_job(spec: dict, total: int, fmt: str = "pdf",
               fonts_dir: str | None = None) -> dict:
    """یک جاب بساز و ورکرش را استارت کن؛ فورا وضعیت را برگردان.

    وضعیت اول «preparing» است (راوند ۳۷ — به‌جای «queued» قدیمی):
    ورکر هنوز استارت نخورده یا دارد ایمپورت می‌کند، ولی کاربر از
    همان ثانیه صفر «در حال آماده‌سازی…» را می‌بیند و هیچ پنجره
    سکوتی نیست که فکر کند هنگ کرده است. ورکر با اولین کارش sidecar
    را به «rendering» می‌برد.
    fmt برابر «pdf» یا «csv» است (پیش‌فرض pdf — رفتار راند ۳۶ عینا).
    fonts_dir فقط برای تست است (فونت خراب → ورکر ناموفق می‌شود)؛
    در کار عادی همیشه فونت‌های data/fonts استفاده می‌شوند.
    """
    if fmt not in ("pdf", "csv"):
        raise ValueError(f"فرمت جاب باید pdf یا csv باشد، نه «{fmt}».")
    _reap_finished_workers()
    cleanup_report_jobs()
    job_id = str(uuid.uuid4())
    title = report_builder.view_info(spec["entity"])["title"]
    now = time.time()
    _write_sidecar(job_id, {
        "job_id": job_id,
        "status": "preparing",
        "format": fmt,
        "entity": spec["entity"],
        "title": title,
        "filename": _job_filename(fmt, spec),
        "total": total,
        "rows_rendered": 0,
        "started_at": now,
        "updated_at": now,
        "pid": None,
        "error": None,
    })
    # راوند ۳۸ — بهینه‌سازی کوئری همین‌جا، در پروسه API، انجام
    # می‌شود: openai از اول در این پروسه لود شده و کشِ هر پروسه یعنی
    # همان SQL تکراری (COUNT چت همان را گرم کرده) فقط یک بازبینی
    # می‌خواهد. ورکر فقط SQL آماده را می‌گیرد و هیچ‌وقت بهینه‌ساز را
    # نمی‌بیند — نه موقع spawn، نه موقع اولین ردیف (ایمپورت تنبل
    # راوند ۳۷ فقط دومی را عقب انداخته بود و همان سکوت + Ctrl+C
    # تکرار شد). اگر spec نامعتبر باشد، جاب «ناموفق» می‌شود و خطا
    # به صدا زننده برمی‌گردد.
    try:
        prepared = report_builder.prepare_report_query(spec)
    except report_builder.ReportError as exc:
        _update_sidecar(job_id, status="failed",
                        error=f"گزارش ساخته نشد: {exc}")
        raise
    _update_sidecar(job_id, prepared=prepared)
    ctx = multiprocessing.get_context("spawn")
    if fmt == "csv":
        target, args = _csv_job_worker, (
            job_id, spec, total, str(store.get_db_path()), str(JOBS_DIR),
            prepared)
    else:
        target, args = _render_job_worker, (
            job_id, spec, total, str(store.get_db_path()),
            fonts_dir if fonts_dir is not None else str(_FONTS_DIR),
            str(JOBS_DIR), prepared)
    proc = ctx.Process(target=target, args=args, daemon=True)
    proc.start()
    _update_sidecar(job_id, pid=proc.pid)
    return _public_status(_read_sidecar(job_id))


def create_ready_csv_job(spec: dict, total: int) -> dict:
    """یک جاب CSV آماده بساز — مسیر فوری گزارش کوچک (راوند ۳۷).

    CSV کوچک (≤ INSTANT_MAX_ROWS) در همان درخواست، در همین پروسه،
    نوشته می‌شود — fetchall با سقف ۲۰۰۰ ردیف (~۳MB) و RLock فقط
    همان مدت کوتاهِ خواندن نگه داشته می‌شود (مثل PDF فوری راند ۳۶).
    فایل فورا روی دیسک است و sidecar از اول «ready» است، پس جواب
    API یک لینک مستقیم سرور است (نه blob — فرانت‌اند همان لینک را
    باز می‌کند). اگر نوشتن خطا داد، sidecar اصلا ساخته نمی‌شود و
    خطا به صدا زننده برمی‌گردد.
    """
    from . import csv_report

    _reap_finished_workers()
    cleanup_report_jobs()
    job_id = str(uuid.uuid4())
    title = report_builder.view_info(spec["entity"])["title"]
    now = time.time()
    tmp_csv = JOBS_DIR / f"{job_id}.csv.tmp"
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with open(tmp_csv, "wb") as f:
            written = csv_report.write_csv(spec, total, f,
                                           use_streaming=False)
    except Exception:
        try:
            tmp_csv.unlink()
        except OSError:
            pass
        raise
    os.replace(tmp_csv, JOBS_DIR / f"{job_id}.csv")
    _write_sidecar(job_id, {
        "job_id": job_id,
        "status": "ready",
        "format": "csv",
        "entity": spec["entity"],
        "title": title,
        "filename": csv_report.csv_filename(spec),
        "total": total,
        "rows_rendered": written,
        "started_at": now,
        "updated_at": now,
        "pid": None,
        "error": None,
    })
    return _public_status(_read_sidecar(job_id))


def get_job_status(job_id: str) -> dict | None:
    """وضعیت یک جاب؛ اگر ورکر مرده باشد، همین‌جا «ناموفق» می‌شود.

    جاب ناشناخته → None (یعنی 404). شناسه نامعتبر هم None است.
    """
    if not _valid_job_id(job_id):
        return None
    _reap_finished_workers()
    data = _read_sidecar(job_id)
    if data is None:
        return None
    status = data["status"]
    if status in ("preparing", "rendering"):
        if not _pid_alive(data.get("pid")):
            data = _update_sidecar(
                job_id, status="failed",
                error="ساخت گزارش نیمه‌کاره متوقف شد — پروسه ساخت از بین "
                      "رفت (ری‌استارت بک‌اند یا کمبود حافظه). دوباره "
                      "دانلود را بزن.")
        elif time.time() - data.get("updated_at", 0) > STALL_SECONDS:
            data = _update_sidecar(
                job_id, status="failed",
                error="ساخت گزارش متوقف شد — ورکر ۱۰ دقیقه پیشرفتی "
                      "نداشت. دوباره دانلود را بزن.")
    elif status == "ready" and not _job_file_path(
            job_id, data.get("format", "pdf")).is_file():
        data = _update_sidecar(
            job_id, status="failed",
            error="فایل گزارش پیدا نشد (شاید پاک شده باشد). "
                  "دوباره دانلود را بزن.")
    if data is None:
        return None
    return _public_status(data)


def job_file(job_id: str) -> tuple[Path | None, str | None]:
    """(مسیر فایل، اسم فایل برای دانلود) — فقط وقتی جاب ready است.

    فرمت از sidecar می‌آید (pdf → ‎.pdf، csv → ‎.csv).
    """
    if not _valid_job_id(job_id):
        return None, None
    data = _read_sidecar(job_id)
    if data is None or data.get("status") != "ready":
        return None, None
    path = _job_file_path(job_id, data.get("format", "pdf"))
    if not path.is_file():
        return None, None
    ext = "csv" if data.get("format") == "csv" else "pdf"
    return path, data.get("filename") or f"report-{job_id[:8]}.{ext}"


def cleanup_report_jobs(max_age_seconds: int = JOB_TTL_SECONDS) -> int:
    """جاب‌های قدیمی را پاک کن؛ جابِ در حال اجرای زنده را نه.

    موقع استارت بک‌اند و موقع ساخت/پرس‌وجوی جاب صدا زده می‌شود.
    تعداد فایل‌های پاک‌شده را برمی‌گرداند.
    """
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    now = time.time()
    deleted = 0
    for sidecar in JOBS_DIR.glob("*.json"):
        job_id = sidecar.name[:-len(".json")]
        data = _read_sidecar(job_id)
        if data is None:
            age = now - sidecar.stat().st_mtime
        else:
            age = now - data.get("updated_at", data.get("started_at", now))
        if age <= max_age_seconds:
            continue
        if (data is not None and data.get("status") in ("preparing", "rendering")
                and _pid_alive(data.get("pid"))):
            continue
        for path in (sidecar, _pdf_path(job_id), _csv_path(job_id),
                     JOBS_DIR / f"{job_id}.pdf.tmp",
                     JOBS_DIR / f"{job_id}.csv.tmp",
                     JOBS_DIR / f"{job_id}.json.tmp"):
            try:
                if path.is_file():
                    path.unlink()
                    deleted += 1
            except OSError:
                pass
    # فایل‌های یتیم (خروجی بدون sidecar) که قدیمی‌اند.
    for out in (list(JOBS_DIR.glob("*.pdf")) + list(JOBS_DIR.glob("*.pdf.tmp"))
                + list(JOBS_DIR.glob("*.csv")) + list(JOBS_DIR.glob("*.csv.tmp"))):
        if not _sidecar_path(out.name.split(".")[0]).is_file():
            try:
                if now - out.stat().st_mtime > max_age_seconds:
                    out.unlink()
                    deleted += 1
            except OSError:
                pass
    return deleted
