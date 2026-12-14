"""جاب‌های پس‌زمینه ساخت گزارش (راوند ۳۶: PDF؛ راوند ۳۷: CSV؛
راوند ۴۰: ورکر دائمی؛ راوند ۴۲: Excel).

چرا این فایل هست: رندر PDF بزرگ (۶۳ هزار ردیف) در پروسه بک‌اند،
همان پروسه را کشت («سیستم کرش کرده بود») و دانلود با خطای وضعیت ۰
(«سرور در دسترس نیست») مرد. پس ساخت گزارش در یک پروسه جدا (ورکر
multiprocessing با start method برابر spawn) انجام می‌شود؛ اگر ورکر
بمیرد (OOM، اکسپشن، kill)، بک‌اند زنده می‌ماند، چت جواب می‌دهد و جاب
«ناموفق» می‌شود با دلیل — نه اینکه کل سیستم بیفتد. CSV هم همین جاب
را دارد (راوند ۳۷) چون CSV بزرگ هم نباید چت را قفل کند.

چرا ورکر دائمی (راوند ۴۰): راند ۳۶ تا ۳۸ برای هر جاب یک ورکر تازه
spawn می‌کردند؛ روی ویندوز spawn فرزند را وادار می‌کند کل زنجیره
ایمپورت را از نو از دیسک بخواند — چند ثانیه سکوت در ترمینال — و
وحید چهار بار پشت سر هم Ctrl+C زد چون فکر کرد هنگ کرده و هر بار کل
بک‌اند مرد (آخرین‌بار، لاگ ~۱۶:۳۵: ورکر موقع ایمپورت reportlab مرد؛
قبل‌ترش openai — عقب‌انداختن ایمپورت سنگین فقط سکوت را جابه‌جا
می‌کرد، نه حذف). پس حالا یک ورکر دائمی هست: یک بار موقع استارت
بک‌اند بالا می‌آید، ایمپورت‌های سنگین را یک بار می‌کند و برای همه
جاب‌ها زنده می‌ماند؛ هر جاب فقط یک دیکشنری کوچک در صف می‌گذارد و در
کمتر از یک ثانیه «rendering» می‌شود. سکوتِ spawn برای هر جاب حذف
شده؛ و اگر ورکر بمیرد، بک‌اند همان لحظه جابِ در حال ساخت را «ناموفق»
می‌کند و برای جاب بعدی یک ورکر تازه می‌سازد — دیگر هیچ مرگی نیاز به
ری‌استارت بک‌اند ندارد.

طرح:
- هر جاب یک sidecar فایل JSON دارد (`data/report-jobs/<uuid>.json`) و
  خروجی‌اش `data/report-jobs/<uuid>.pdf` یا `<uuid>.csv` یا
  `<uuid>.xlsx` است. sidecar
  تنها منبع حقیقت است (نه dict در حافظه): وضعیت، پیشرفت (ردیف‌های
  ساخته‌شده)، PID ورکر، خطا، فرمت (pdf/csv/xlsx). فایل با لینک مستقیم
  سرور داده می‌شود (`GET /api/reports/jobs/<id>/file`) — نه blob؛
  IDM نمی‌تواند blob بگیرد («connecting to server» برای همیشه) ولی
  URL واقعی را می‌گیرد و resume هم دارد.
- وضعیت‌ها: preparing (جاب ساخته شده و در صف ورکر است — ورکر یا
  دارد گرم می‌شود (جاب اول بعد از استارت بک‌اند) یا مشغول جاب قبلی
  است؛ کاربر از ثانیه صفر «در حال آماده‌سازی…» را با ثانیه‌های گذشته
  می‌بیند) → rendering (ورکر جاب را برداشته؛ اولین کارش همین
  به‌روزرسانی sidecar است) → ready | failed.
- ورکر دائمی (`ensure_worker` + `_worker_main`): یک پروسه daemon که
  موقع استارت بک‌اند (lifespan، بدون اینکه استارت را معطل کند) و
  موقع اولین جاب بالا می‌آید. اول یک خط در ترمینال چاپ می‌کند
  («[report-worker] started») و سیگنال «started» را می‌فرستد — پیش
  از هر ایمپورت سنگین، تا ترمینال هیچ‌وقت ساکت نماند — بعد pdf_report
  و csv_report و excel_report را یک بار ایمپورت می‌کند (گرم‌شدن، ~۰٫۲ ثانیه) و
  سیگنال «ready» را می‌فرستد، بعد در حلقه از صف جاب می‌گیرد. ایمپورت
  سنگین در مسیر spawn ورکر نیست: `report_jobs` در سطح ماژول نه
  pdf_report (reportlab) می‌خواهد نه openai — پروب spawn این را پین
  می‌کند. ورکر SIGINT را نادیده می‌گیرد (Ctrl+C در ترمینال مال
  بک‌اند است، نه ورکر) و هر ۵ ثانیه چک می‌کند پدرش زنده است یا نه
  (POSIX: اگر پدر مرد و ورکر یتیم شد، خودش می‌میرد — برای وقتی که
  پدر با SIGKILL مرده و atexit فرصت نکرده ورکر daemon را بکشد).
- مرگ و تولد دوباره ورکر: بک‌اند مرگ ورکر را موقع ساخت جاب یا موقع
  poll می‌فهمد (PID در sidecar + `is_alive`). جابِ در حال ساخت
  «ناموفق» می‌شود با دلیل فارسی («دوباره دانلود را بزن») و همان لحظه
  یک ورکر تازه ساخته می‌شود (با صف تازه — صف ورکر مرده را نمی‌شود
  دوباره استفاده کرد: feeder-thread پدر با مرگ مصرف‌کننده می‌میرد و
  putهای بعدی بی‌صدا گم می‌شوند؛ جاب‌های مانده در صف ورکر مرده هم
  sidecar با PID مرده دارند و poll بعدی «ناموفق»شان می‌کند، پس هیچ
  جابی بی‌صدا گم نمی‌شود) تا جاب بعدی بدون ری‌استارت بک‌اند کار کند.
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
  دانلود دوباره یک کلیک است و ارزش آن پیچیدگی را ندارد. (shutdown
  صریح هم هست — `shutdown_worker` — ولی lifespan صدایش نمی‌زند:
  daemon موقع خروج پروسه بک‌اند خودش می‌میرد و صدا زدنش در lifespan
  فقط باعث می‌شد هر TestClient ورکر گرم را بکشد و جاب بعدی دوباره
  spawn سرد بخواهد.)
- فایل‌های جاب بعد از ۱ ساعت پاک می‌شوند (cleanup موقع ساخت جاب،
  موقع poll و موقع استارت بک‌اند). شناسه جاب uuid4 است — برای استفاده
  محلی به‌اندازه کافی حدس‌ناپذیر است.
- آستانه مسیر فوری: INSTANT_MAX_ROWS = 2000 — گزارش‌های کوچک‌تر
  همان‌جا در همان درخواست ساخته می‌شوند (PDF مثل قبل با blob؛ CSV
  و Excel کوچک به‌صورت فایل ready در همان درخواست نوشته می‌شوند تا
  لینک مستقیم داشته باشند — CSV راوند ۳۷، Excel راوند ۴۲)؛
  بزرگ‌ترها جاب می‌شوند. توجیه عدد
  در LEARN_FA §45 (برای PDF) و §46 (برای CSV) است.
"""

