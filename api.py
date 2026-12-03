"""API برای رابط کاربری Angular — همین کدهای پایتون، پشت HTTP.

اجرا:
    uvicorn api:app --reload --port 8000

بعد Angular از http://localhost:8000/api/chat صدا می‌زند.
گریدها و نمودار ماژول‌ها هم از /api/modules و /api/records می‌خوانند.
"""
import io
import uuid
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from maintenance import (config, last_report, pdf_report, query_log,
                         report_builder, report_jobs, session_memory, store,
                         tool_select, vehicle_context)
from maintenance.chat import SYSTEM_PROMPT, chat_one_turn
from maintenance.dates import today_shamsi
from maintenance.memory import count_messages_tokens
from maintenance.seed import seed_demo_data
from maintenance.workflow import WORKFLOW_STAGES, confirm_repair_request_step


@asynccontextmanager
async def lifespan(app: FastAPI):
    """موقع بالا آمدن API: اول جدول‌های دیتابیس را بساز، بعد داده نمایشی
    را یک بار بساز (اگر دیتابیس خالی باشد)."""
    store.init_db()
    seed_demo_data()
    # راوند ۳۶: فایل‌های جاب PDF قدیمی (تمام‌شده‌ها و نیمه‌کاره‌های
    # مرده) را پاک کن — جابِ ready فایلش را نگه می‌دارد تا وقتی TTL
    # بگذرد؛ جابِ در حال اجرا بعد از ری‌استارت مرده حساب می‌شود و در
    # poll بعدی «ناموفق» می‌شود.
    report_jobs.cleanup_report_jobs()
    # راوند ۴۰ — ورکر دائمی گزارش را همین‌جا، در پس‌زمینه، بالا بیاور:
    # ensure_worker فقط spawn می‌کند و برمی‌گردد (معطل گرم‌شدن
    # نمی‌شود)، پس «Application startup complete» عقب نمی‌افتد؛
    # ورکر وقتی گرم شد سیگنال ready می‌فرستد و جاب اول بعد از استارت
    # همان را می‌گیرد. اگر spawn ناموفق بود، اولین create_job دوباره
    # تلاش می‌کند — استارت بک‌اند به‌خاطر ورکر نمی‌میرد.
    report_jobs.ensure_worker()
    yield


app = FastAPI(title="Vehicle Maintenance Workflow", lifespan=lifespan)

# Angular روی پورت 4200 اجرا می‌شود؛ اجازه بده به API وصل شود.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:4200", "http://127.0.0.1:4200"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# حافظه چت در دیتابیس است (جدول session_memory)، نه در حافظه برنامه؛
# پس API بی‌حافظه (stateless) است و ری‌استارت بک‌اند تاریخچه را پاک نمی‌کند.
# هر جلسه با session_id شناخته می‌شود (هنوز لاگین نداریم؛ user_id بعداً می‌آید).

# ماژول‌ها: کلید، نام فارسی، و تابع لیست رکوردها
MODULES = [
    {"key": "equipment", "name": "تجهیزها", "list_fn": store.list_vehicles},
    {"key": "inspections", "name": "بازدیدها (قدیمی)", "list_fn": store.list_inspections},
    {"key": "evaluations", "name": "ارزیابی‌ها", "list_fn": store.list_evaluations},
    {"key": "faults", "name": "خرابی‌ها", "list_fn": store.list_faults},
    {"key": "requests", "name": "درخواست‌های تعمیراتی", "list_fn": store.list_requests},
    {"key": "work_orders", "name": "حکم‌های کار", "list_fn": store.list_work_orders},
    {"key": "fault_bank", "name": "بانک خرابی", "list_fn": store.list_fault_bank},
    {"key": "units", "name": "یگان‌ها", "list_fn": store.list_units},
    {"key": "garages", "name": "تعمیرگاه‌ها", "list_fn": store.list_garages},
    {"key": "personnel", "name": "پرسنل", "list_fn": store.list_personnel},
]


def _find_module(key: str) -> dict:
    """ماژول را با کلید پیدا کن؛ اگر نبود خطای 404 بده."""
    for module in MODULES:
        if module["key"] == key:
            return module
    raise HTTPException(status_code=404, detail=f"ماژول «{key}» پیدا نشد.")


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


