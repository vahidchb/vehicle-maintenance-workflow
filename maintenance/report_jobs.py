"""جاب‌های پس‌زمینه ساخت PDF گزارش (راوند ۳۶).

چرا این فایل هست: رندر PDF بزرگ (۶۳ هزار ردیف) در پروسه بک‌اند،
همان پروسه را کشت («سیستم کرش کرده بود») و دانلود با خطای وضعیت ۰
(«سرور در دسترس نیست») مرد. اینجا رندر در یک پروسه جدا (ورکر
multiprocessing با start method برابر spawn) انجام می‌شود؛ اگر ورکر
بمیرد (OOM، اکسپشن، kill)، بک‌اند زنده می‌ماند، چت جواب می‌دهد و جاب
«ناموفق» می‌شود با دلیل — نه اینکه کل سیستم بیفتد.

طرح:
- هر جاب یک sidecar فایل JSON دارد (`data/report-jobs/<uuid>.json`) و
  خروجی‌اش `data/report-jobs/<uuid>.pdf` است. sidecar تنها منبع حقیقت
  است (نه dict در حافظه): وضعیت، پیشرفت (ردیف‌های ساخته‌شده)، PID
  ورکر، خطا. فایل PDF با لینک مستقیم سرور داده می‌شود
  (`GET /api/reports/jobs/<id>/file`) — نه blob؛ IDM نمی‌تواند blob
  بگیرد («connecting to server» برای همیشه) ولی URL واقعی را می‌گیرد
  و resume هم دارد.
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
  همان‌جا در همان درخواست ساخته می‌شوند (مثل قبل)؛ بزرگ‌ترها جاب
  می‌شوند. توجیه عدد در LEARN_FA §45 است.
"""

import json
import multiprocessing
import os
import re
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
                       jobs_dir: str) -> None:
    """ورکر جدا: PDF را بساز و sidecar را به‌روز کن.

    در پروسه spawn اجرا می‌شود (تازه ایمپورت می‌شود، هیچ قفل یا اتصال
    پروسه پدر را به ارث نمی‌برد). هر اکسپشنی اینجا بگیرد، فقط همین
    جاب «ناموفق» می‌شود؛ بک‌اند اصلا خبر نمی‌شود جز از روی sidecar.
    """
    from . import pdf_report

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
        data = pdf_report.make_pdf_streaming(
            spec, total=total, fonts_dir=fonts_dir, progress_cb=progress)
        tmp_pdf = jobs_dir_path / f"{job_id}.pdf.tmp"
        tmp_pdf.write_bytes(data)
        os.replace(tmp_pdf, jobs_dir_path / f"{job_id}.pdf")
        _update_sidecar(job_id, status="ready", rows_rendered=total)
    except Exception as exc:  # noqa: BLE001 — دلیلش در sidecar می‌رود
        _update_sidecar(job_id, status="failed",
                        error=f"ساخت PDF ناموفق بود: {exc}")


def create_job(spec: dict, total: int, fonts_dir: str | None = None) -> dict:
    """یک جاب بساز و ورکرش را استارت کن؛ فورا وضعیت را برگردان.

    fonts_dir فقط برای تست است (فونت خراب → ورکر ناموفق می‌شود)؛
    در کار عادی همیشه فونت‌های data/fonts استفاده می‌شوند.
    """
    _reap_finished_workers()
    cleanup_report_jobs()
    job_id = str(uuid.uuid4())
    title = report_builder.view_info(spec["entity"])["title"]
    now = time.time()
    _write_sidecar(job_id, {
        "job_id": job_id,
        "status": "queued",
        "entity": spec["entity"],
        "title": title,
        "filename": f"گزارش-{title}-{today_shamsi()}.pdf",
        "total": total,
        "rows_rendered": 0,
        "started_at": now,
        "updated_at": now,
        "pid": None,
        "error": None,
    })
    ctx = multiprocessing.get_context("spawn")
    proc = ctx.Process(
        target=_render_job_worker,
        args=(job_id, spec, total, str(store.get_db_path()),
              fonts_dir if fonts_dir is not None else str(_FONTS_DIR),
              str(JOBS_DIR)),
        daemon=True)
    proc.start()
    _update_sidecar(job_id, pid=proc.pid)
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
    if status in ("queued", "rendering"):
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
    elif status == "ready" and not _pdf_path(job_id).is_file():
        data = _update_sidecar(
            job_id, status="failed",
            error="فایل PDF گزارش پیدا نشد (شاید پاک شده باشد). "
                  "دوباره دانلود را بزن.")
    if data is None:
        return None
    return _public_status(data)


def job_file(job_id: str) -> tuple[Path | None, str | None]:
    """(مسیر PDF، اسم فایل برای دانلود) — فقط وقتی جاب ready است."""
    if not _valid_job_id(job_id):
        return None, None
    data = _read_sidecar(job_id)
    if data is None or data.get("status") != "ready":
        return None, None
    path = _pdf_path(job_id)
    if not path.is_file():
        return None, None
    return path, data.get("filename") or f"report-{job_id[:8]}.pdf"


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
        if (data is not None and data.get("status") in ("queued", "rendering")
                and _pid_alive(data.get("pid"))):
            continue
        for path in (sidecar, _pdf_path(job_id),
                     JOBS_DIR / f"{job_id}.pdf.tmp",
                     JOBS_DIR / f"{job_id}.json.tmp"):
            try:
                if path.is_file():
                    path.unlink()
                    deleted += 1
            except OSError:
                pass
    # فایل‌های یتیم (PDF بدون sidecar) که قدیمی‌اند.
    for pdf in list(JOBS_DIR.glob("*.pdf")) + list(JOBS_DIR.glob("*.pdf.tmp")):
        if not _sidecar_path(pdf.name.split(".")[0]).is_file():
            try:
                if now - pdf.stat().st_mtime > max_age_seconds:
                    pdf.unlink()
                    deleted += 1
            except OSError:
                pass
    return deleted