import json
import multiprocessing
import os
import queue as queue_module
import re
import signal
import sys
import threading
import time
import uuid
from pathlib import Path

from . import report_builder, store
from .dates import today_shamsi

# راوند ۴۰: این ماژول در سطح ماژول نه pdf_report (reportlab) می‌خواهد
# نه openai — ورکر دائمی با spawn بالا می‌آید و فرزند spawn این
# ماژول را از نو ایمپورت می‌کند؛ اگر pdf_report اینجا بود، هر spawn
# reportlab را می‌کشید (همان زنجیره کرش چهارم: report_jobs:59 ←
# pdf_report:34 ← reportlab.platypus ← KeyboardInterrupt). فونت‌ها
# فقط همان‌جا که لازم‌اند با ایمپورت تنبل خوانده می‌شوند
# (_default_fonts_dir، در پروسه API که pdf_report از اول لود شده).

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


def _default_fonts_dir() -> str:
    """پوشه فونت‌های PDF — ایمپورت تنبل pdf_report (راوند ۴۰).

    در پروسه API این ایمپورت مجانی است (api.py از اول pdf_report را
    لود کرده)؛ ولی اگر در سطح ماژول report_jobs بود، هر فرزند spawn
    reportlab را می‌کشید — همان زنجیره کرش چهارم.
    """
    from . import pdf_report
    return str(pdf_report._FONTS_DIR)


# --- ورکر دائمی (راوند ۴۰) -------------------------------------------
# یک پروسه برای همه جاب‌ها، نه یک پروسه برای هر جاب. صف‌ها برای هر
# ورکر تازه ساخته می‌شوند (به _spawn_worker_locked نگاه کن — صفِ
# ورکر مرده را نمی‌شود دوباره استفاده کرد: feeder-thread پدر با مرگ
# مصرف‌کننده می‌میرد و putهای بعدی بی‌صدا گم می‌شوند). قفل برای این
# است که دو درخواست هم‌زمان (دو thread در uvicorn) دو ورکر نسازند.
_WORKER_LOCK = threading.RLock()
_worker_process = None
_worker_job_queue = None
_worker_status_queue = None
_worker_pid = None
_worker_started_at = None  # monotonic: کی spawn شد
_worker_ready_at = None    # monotonic: کی «ready» فرستاد (گرم‌شدن تمام)
_worker_spawn_count = 0


def _valid_job_id(job_id: str | None) -> bool:
    """فقط uuid4 قبول است — جلوی path traversal در اسم فایل را می‌گیرد."""
    return isinstance(job_id, str) and bool(_JOB_ID_RE.match(job_id))


def _sidecar_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.json"


def _pdf_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.pdf"


def _csv_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.csv"


def _xlsx_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.xlsx"


def _job_file_path(job_id: str, fmt: str) -> Path:
    """مسیر فایل خروجی جاب بر اساس فرمتش (pdf/csv/xlsx)."""
    if fmt == "csv":
        return _csv_path(job_id)
    if fmt == "xlsx":
        return _xlsx_path(job_id)
    return _pdf_path(job_id)