class ChatResponse(BaseModel):
    reply: str
    session_id: str
    tokens: int
    max_tokens: int
    used_tool: bool
    # اگر در این دور درخواست تعمیراتی آماده شده باشد، پنجره تایید با این اطلاعات باز می‌شود
    pending_confirmation: dict | None = None
    # اگر در این دور گزارش‌ساز اجرا شد، spec آن — فرانت‌اند از رویش
    # دکمه «دانلود PDF گزارش» را زیر پیام نشان می‌دهد
    report: dict | None = None


class ReportFilter(BaseModel):
    field: str
    op: str
    value: str | float | int | None = None


class ReportSpec(BaseModel):
    entity: str
    filters: list[ReportFilter] = []
    sort_by: str | None = None
    sort_dir: str = "asc"
    limit: int = 50
    # تعداد واقعی ردیف‌ها — چت آن را با COUNT حساب کرده و روی spec می‌گذارد
    # تا PDF بدون COUNT دوباره ساخته شود؛ اگر نبود، PDF خودش COUNT می‌زند.
    total: int | None = None


class ConfirmRequest(BaseModel):
    confirmation_id: str
    confirmed: bool
    # جلسه چتی که تاییدیه از آن آمده؛ اگر بدهی، نتیجه تایید به مکالمه‌اش
    # اضافه می‌شود تا مدل در دور بعدی بداند درخواست ثبت (یا رد) شده و دوباره نپرسد
    session_id: str | None = None


class ConfirmResponse(BaseModel):
    ok: bool
    tracking: str | None = None
    message: str


@app.get("/api/health")
def health():
    """سلامتی API را برگردان؛ مدل هم نشان بده."""
    return {"status": "ok", "model": config.LLM_MODEL}


@app.get("/api/debug/queries")
def debug_queries(limit: int = 50):
    """آخرین کوئری‌های اجرا شده — برای دیدن SQL و زمان و نقشه اجرا
    (راوند ۳۴؛ جواب سؤال «کویری ها رو چجوری میشه ببینم؟»).

    هر ورودی: sql، params، ms (میلی‌ثانیه)، rows، plan (خط‌های
    EXPLAIN QUERY PLAN)، source (تابعی که کوئری را صدا زده)، ts.
    ورودی‌های kind=optimization همان بازبینی مدل‌اند (SQL اصلی و بهینه
    + هر دو نقشه + دلیل برگشت اگر بهینه رد شده باشد). تازه‌ترین اول.
    """
    return {"queries": query_log.recent(limit)}


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    """یک پیام بگیر، با همان منطق chat.py جواب بده.

    جریان حافظه (stateless): حافظه سشن را از دیتابیس بخوان،
    کانتکس را بساز (خلاصه غلتان + چند پیام آخر + پیام جدید)،
    جواب بده و حافظه جدید را ذخیره کن.
    """
    if not config.LLM_API_KEY or not config.LLM_BASE_URL:
        raise HTTPException(
            status_code=400,
            detail="اول TOKEN_HARBOR_API_KEY و LLM_BASE_URL را در فایل .env بگذار.",
        )
    session_id = req.session_id or str(uuid.uuid4())
    memory = session_memory.load_session(session_id)
    # اگر بحث درباره یک پلاک مشخص است، بلوک کانتکس همان خودرو هم
    # به system prompt اضافه می‌شود (vehicle_context) — فقط همین دور.
    plate = tool_select.detect_plate(req.message) or memory["active_plate"]
    prompt = vehicle_context.system_prompt_for_plate(SYSTEM_PROMPT, plate)
    messages, included = session_memory.build_context(prompt, memory, req.message)

    before = len(messages)
    result = chat_one_turn(messages, active_plate=memory["active_plate"])
    session_memory.save_turn(session_id, memory, messages, included,
                             active_plate=result["active_plate"])
    used_tool = any(m.get("role") == "tool" for m in messages[before:])

    # راوند ۳۸ — دکمه دانلود را کد می‌چسباند، نه پرامپت (قانون پرامپت
    # راوند ۳۵ توسط مدل واقعی رعایت نشد: پیام «با زدن دکمه گزارش را
    # دانلود کن» می‌آمد بدون اینکه دکمه‌ای زیر پیام باشد):
    # - اگر این دور spec دارد، همان را برای این سشن ذخیره کن (آخرین
    #   گزارش، برای پیگیری‌های بعدی).
    # - اگر spec ندارد ولی پیام پیگیری گزارش است و spec ذخیره‌شده‌ای
    #   هست، همان را به جواب بچسبان — هر دو دکمه (PDF + CSV) زیر پیام
    #   تازه می‌آیند، بدون اینکه مدل ابزار زده باشد.
    # - اگر متن جواب از دکمه دانلود حرف می‌زند ولی نه spec هست و نه
    #   spec ذخیره‌شده، همان جمله با جمله درست عوض می‌شود — مدل دیگر
    #   نمی‌تواند دکمه‌ای را وعده بدهد که وجود ندارد.
    report = result.get("report")
    reply = result["reply"]
    if report is not None:
        last_report.save_last_report_spec(session_id, report)
    else:
        stored = last_report.load_last_report_spec(session_id)
        if stored is not None and last_report.is_report_followup(req.message):
            report = stored
        elif stored is None and "دکمه" in reply and "دانلود" in reply:
            reply = last_report.rewrite_button_mention(reply)

    return ChatResponse(
        reply=reply,
        session_id=session_id,
        tokens=count_messages_tokens(messages),
        max_tokens=config.MAX_TOKENS,
        used_tool=used_tool,
        pending_confirmation=result["pending_confirmation"],
        report=report,
    )


@app.post("/api/reports/pdf")
def download_report_pdf(spec: ReportSpec):
    """همان گزارش‌ساز را به PDF فارسی تبدیل کن و برای دانلود برگردان.

    بدنه همان spec گزارش است (entity + filters + sort + total)؛ PDF
    همه ردیف‌های مطابق را می‌گیرد — بدون LIMIT (راوند ۳۲). limit روی
    PDF اثری ندارد. total را چت با COUNT حساب کرده؛ اگر نبود، PDF
    خودش COUNT می‌زند. گزارش دوباره از دیتابیس ساخته می‌شود، پس نیازی
    به نگه‌داشتن گزارش‌های قبلی روی سرور نیست.

    راوند ۳۶ — دو مسیر: گزارش کوچک (تا ۲۰۰۰ ردیف) همان‌جا در همین
    درخواست ساخته و برگردانده می‌شود (مثل قبل)؛ گزارش بزرگ جاب
    پس‌زمینه می‌شود و فورا ۲۰۲ با شناسه جاب برمی‌گردد — فرانت‌اند با
    GET /api/reports/jobs/<id> پیشرفت را می‌پرسد و وقتی آماده شد،
    فایل را از GET .../file با لینک مستقیم سرور می‌گیرد (نه blob —
    IDM نمی‌تواند blob بگیرد). رندر بزرگ در پروسه جدا (ورکر) انجام
    می‌شود تا نتواند بک‌اند را بکشد (راوند ۳۵: کرش موقع رندر ۶۳ هزار
    ردیفی).
    """
    try:
        title = report_builder.view_info(spec.entity)["title"]
        total = spec.total
        if total is None:
            total = report_builder.count_report_rows(spec.model_dump())
        if total > report_jobs.INSTANT_MAX_ROWS:
            status = report_jobs.create_job(spec.model_dump(), total)
            return JSONResponse(status_code=202, content=status)
        pdf_bytes = pdf_report.make_pdf_streaming(
            spec.model_dump(), total=total)
    except report_builder.ReportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except pdf_report.FontMissingError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    filename = f"گزارش-{title}-{today_shamsi()}.pdf"
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition":
                 "attachment; filename=\"report.pdf\"; "
                 f"filename*=UTF-8''{quote(filename)}"})


@app.get("/api/reports/jobs/{job_id}")
def report_job_status(job_id: str):
    """وضعیت یک جاب گزارش: preparing/rendering/ready/failed + پیشرفت.

    ردیف‌های ساخته‌شده و ثانیه‌های گذشته همین‌جا می‌آید؛ فرانت‌اند هر
    یک ثانیه می‌پرسد تا وقتی ready یا failed شود.
    """
    status = report_jobs.get_job_status(job_id)
    if status is None:
        raise HTTPException(status_code=404,
                            detail="گزارشی با این شناسه نیست.")
    return status