def _read_sidecar(job_id: str) -> dict | None:
    try:
        return json.loads(_sidecar_path(job_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_sidecar(job_id: str, data: dict) -> None:
    """sidecar را اتمی بنویس (فایل موقت + جایگزینی) تا poll نیمه‌کاره نخواند.

    راوند ۴۱ — اسم فایل موقت برای هر بار نوشتن یکتاست (PID پروسه +
    تصادفی): دو نویسنده هم‌زمان برای یک جاب (مثلا create_job در
    پروسه API و ورکر موقع «rendering») دیگر روی یک tmp مشترک
    نمی‌نویسند. قبلا tmp ثابت `<id>.json.tmp` بود و جایگزینیِ دومی
    با WinError 2 («فایل پیدا نشد») می‌مرد، چون اولی همان tmp را
    برده بود (همان خطای CSV که وحید ۲۰۲۶-۱۲-۰۳ دید). os.replace
    هنوز اتمی است و poll هیچ‌وقت sidecar نیمه‌کاره نمی‌خواند.
    """
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    data = dict(data)
    data["updated_at"] = time.time()
    tmp = JOBS_DIR / (f"{job_id}.json.tmp.{os.getpid()}."
                      f"{uuid.uuid4().hex[:8]}")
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


class ReportCancelled(Exception):
    """کاربر ساخت گزارش را متوقف کرد (راوند ۶۷ — دکمه «توقف»).

    ورکر در هر دسته ردیف (progress_cb) sidecar را چک می‌کند؛ اگر
    لغو شده بود این اکسپشن بالا می‌آید، فایل نیمه‌کاره پاک می‌شود و
    وضعیت جاب «cancelled» می‌ماند — نه «failed».
    """


def _is_cancelled(job_id: str) -> bool:
    data = _read_sidecar(job_id)
    return bool(data and (data.get("status") == "cancelled"
                          or data.get("cancel_requested")))


def _check_cancelled(job_id: str) -> None:
    if _is_cancelled(job_id):
        raise ReportCancelled(job_id)


def _remove_job_files(job_id: str, jobs_dir: Path | None = None) -> None:
    """خروجی و tmp نیمه‌کاره جاب را پاک کن (بهترین تلاش).

    روی ویندوز فایل بازِ ورکر ممکن است پاک نشود؛ آن وقت خود ورکر
    بعد از دیدن لغو پاکش می‌کند و cleanup ساعتی هم هست.
    """
    base = jobs_dir if jobs_dir is not None else JOBS_DIR
    for name in (f"{job_id}.pdf", f"{job_id}.csv", f"{job_id}.xlsx",
                 f"{job_id}.pdf.tmp", f"{job_id}.csv.tmp",
                 f"{job_id}.xlsx.tmp"):
        try:
            (base / name).unlink()
        except OSError:
            pass


def _finish_cancelled(job_id: str, jobs_dir: Path | None = None) -> None:
    """جاب لغوشده را ببند: فایل نیمه‌کاره پاک، وضعیت cancelled."""
    _remove_job_files(job_id, jobs_dir)
    _update_sidecar(job_id, status="cancelled", cancel_requested=True,
                    error=None)


def cancel_job(job_id: str) -> dict | None:
    """ساخت یک جاب گزارش را متوقف کن (راوند ۶۷ — دکمه «توقف»).

    جاب ناشناخته → None (یعنی 404). جاب تمام‌شده (ready/failed) یا
    قبلاً لغوشده دست نمی‌خورد و وضعیت واقعی خودش برمی‌گردد. جاب در
    حال ساخت (preparing/rendering) همان لحظه «cancelled» می‌شود و
    فایل نیمه‌کاره‌اش پاک می‌شود؛ ورکر در دسته ردیف بعدی لغو را
    می‌بیند و کار را رها می‌کند (اگر جاب هنوز در صف باشد، ورکر
    موقع برداشتنش ردش می‌کند). ورکر دائمی نمی‌میرد و جاب بعدی
    عادی ساخته می‌شود.
    """
    if not _valid_job_id(job_id):
        return None
    data = _read_sidecar(job_id)
    if data is None:
        return None
    if data["status"] in ("preparing", "rendering"):
        data = _update_sidecar(job_id, status="cancelled",
                               cancel_requested=True, error=None)
        _remove_job_files(job_id)
    return _public_status(data)


def _reap_finished_workers() -> None:
    """ورکرهای تمام‌شده را reap کن تا zombie نمانند (غیرمسدودکننده)."""
    try:
        multiprocessing.active_children()
    except Exception:
        pass


# راوند ۴۱ — ثابت‌های Win32 برای چک زنده‌بودن PID بدون سیگنال
# (به _pid_alive_windows نگاه کن).
_WIN_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_WIN_STILL_ACTIVE = 259  # GetExitCodeProcess برای پروسه در حال اجرا
_WIN_ERROR_ACCESS_DENIED = 5


def _pid_alive_windows(pid: int) -> bool:
    """روی ویندوز زنده‌بودن PID را فقط با OpenProcess چک کن — هرگز os.kill.

    چرا os.kill ممنوع است: روی ویندوز `signal.CTRL_C_EVENT == 0` است،
    پس `os.kill(pid, 0)` در CPython شاخه بررسی وجود پروسه را ندارد —
    مستقیم `GenerateConsoleCtrlEvent(CTRL_C_EVENT, pid)` را صدا
    می‌زند، یعنی یک رویداد Ctrl+C می‌فرستد؛ و چون pid یک شناسه گروه
    پروسه نیست، ویندوز معمولا آن را مثل ۰ می‌فهمد (پخش به همه
    پروسه‌های همان کنسول). نتیجه در عمل: اولین poll یک جاب در حال
    رندر، سرور uvicorn را مرتب خاموش می‌کرد (لاگ ۲۰۲۶-۱۲-۰۳، دوبار:
    کرش پنجم با CSV و خاموشی تارا با PDF — هر دو «poll با ۲۰۰
    برگشت → بلافاصله خاموشی مرتب»)، در حالی که ورکر زنده می‌ماند
    (SIGINT را نادیده می‌گیرد). ctypes فقط همین‌جا و فقط روی ویندوز
    لمس می‌شود — `ctypes.windll` روی لینوکس اصلا وجود ندارد.

    OpenProcess با PROCESS_QUERY_LIMITED_INFORMATION هیچ سیگنالی
    نمی‌فرستد: هندل NULL یعنی پروسه نیست (به‌جز ERROR_ACCESS_DENIED
    که یعنی پروسه هست ولی اجازه باز کردنش نیست — مثل PermissionError
    در مسیر POSIX: زنده است)؛ وگرنه کد خروج STILL_ACTIVE یعنی در
    حال اجراست. هندل همیشه بسته می‌شود.
    """
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(
        _WIN_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        if kernel32.GetLastError() == _WIN_ERROR_ACCESS_DENIED:
            return True
        return False
    try:
        exit_code = ctypes.c_ulong(0)
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return True  # کد خروج خوانده نشد — زنده فرض کن، نه مرده
        return exit_code.value == _WIN_STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _pid_alive(pid) -> bool:
    """آیا ورکر با این PID هنوز زنده است؟

    روی POSIX اول waitpid غیرمسدودکننده می‌زنیم: اگر بچه خودمان مرده
    باشد، همین‌جا reap می‌شود و False برمی‌گردد (zombie هم «زنده»
    به‌نظر می‌رسد، پس فقط os.kill کافی نیست). اگر بچه ما نیست
    (مثلا بعد از ری‌استارت بک‌اند)، ChildProcessError می‌گیریم و سراغ
    os.kill می‌رویم؛ PID استفاده‌شده دوباره ممکن است زنده دیده شود،
    برای همین check گیرکردن (STALL_SECONDS) هم هست.

    روی ویندوز هرگز os.kill صدا زده نمی‌شود — `os.kill(pid, 0)`
    آنجا معادل فرستادن Ctrl+C به کل کنسول است (به
    `_pid_alive_windows` نگاه کن)؛ به‌جای آن OpenProcess چک می‌شود.
    """
    if not pid:
        return False
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if os.name == "nt":
        return _pid_alive_windows(pid)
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


def _drain_status_queue() -> None:
    """پیام‌های ورکر (started/ready/...) را بدون معطلی بخوان و وضعیت
    ماژول را به‌روز کن. هر بار که ensure_worker یا worker_status یا
    poll صدا زده می‌شود، این هم صدا زده می‌شود — پس صف وضعیت هیچ‌وقت
    پر نمی‌شود (ورکر فقط ۲ پیام کوچک می‌فرستد)."""
    global _worker_pid, _worker_ready_at
    q = _worker_status_queue
    if q is None:
        return
    try:
        # SimpleQueue متد get_nowait ندارد — با empty() چک کن بعد get
        # (پیام‌های کوچک در pipe اتمی‌اند؛ بین empty و get پیام گم
        # نمی‌شود — اگر هم ورکر همان لحظه پیام گذاشت، دفعه بعد خوانده
        # می‌شود).
        while not q.empty():
            msg = q.get()
            if not isinstance(msg, dict):
                continue
            if msg.get("type") == "started":
                _worker_pid = msg.get("pid")
            elif msg.get("type") == "ready":
                _worker_pid = msg.get("pid")
                _worker_ready_at = time.monotonic()
            elif msg.get("type") == "warmup_failed":
                _worker_pid = msg.get("pid")
    except queue_module.Empty:
        pass
    except (OSError, ValueError, EOFError):
        pass


def _spawn_worker_locked() -> bool:
    """یک ورکر تازه بساز (قفل _WORKER_LOCK باید گرفته شده باشد).

    صف‌ها فقط بار اول ساخته می‌شوند و بعد از مرگ ورکر دوباره استفاده
    می‌شوند — جاب‌های منتظر در صف از بین نمی‌روند. ورکر daemon است:
    با خروج پروسه بک‌اند می‌میرد (همان معنای راند ۳۶).
    """
    global _worker_process, _worker_job_queue, _worker_status_queue
    global _worker_pid, _worker_started_at, _worker_ready_at
    global _worker_spawn_count
    try:
        ctx = multiprocessing.get_context("spawn")
        # راوند ۴۰ — صف‌ها برای هر ورکر تازه ساخته می‌شوند، نه اینکه
        # از ورکر مرده به ارث برسند: وقتی مصرف‌کننده صف می‌میرد،
        # feeder-thread پروسه پدر هم با BrokenPipe می‌میرد و putهای
        # بعدی بی‌صدا به بافر می‌روند و هیچ‌وقت به ورکر تازه
        # نمی‌رسند (تاییدشده در تست: ورکر گرم و بیکار، جاب برای همیشه
        # «preparing» ماند و تست تا timeout نودثانیه‌ای poll کرد).
        # جاب‌های مانده در صف ورکر مرده از بین می‌روند — ولی sidecar
        # آن‌ها PID مرده را دارد و poll بعدی «ناموفق»شان می‌کند، پس
        # هیچ جابی بی‌صدا گم نمی‌شود؛ جاب‌های تازه به صف ورکر تازه
        # می‌روند.
        _worker_job_queue = ctx.Queue()
        _worker_status_queue = ctx.SimpleQueue()
        proc = ctx.Process(target=_worker_main, args=(
            _worker_job_queue, _worker_status_queue), daemon=True)
        proc.start()
    except Exception:
        return False
    _worker_process = proc
    _worker_pid = proc.pid
    _worker_started_at = time.monotonic()
    _worker_ready_at = None
    _worker_spawn_count += 1
    return True


def ensure_worker() -> bool:
    """مطمئن شو ورکر دائمی زنده است؛ اگر مرده یا هنوز ساخته نشده،
    یک ورکر تازه بساز. هیچ‌وقت معطلِ آماده‌شدن ورکر نمی‌شود (فقط
    spawn می‌کند و برمی‌گردد) — استارت بک‌اند و ساخت جاب هیچ‌کدام
    به‌خاطر ورکر کند نمی‌شوند؛ جاب در صف می‌ماند و ورکر وقتی گرم شد
    برش می‌دارد. True یعنی یک پروسه ورکر زنده هست (آماده یا در حال
    گرم‌شدن)؛ False یعنی spawn ناموفق بود.
    """
    global _worker_process, _worker_pid
    with _WORKER_LOCK:
        _drain_status_queue()
        proc = _worker_process
        if proc is not None and proc.is_alive():
            return True
        if proc is not None:
            # مرده — reap کن تا zombie نماند، بعد تازه بساز.
            try:
                proc.join(timeout=0)
            except Exception:
                pass
            _worker_process = None
            _worker_pid = None
        return _spawn_worker_locked()


def worker_status() -> dict:
    """وضعیت ورکر دائمی — برای تست و تشخیص: زنده است؟ گرم شده؟
    چند بار ساخته شده؟ (ready یعنی گرم‌شدن تمام شده؛ ready_at -
    started_at همان زمان spawn+گرم‌شدن است.)"""
    with _WORKER_LOCK:
        _drain_status_queue()
        proc = _worker_process
        alive = proc is not None and proc.is_alive()
        now = time.monotonic()
        return {
            "alive": alive,
            "ready": alive and _worker_ready_at is not None,
            "pid": _worker_pid if alive else None,
            "spawn_count": _worker_spawn_count,
            "uptime_seconds": (
                round(now - _worker_started_at, 2)
                if alive and _worker_started_at is not None else None),
            "ready_seconds": (
                round(_worker_ready_at - _worker_started_at, 2)
                if (alive and _worker_ready_at is not None
                    and _worker_started_at is not None) else None),
        }


def shutdown_worker(timeout: float = 2.0) -> None:
    """ورکر دائمی را تمیز خاموش کن: نگهبان None در صف، صبر کوتاه،
    بعد terminate اگر هنوز زنده است. جاب‌های منتظر در صف رها
    می‌شوند (sidecarشان «preparing» می‌ماند و poll بعدی، چون PID
    مرده، آن‌ها را «ناموفق» می‌کند).

    توجه: lifespan صدایش نمی‌زند — ورکر daemon است و موقع خروج
    پروسه بک‌اند خودش می‌میرد؛ صدا زدنش در lifespan فقط باعث می‌شد
    هر TestClient ورکر گرم را بکشد. این تابع برای خاموشی صریح (و
    تست) است.
    """
    global _worker_process, _worker_pid, _worker_ready_at
    with _WORKER_LOCK:
        proc = _worker_process
        if proc is None:
            return
        _worker_process = None
        _worker_pid = None
        _worker_ready_at = None
        try:
            if _worker_job_queue is not None:
                _worker_job_queue.put(None)
        except Exception:
            pass
        try:
            proc.join(timeout=timeout)
        except Exception:
            pass
        if proc.is_alive():
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.join(timeout=timeout)
            except Exception:
                pass


def _terminate_worker_locked() -> None:
    """ورکر فعلی را بکش (قفل _WORKER_LOCK باید گرفته شده باشد) —
    برای وقتی که گیر کرده و پیشرفت نمی‌نویسد. وضعیت ماژول پاک
    می‌شود تا ensure_worker بعدی تازه بسازد. SIGTERM اول، بعد
    kill اگر هنوز زنده بود."""
    global _worker_process, _worker_pid, _worker_ready_at
    proc = _worker_process
    _worker_process = None
    _worker_pid = None
    _worker_ready_at = None
    if proc is None:
        return
    try:
        if proc.is_alive():
            proc.terminate()
    except Exception:
        pass
    try:
        proc.join(timeout=5)
    except Exception:
        pass
    if proc.is_alive():
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.join(timeout=5)
        except Exception:
            pass


def _run_job_in_worker(job: dict) -> None:
    """یک جاب را در ورکر دائمی اجرا کن — همان تابع‌های راند ۳۶/۳۷،
    فقط دیگر spawn-target نیستند؛ حلقه ورکر صدایشان می‌زند. هر کدام
    اول sidecar را به «rendering» می‌برند و بعد ایمپورت سنگین را
    می‌کنند (که بعد از اولین جاب هر فرمت در کش است)."""
    fmt = job.get("format", "pdf")
    if fmt == "csv":
        _csv_job_worker(job["job_id"], job["spec"], job["total"],
                        job["db_path"], job["jobs_dir"],
                        job.get("prepared"))
    elif fmt == "xlsx":
        _xlsx_job_worker(job["job_id"], job["spec"], job["total"],
                         job["db_path"], job["jobs_dir"],
                         job.get("prepared"))
    else:
        _render_job_worker(job["job_id"], job["spec"], job["total"],
                           job["db_path"], job.get("fonts_dir"),
                           job["jobs_dir"], job.get("prepared"))


def _worker_main(job_queue, status_queue) -> None:
    """حلقه ورکر دائمی — در پروسه spawn جدا اجرا می‌شود.

    ترتیب عمدی است (درس چهار کرش): اول SIGINT نادیده گرفته می‌شود،
    بعد یک خط در ترمینال چاپ می‌شود و سیگنال «started» فرستاده
    می‌شود — پیش از هر ایمپورت سنگین — بعد pdf_report و csv_report
    یک بار ایمپورت می‌شوند (گرم‌شدن، ~۰٫۲ ثانیه) و سیگنال «ready»
    می‌فرستد، بعد در حلقه از صف جاب می‌گیرد. پس نه spawn ورکر ساکت
    است (ایمپورت سبک report_jobs ~۰٫۴ ثانیه) و نه جاب اول ساکت
    می‌ماند (preparing با ثانیه‌های گذشته از ثانیه صفر دیده می‌شود).

    یک جاب خراب هیچ‌وقت حلقه را نمی‌کشد: اکسپشن همان جاب را
    «ناموفق» می‌کند و حلقه ادامه می‌دهد. نگهبان None یعنی خاموشی.
    هر ۵ ثانیه که صف خالی است، چک می‌کند پدر زنده است یا نه (POSIX:
    اگر پدر مرده باشد، ورکر به init وصل شده و ppid برابر ۱ است —
    برای وقتی که پدر با SIGKILL مرده و atexit فرصت نکرده ورکر daemon
    را بکشد؛ روی ویندوز getppid نیست و این چک رد می‌شود — آنجا بستن
    ترمینال کل گروه کنسول را می‌کشد).
    """
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except (ValueError, OSError):
        pass
    print(f"[report-worker] started pid={os.getpid()}", flush=True)
    try:
        status_queue.put({"type": "started", "pid": os.getpid()})
    except Exception:
        pass
    # گرم‌شدن: ایمپورت‌های سنگین یک بار، بعد از سیگنال started.
    try:
        from . import csv_report, excel_report, pdf_report  # noqa: F401
    except Exception as exc:  # noqa: BLE001 — ورکر بی‌مصرف است؛ بمیر
        print(f"[report-worker] warmup failed: {exc}", flush=True)
        try:
            status_queue.put({"type": "warmup_failed",
                              "pid": os.getpid(), "error": str(exc)})
        except Exception:
            pass
        return
    try:
        status_queue.put({"type": "ready", "pid": os.getpid()})
    except Exception:
        pass
    print(f"[report-worker] ready pid={os.getpid()}", flush=True)
    while True:
        try:
            job = job_queue.get(timeout=5)
        except queue_module.Empty:
            if os.name == "posix":
                try:
                    if os.getppid() == 1:
                        print("[report-worker] parent gone, exiting",
                              flush=True)
                        return
                except OSError:
                    pass
            continue
        except (OSError, ValueError, EOFError):
            return
        if job is None:
            return
        if not isinstance(job, dict) or "job_id" not in job:
            continue
        try:
            _run_job_in_worker(job)
        except Exception as exc:  # noqa: BLE001 — یک جاب حلقه را نکشد
            try:
                if _is_cancelled(job["job_id"]):
                    _finish_cancelled(job["job_id"])
                else:
                    _update_sidecar(
                        job["job_id"], status="failed",
                        error=f"ساخت گزارش ناموفق بود: {exc}")
            except Exception:
                pass


def _render_job_worker(job_id: str, spec: dict, total: int,
                       db_path: str, fonts_dir: str | None,
                       jobs_dir: str, prepared: dict | None = None) -> None:
    """یک جاب PDF را بساز و sidecar را به‌روز کن.

    در ورکر دائمی اجرا می‌شود (حلقه `_worker_main` صدایش می‌زند)؛
    هیچ قفل یا اتصال پروسه پدر را به ارث نمی‌برد. هر اکسپشنی اینجا
    بگیرد، فقط همین جاب «ناموفق» می‌شود؛ بک‌اند اصلا خبر نمی‌شود جز
    از روی sidecar.

    ترتیب عمدی است (راوند ۳۷ — باگ سکوت ویندوز): اولین کار، بردن
    sidecar به «rendering» است — پیش از ایمپورت سنگین pdf_report؛ پس
    کاربر از ثانیه صفر پیشرفت می‌بیند. (در ورکر دائمی ایمپورت
    pdf_report بعد از اولین جاب در کش است و دیگر سکوت ندارد.)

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
        _check_cancelled(job_id)  # راوند ۶۷: دکمه «توقف»
        _update_sidecar(job_id, status="rendering",
                        rows_rendered=rows_rendered)

    try:
        _check_cancelled(job_id)  # راوند ۶۷: در صف لغو شده بود؟
        _update_sidecar(job_id, status="rendering", pid=os.getpid())
        from . import pdf_report

        data = pdf_report.make_pdf_streaming(
            spec, total=total, fonts_dir=fonts_dir, progress_cb=progress,
            prepared=prepared)
        tmp_pdf = jobs_dir_path / f"{job_id}.pdf.tmp"
        tmp_pdf.write_bytes(data)
        _check_cancelled(job_id)  # راوند ۶۷
        os.replace(tmp_pdf, jobs_dir_path / f"{job_id}.pdf")
        _update_sidecar(job_id, status="ready", rows_rendered=total,
                        openai_loaded=("openai" in sys.modules))
    except ReportCancelled:
        _finish_cancelled(job_id, jobs_dir_path)
    except Exception as exc:  # noqa: BLE001 — دلیلش در sidecar می‌رود
        if _is_cancelled(job_id):
            _finish_cancelled(job_id, jobs_dir_path)
            return
        _update_sidecar(job_id, status="failed",
                        error=f"ساخت PDF ناموفق بود: {exc}",
                        openai_loaded=("openai" in sys.modules))


def _csv_job_worker(job_id: str, spec: dict, total: int,
                    db_path: str, jobs_dir: str,
                    prepared: dict | None = None) -> None:
    """یک جاب CSV را بساز و sidecar را به‌روز کن (راوند ۳۷).

    در ورکر دائمی اجرا می‌شود (حلقه `_worker_main` صدایش می‌زند).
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
        _check_cancelled(job_id)  # راوند ۶۷: دکمه «توقف»
        _update_sidecar(job_id, status="rendering",
                        rows_rendered=rows_written)

    try:
        _check_cancelled(job_id)  # راوند ۶۷: در صف لغو شده بود؟
        _update_sidecar(job_id, status="rendering", pid=os.getpid())
        tmp_csv = jobs_dir_path / f"{job_id}.csv.tmp"
        with open(tmp_csv, "wb") as f:
            written = csv_report.write_csv(
                spec, total, f, progress_cb=progress, prepared=prepared)
        _check_cancelled(job_id)  # راوند ۶۷
        os.replace(tmp_csv, jobs_dir_path / f"{job_id}.csv")
        _update_sidecar(job_id, status="ready", rows_rendered=written,
                        openai_loaded=("openai" in sys.modules))
    except ReportCancelled:
        _finish_cancelled(job_id, jobs_dir_path)
    except Exception as exc:  # noqa: BLE001 — دلیلش در sidecar می‌رود
        if _is_cancelled(job_id):
            _finish_cancelled(job_id, jobs_dir_path)
            return
        _update_sidecar(job_id, status="failed",
                        error=f"ساخت CSV ناموفق بود: {exc}",
                        openai_loaded=("openai" in sys.modules))


def _xlsx_job_worker(job_id: str, spec: dict, total: int,
                     db_path: str, jobs_dir: str,
                     prepared: dict | None = None) -> None:
    """یک جاب Excel را بساز و sidecar را به‌روز کن (راوند ۴۲).

    در ورکر دائمی اجرا می‌شود (حلقه `_worker_main` صدایش می‌زند).
    مثل ورکر CSV ولی با openpyxl در حالت write-only استریم می‌کند:
    ردیف‌ها دسته‌دسته از کرسر باز می‌آیند
    (iter_report_rows_streaming) و همان‌جا در فایل نوشته می‌شوند —
    حافظه ورکر با تعداد ردیف رشد نمی‌کند. ترتیب مثل ورکر CSV است:
    اول sidecar به «rendering»، بعد نوشتن — تا پنجره سکوت نباشد.

    راوند ۳۸ — prepared: مثل ورکر CSV، کوئری هسته آماده از پروسه
    API می‌آید و ورکر هیچ‌وقت بهینه‌ساز را صدا نمی‌زند؛ موقع
    تمام‌شدن، «openai_loaded» در sidecar ثبت می‌شود.
    """
    from . import excel_report

    global JOBS_DIR
    JOBS_DIR = Path(jobs_dir)
    jobs_dir_path = Path(jobs_dir)
    store.set_db_path(db_path)

    def progress(rows_written: int, total_rows: int) -> None:
        _check_cancelled(job_id)  # راوند ۶۷: دکمه «توقف»
        _update_sidecar(job_id, status="rendering",
                        rows_rendered=rows_written)

    try:
        _check_cancelled(job_id)  # راوند ۶۷: در صف لغو شده بود؟
        _update_sidecar(job_id, status="rendering", pid=os.getpid())
        tmp_xlsx = jobs_dir_path / f"{job_id}.xlsx.tmp"
        with open(tmp_xlsx, "wb") as f:
            written = excel_report.write_xlsx(
                spec, total, f, progress_cb=progress, prepared=prepared)
        _check_cancelled(job_id)  # راوند ۶۷
        os.replace(tmp_xlsx, jobs_dir_path / f"{job_id}.xlsx")
        _update_sidecar(job_id, status="ready", rows_rendered=written,
                        openai_loaded=("openai" in sys.modules))
    except ReportCancelled:
        _finish_cancelled(job_id, jobs_dir_path)
    except Exception as exc:  # noqa: BLE001 — دلیلش در sidecar می‌رود
        if _is_cancelled(job_id):
            _finish_cancelled(job_id, jobs_dir_path)
            return
        _update_sidecar(job_id, status="failed",
                        error=f"ساخت Excel ناموفق بود: {exc}",
                        openai_loaded=("openai" in sys.modules))


def _job_filename(fmt: str, spec: dict) -> str:
    """اسم فایل خروجی جاب بر اساس فرمتش."""
    if fmt == "csv":
        from . import csv_report
        return csv_report.csv_filename(spec)
    if fmt == "xlsx":
        from . import excel_report
        return excel_report.xlsx_filename(spec)
    title = report_builder.view_info(spec["entity"])["title"]
    return f"گزارش-{title}-{today_shamsi()}.pdf"


def create_job(spec: dict, total: int, fmt: str = "pdf",
               fonts_dir: str | None = None) -> dict:
    """یک جاب بساز و به ورکر دائمی بسپار؛ فورا وضعیت را برگردان.

    وضعیت اول «preparing» است (راوند ۳۷ — به‌جای «queued» قدیمی):
    جاب در صف ورکر است؛ ورکر یا گرم شده و همان لحظه برش می‌دارد یا
    دارد گرم می‌شود (جاب اول بعد از استارت بک‌اند) یا مشغول جاب
    قبلی است — در هر سه حالت کاربر از همان ثانیه صفر
    «در حال آماده‌سازی…» را با ثانیه‌های گذشته می‌بیند و هیچ پنجره
    سکوتی نیست. ورکر با اولین کارش sidecar را به «rendering» می‌برد.
    fmt برابر «pdf» یا «csv» یا «xlsx» است (پیش‌فرض pdf — رفتار راند ۳۶
    عینا؛ xlsx راوند ۴۲).
    fonts_dir فقط برای تست است (فونت خراب → ورکر ناموفق می‌شود)؛
    در کار عادی همیشه فونت‌های data/fonts استفاده می‌شوند.
    """
    if fmt not in ("pdf", "csv", "xlsx"):
        raise ValueError(
            f"فرمت جاب باید pdf یا csv یا xlsx باشد، نه «{fmt}».")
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
    # راوند ۴۰ — ورکر دائمی: جاب فقط یک دیکشنری کوچک در صف ورکر
    # می‌گذارد؛ ورکر گرم همان لحظه برش می‌دارد و sidecar را به
    # «rendering» می‌برد. اگر ورکر مرده باشد، ensure_worker همان‌جا
    # تازه‌اش را می‌سازد. spawn تازه فقط وقتی پیش می‌آید که ورکری
    # هر جاب spawn تازه نمی‌خواهد — همان سکوتِ spawn بود که چهار بار
    # Ctrl+C و مرگ بک‌اند را ساخت.
    if not ensure_worker():
        _update_sidecar(
            job_id, status="failed",
            error="ورکر ساخت گزارش بالا نیامد — دوباره دانلود را بزن.")
        raise RuntimeError("ورکر ساخت گزارش بالا نیامد.")
    # راوند ۴۱ — اول PID را در sidecar بنویس، بعد جاب را در صف بگذار:
    # ورکر گرم همان لحظه که جاب را از صف برمی‌دارد sidecar را به
    # «rendering» می‌برد؛ اگر put اول می‌آمد، دو نویسنده هم‌زمان
    # (اینجا و ورکر) روی sidecar می‌نوشتند و جایگزینی tmp یکی‌شان
    # با WinError 2 می‌مرد (همان خطای CSV). با این ترتیب، وقتی ورکر
    # شروع می‌کند، PID از قبل در sidecar هست.
    _update_sidecar(job_id, pid=_worker_pid)
    _worker_job_queue.put({
        "job_id": job_id,
        "spec": spec,
        "total": total,
        "format": fmt,
        "db_path": str(store.get_db_path()),
        "fonts_dir": (fonts_dir if fonts_dir is not None
                      else _default_fonts_dir()),
        "jobs_dir": str(JOBS_DIR),
        "prepared": prepared,
    })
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


def create_ready_xlsx_job(spec: dict, total: int) -> dict:
    """یک جاب Excel آماده بساز — مسیر فوری گزارش کوچک (راوند ۴۲).

    مثل create_ready_csv_job: Excel کوچک (≤ INSTANT_MAX_ROWS) در
    همان درخواست، در همین پروسه، نوشته می‌شود — fetchall با سقف
    ۲۰۰۰ ردیف (~۳MB) و RLock فقط همان مدت کوتاهِ خواندن نگه داشته
    می‌شود. فایل فورا روی دیسک است و sidecar از اول «ready» است،
    پس جواب API یک لینک مستقیم سرور است (نه blob — فرانت‌اند همان
    لینک را باز می‌کند). اگر نوشتن خطا داد، sidecar اصلا ساخته
    نمی‌شود و خطا به صدا زننده برمی‌گردد.
    """
    from . import excel_report

    _reap_finished_workers()
    cleanup_report_jobs()
    job_id = str(uuid.uuid4())
    title = report_builder.view_info(spec["entity"])["title"]
    now = time.time()
    tmp_xlsx = JOBS_DIR / f"{job_id}.xlsx.tmp"
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with open(tmp_xlsx, "wb") as f:
            written = excel_report.write_xlsx(spec, total, f,
                                              use_streaming=False)
    except Exception:
        try:
            tmp_xlsx.unlink()
        except OSError:
            pass
        raise
    os.replace(tmp_xlsx, JOBS_DIR / f"{job_id}.xlsx")
    _write_sidecar(job_id, {
        "job_id": job_id,
        "status": "ready",
        "format": "xlsx",
        "entity": spec["entity"],
        "title": title,
        "filename": excel_report.xlsx_filename(spec),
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
            # راوند ۴۰ — مرگ ورکر دیگر نیاز به ری‌استارت بک‌اند
            # ندارد: همین‌جا ورکر تازه ساخته می‌شود تا جاب بعدی کار
            # کند.
            ensure_worker()
        elif time.time() - data.get("updated_at", 0) > STALL_SECONDS:
            # ورکر زنده است ولی ۱۰ دقیقه پیشرفتی نداشته — گیر کرده؛
            # رندر واقعی هر ۵۰۰ ردیف (کمتر از یک ثانیه) پیشرفت
            # می‌نویسد، پس سکوت ۱۰ دقیقه‌ای یعنی هنگ. ورکر را بکش و
            # تازه‌اش را بساز تا صف جلو برود (جابِ گیرکرده «ناموفق»
            # می‌شود).
            with _WORKER_LOCK:
                _terminate_worker_locked()
            data = _update_sidecar(
                job_id, status="failed",
                error="ساخت گزارش متوقف شد — ورکر ۱۰ دقیقه پیشرفتی "
                      "نداشت. دوباره دانلود را بزن.")
            ensure_worker()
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
    ext = {"csv": "csv", "xlsx": "xlsx"}.get(data.get("format"), "pdf")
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
        # راوند ۴۱ — tmpهای sidecar حالا اسم یکتا دارند
        # (<id>.json.tmp.<pid>.<rand>)، پس با glob جمع می‌شوند؛ ورودی
        # ثابت قدیمی (<id>.json.tmp) هم می‌ماند تا باقی‌مانده اجراهای
        # پیش از رفع هم پاک شود.
        json_tmps = list(JOBS_DIR.glob(f"{job_id}.json.tmp.*"))
        for path in (sidecar, _pdf_path(job_id), _csv_path(job_id),
                     _xlsx_path(job_id),
                     JOBS_DIR / f"{job_id}.pdf.tmp",
                     JOBS_DIR / f"{job_id}.csv.tmp",
                     JOBS_DIR / f"{job_id}.xlsx.tmp",
                     JOBS_DIR / f"{job_id}.json.tmp",
                     *json_tmps):
            try:
                if path.is_file():
                    path.unlink()
                    deleted += 1
            except OSError:
                pass
    # فایل‌های یتیم (خروجی بدون sidecar) که قدیمی‌اند.
    for out in (list(JOBS_DIR.glob("*.pdf")) + list(JOBS_DIR.glob("*.pdf.tmp"))
                + list(JOBS_DIR.glob("*.csv")) + list(JOBS_DIR.glob("*.csv.tmp"))
                + list(JOBS_DIR.glob("*.xlsx")) + list(JOBS_DIR.glob("*.xlsx.tmp"))
                + list(JOBS_DIR.glob("*.json.tmp"))
                + list(JOBS_DIR.glob("*.json.tmp.*"))):
        if not _sidecar_path(out.name.split(".")[0]).is_file():
            try:
                if now - out.stat().st_mtime > max_age_seconds:
                    out.unlink()
                    deleted += 1
            except OSError:
                pass
    return deleted