@app.get("/api/reports/jobs/{job_id}/file")
def report_job_file(job_id: str):
    """فایل تمام‌شده یک جاب — لینک مستقیم سرور (نه blob).

    فقط وقتی جاب ready است؛ هنوز آماده نیست → 409، ناشناخته → 404.
    Content-Disposition همان اسم فایل گزارش است تا مرورگر و IDM آن را
    با اسم درست ذخیره کنند و resume هم کار کند. نوع فایل از فرمت جاب
    می‌آید (PDF یا CSV — راوند ۳۷).
    """
    status = report_jobs.get_job_status(job_id)
    if status is None:
        raise HTTPException(status_code=404,
                            detail="گزارشی با این شناسه نیست.")
    if status["status"] != "ready":
        raise HTTPException(status_code=409, detail=(
            "گزارش هنوز آماده نیست — وضعیت فعلی: "
            f"{status['status']} ({status['rows_rendered']} از "
            f"{status['total']} ردیف)."))
    path, filename = report_jobs.job_file(job_id)
    if path is None:
        raise HTTPException(status_code=404,
                            detail="فایل گزارش پیدا نشد.")
    fmt = status.get("format")
    media_type = ("text/csv" if fmt == "csv"
                  else "application/vnd.openxmlformats-officedocument."
                       "spreadsheetml.sheet" if fmt == "xlsx"
                  else "application/pdf")
    return FileResponse(
        path, media_type=media_type,
        headers={"Content-Disposition":
                 "attachment; filename=\"report\"; "
                 f"filename*=UTF-8''{quote(filename)}"})


@app.post("/api/reports/csv")
def download_report_csv(spec: ReportSpec):
    """همان گزارش‌ساز را به CSV بده — مسیر سریع گزارش بزرگ (راوند ۳۷).

    بدنه همان spec گزارش است (entity + filters + sort + total)؛ CSV
    همه ردیف‌های مطابق را می‌گیرد — بدون LIMIT. total را چت با COUNT
    حساب کرده؛ اگر نبود، خودش COUNT می‌زند. برخلاف PDF فوری که
    بایت‌ها را با blob برمی‌گرداند، CSV همیشه لینک مستقیم سرور است
    (راوند ۳۷ — IDM نمی‌تواند blob بگیرد): گزارش کوچک (تا ۲۰۰۰ ردیف)
    همان‌جا نوشته می‌شود و ۲۰۰ با وضعیت ready + file_url برمی‌گردد؛
    گزارش بزرگ جاب پس‌زمینه می‌شود و ۲۰۲ با شناسه جاب — فرانت‌اند با
    GET /api/reports/jobs/<id> پیشرفت را می‌پرسد و وقتی آماده شد،
    فایل را از GET .../file با لینک مستقیم می‌گیرد. CSV با BOM است
    (utf-8-sig) تا اکسل فارسی را درست نشان بدهد.
    """
    try:
        report_builder.view_info(spec.entity)
        total = spec.total
        if total is None:
            total = report_builder.count_report_rows(spec.model_dump())
        if total > report_jobs.INSTANT_MAX_ROWS:
            status = report_jobs.create_job(spec.model_dump(), total,
                                            fmt="csv")
            return JSONResponse(status_code=202, content=status)
        status = report_jobs.create_ready_csv_job(spec.model_dump(), total)
        return JSONResponse(status_code=200, content=status)
    except report_builder.ReportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/reports/xlsx")
def download_report_xlsx(spec: ReportSpec):
    """همان گزارش‌ساز را به Excel بده — فایل .xlsx واقعی (راوند ۴۲).

    بدنه همان spec گزارش است (entity + filters + sort + total)؛
    Excel همه ردیف‌های مطابق را می‌گیرد — بدون LIMIT. total را چت
    با COUNT حساب کرده؛ اگر نبود، خودش COUNT می‌زند. مثل CSV همیشه
    لینک مستقیم سرور است (نه blob — IDM نمی‌تواند blob بگیرد):
    گزارش کوچک (تا ۲۰۰۰ ردیف) همان‌جا نوشته می‌شود و ۲۰۰ با وضعیت
    ready + file_url برمی‌گردد؛ گزارش بزرگ جاب پس‌زمینه می‌شود و
    ۲۰۲ با شناسه جاب — فرانت‌اند با GET /api/reports/jobs/<id>
    پیشرفت را می‌پرسد و وقتی آماده شد، فایل را از GET .../file با
    لینک مستقیم می‌گیرد. عددها در اکسل عدد می‌مانند (جمع و میانگین
    می‌گیرد)؛ سرستون فارسی و ستون‌ها راست‌به‌چپ‌اند.
    """
    try:
        report_builder.view_info(spec.entity)
        total = spec.total
        if total is None:
            total = report_builder.count_report_rows(spec.model_dump())
        if total > report_jobs.INSTANT_MAX_ROWS:
            status = report_jobs.create_job(spec.model_dump(), total,
                                            fmt="xlsx")
            return JSONResponse(status_code=202, content=status)
        status = report_jobs.create_ready_xlsx_job(spec.model_dump(), total)
        return JSONResponse(status_code=200, content=status)
    except report_builder.ReportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/confirm-repair-request", response_model=ConfirmResponse)
def confirm_repair_request(req: ConfirmRequest):
    """تاییدیه در انتظار درخواست تعمیراتی را تایید یا رد کن.

    تایید → درخواست ثبت می‌شود و شماره رهگیری REQ می‌گیرد.
    رد → تاییدیه پاک می‌شود و هیچ درخواستی ثبت نمی‌شود.
    یک بار تایید کافی است؛ نتیجه به مکالمه اضافه می‌شود تا مدل دوباره نپرسد.
    """
    # پلاک را قبل از تایید بخوان (بعد از تایید، تاییدیه پاک می‌شود)
    pending = store.get_pending_confirmation(req.confirmation_id)
    outcome = confirm_repair_request_step(req.confirmation_id, req.confirmed)
    # تایید/رد، وضعیت خودرو را عوض می‌کند (درخواست ثبت شد یا نه)؛
    # پس کانتکس جدول آن خودرو را همین‌جا به‌روز کن.
    if pending is not None:
        vehicle_context.refresh_vehicle_context(pending["plate"])
    # نتیجه تایید را به حافظه جلسه چت اضافه کن تا مدل در دور بعدی بداند چه شد
    # (حافظه در دیتابیس است؛ اگر سشن نبود ساخته می‌شود)
    if req.session_id:
        session_memory.append_system_note(
            req.session_id,
            f"[نتیجه تایید درخواست تعمیراتی] {outcome['message']}",
        )
    return ConfirmResponse(
        ok=outcome["ok"],
        tracking=outcome["tracking"],
        message=outcome["message"],
    )


@app.get("/api/modules")
def modules():
    """همه ماژول‌ها را با تعداد رکورد و مراحل workflow برگردان.

    تعداد با COUNT(*) خوانده می‌شود، نه با خواندن لیست کامل — با
    ۶ میلیون ارزیابی، len(list_fn()) جواب چند گیگابایتی می‌ساخت.
    """
    return {
        "modules": [
            {"key": m["key"], "name": m["name"],
             "count": store.count_module_records(m["key"])}
            for m in MODULES
        ],
        "stages": WORKFLOW_STAGES,
    }


@app.get("/api/records/{module_key}")
def records(module_key: str, page: int = 1, page_size: int = 12, q: str = ""):
    """رکوردهای یک ماژول را صفحه‌به‌صفحه برگردان (راوند ۲۴).

    فقط همین صفحه از سرور می‌آید + تعداد کل؛ گرید و گاراژ دیگر کل
    جدول را نمی‌خوانند. q فقط برای تجهیزها (نام/پلاک/یگان).
    """
    module = _find_module(module_key)
    page, page_size, total, recs = store.list_records_page(
        module_key, page, page_size, q or None)
    return {"module": module["key"], "name": module["name"],
            "total": total, "page": page, "page_size": page_size,
            "records": recs}


@app.get("/api/vehicles/{plate}/history")
def vehicle_history(plate: str):
    """تاریخچه کامل یک پلاک — DTO برای مودال گاراژ و لودر کانتکس چت."""
    history = store.vehicle_history(plate)
    if history is None:
        raise HTTPException(
            status_code=404, detail=f"خودرویی با پلاک {plate} پیدا نشد.")
    return history


@app.get("/api/records/{module_key}/{tracking_id}")
def record_detail(module_key: str, tracking_id: str):
    """جزئیات یک رکورد را با شماره رهگیری برگردان (راوند ۲۸).

    قبلاً کل `list_fn()` ماژول ساخته و حلقه زده می‌شد تا یکی پیدا
    شود (روی دموی ۵۰۰۰ تجهیز: ۰٫۷ ثانیه برای یک ارزیابی). حالا
    `store.get_record` با یک کوئری ایندکس‌دار همان رکورد را می‌آورد؛
    شکل پاسخ و ۴۰۴ برای شناسه ناشناس عوض نشده.
    """
    module = _find_module(module_key)
    record = store.get_record(module_key, tracking_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"رکوردی با شماره {tracking_id} پیدا نشد.")
    return {"module": module["key"], "name": module["name"], "record": record}
