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

from maintenance import (chart_report, config, deletion, last_report,
                         pdf_report, query_log,
                         report_builder, report_jobs, session_memory, store,
                         tool_select, vehicle_context)
from maintenance.chat import SYSTEM_PROMPT, chat_one_turn
from maintenance.dates import today_shamsi
from maintenance.memory import count_messages_tokens
from maintenance.seed import seed_demo_data
from maintenance.workflow import (
    WORKFLOW_STAGES, add_mechanic_to_work_order_step,
    add_part_to_work_order_step, approve_request_step,
    assign_mechanic_to_garage_step, cancel_work_order_step,
    complete_work_order_step, confirm_repair_request_step,
    create_grouped_work_orders_step,
    register_evaluation_step, register_equipment_step, register_fault_step,
    register_repair_request_step, register_work_order_step,
    reject_request_step, remove_mechanic_from_garage_step,
    work_order_cost_step,
)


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
    # اگر کاربر صدور حکم کار خواسته باشد، مودال گروه‌بندی خرابی‌ها با
    # این اطلاعات باز می‌شود (راوند ۵۴)
    pending_work_order_grouping: dict | None = None
    # اگر در این دور گزارش‌ساز اجرا شد، spec آن — فرانت‌اند از رویش
    # دکمه «دانلود PDF گزارش» را زیر پیام نشان می‌دهد
    report: dict | None = None
    # اگر در این دور نمودار ساخته شد، spec آن — فرانت کارت نمودار و
    # دکمه دانلود PNG/PDF را زیر پیام نشان می‌دهد (راوند ۶۸)
    chart: dict | None = None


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
    # حل پلاک چسبنده است (راوند ۴۸): پیام آخر، بعد پلاک فعال سشن،
    # بعد شماره رهگیری، بعد آخرین پلاک تاریخچه.
    turn_cache: dict = {}
    plate = tool_select.resolve_plate_from_memory(
        memory, req.message, cache=turn_cache)
    prompt = vehicle_context.system_prompt_for_plate(
        SYSTEM_PROMPT, plate, user_text=req.message)
    messages, included = session_memory.build_context(prompt, memory, req.message)

    before = len(messages)
    result = chat_one_turn(messages, active_plate=memory["active_plate"],
                           turn_cache=turn_cache, resolved_plate=plate)
    session_memory.save_turn(session_id, memory, messages, included,
                             active_plate=result["active_plate"])
    used_tool = any(m.get("role") == "tool" for m in messages[before:])

    # راوند ۴۳ — دکمه سربرگ گزارش حذف شد (به خواست وحید): پیگیری
    # گزارش دیگر spec ذخیره‌شده‌ای را به جواب نمی‌چسباند. «گزارشش کن»
    # یعنی مدل دوباره build_report بزند (COUNT تازه، چند ثانیه) و دکمه
    # زیر همان پیام بیاید — همان قانون پرامپت راوند ۳۵. فقط نگهبان
    # متنی می‌ماند: اگر جواب از دکمه‌ای حرف بزند که نیست، همان جمله
    # با جمله درست عوض می‌شود.
    report = result.get("report")
    reply = result["reply"]
    if report is None and "دکمه" in reply and "دانلود" in reply:
        reply = last_report.rewrite_button_mention(reply)

    return ChatResponse(
        reply=reply,
        session_id=session_id,
        tokens=count_messages_tokens(messages),
        max_tokens=config.MAX_TOKENS,
        used_tool=used_tool,
        pending_confirmation=result["pending_confirmation"],
        pending_work_order_grouping=result.get("pending_work_order_grouping"),
        report=report,
        chart=result.get("chart"),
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
    """وضعیت یک جاب گزارش: preparing/rendering/ready/failed/cancelled + پیشرفت.

    ردیف‌های ساخته‌شده و ثانیه‌های گذشته همین‌جا می‌آید؛ فرانت‌اند هر
    یک ثانیه می‌پرسد تا وقتی ready یا failed شود.
    """
    status = report_jobs.get_job_status(job_id)
    if status is None:
        raise HTTPException(status_code=404,
                            detail="گزارشی با این شناسه نیست.")
    return status


@app.post("/api/reports/jobs/{job_id}/cancel")
def cancel_report_job(job_id: str):
    """ساخت یک جاب گزارش را متوقف کن (راوند ۶۷ — دکمه «توقف»).

    جاب در حال ساخت همان لحظه «cancelled» می‌شود، فایل نیمه‌کاره‌اش
    پاک می‌شود و ورکر در دسته ردیف بعدی کار را رها می‌کند. جاب
    تمام‌شده (ready/failed) دست نمی‌خورد و وضعیت واقعی خودش
    برمی‌گردد؛ ناشناخته → 404.
    """
    status = report_jobs.cancel_job(job_id)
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


class ChartSpec(BaseModel):
    chart_type: str = "bar"
    entity: str
    dimension: str
    measure: str = "count"
    series: str | None = None
    filters: list[ReportFilter] = []
    title: str = ""


def _chart_file(spec: ChartSpec, fmt: str):
    """نمودار را فوری بساز (یک تجمیع + رندر) و فایل دانلود بده.

    نمودار برخلاف گزارش لیستی جاب پس‌زمینه نمی‌خواهد: تجمیع روی
    دیتابیس بزرگ هم یک کوئری گروه‌بندی است و رندرش میلی‌ثانیه‌ای.
    توقف سمت فرانت با unsubscribe درخواست را abort می‌کند (راوند ۶۷).
    """
    try:
        data = chart_report.aggregate(spec.model_dump())
        if fmt == "png":
            payload = chart_report.render_png(spec.model_dump(), data)
            media = "image/png"
        else:
            payload = chart_report.make_chart_pdf(spec.model_dump(), data)
            media = "application/pdf"
    except chart_report.ChartError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    filename = f"نمودار-{data['spec']['title']}-{today_shamsi()}.{fmt}"
    return StreamingResponse(
        io.BytesIO(payload), media_type=media,
        headers={"Content-Disposition":
                 f"attachment; filename=\"chart.{fmt}\"; "
                 f"filename*=UTF-8''{quote(filename)}"})


@app.post("/api/charts/png")
def download_chart_png(spec: ChartSpec):
    """نمودار رنگی PNG — برای نمایش در کارت چت و دانلود (راوند ۶۸)."""
    return _chart_file(spec, "png")


@app.post("/api/charts/pdf")
def download_chart_pdf(spec: ChartSpec):
    """نمودار در PDF تک‌صفحه‌ای با عنوان/تاریخ/فیلترها (راوند ۶۸)."""
    return _chart_file(spec, "pdf")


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


class WorkOrderGroup(BaseModel):
    fault_ids: list[str]
    # تعمیرگاه هر گروه اختیاری است (نام آزاد؛ اگر بود وصل، اگر نبود ساخته می‌شود)
    shop: str = ""
    garage_id: str = ""


class WorkOrderGroupingRequest(BaseModel):
    request_id: str
    groups: list[WorkOrderGroup]
    date: str | None = None
    # جلسه چتی که مودال از آن آمده؛ نتیجه به مکالمه‌اش اضافه می‌شود
    session_id: str | None = None


class WorkOrderGroupingResponse(BaseModel):
    ok: bool
    tracking: str | None = None
    trackings: list[str] = []
    message: str


@app.post("/api/work-order-grouping", response_model=WorkOrderGroupingResponse)
def work_order_grouping(req: WorkOrderGroupingRequest):
    """انتخاب مودال گروه‌بندی را به حکم کارها تبدیل کن (راوند ۵۴).

    به تعداد گروه‌ها حکم کار صادر می‌شود، هر حکم با خرابی‌های خودش؛
    درخواست «در حال انجام» می‌شود تا اتمام همه حکم‌هایش.
    """
    request = store.get_request(req.request_id)
    outcome = create_grouped_work_orders_step(
        req.request_id, [g.model_dump() for g in req.groups], date=req.date)
    if request is not None:
        vehicle_context.refresh_vehicle_context(request["plate"])
    if req.session_id:
        session_memory.append_system_note(
            req.session_id,
            f"[نتیجه گروه‌بندی و صدور حکم کار] {outcome['message']}",
        )
    return WorkOrderGroupingResponse(
        ok=outcome["ok"],
        tracking=outcome["tracking"],
        trackings=outcome.get("trackings") or [],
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


@app.delete("/api/records/{module_key}/{tracking_id}")
def delete_record(module_key: str, tracking_id: str):
    """رکورد را فقط اگر به هیچ‌جا وصل نیست حذف کن (راوند ۵۷).

    قانون وحید: حذف فقط برای رکورد بی‌اتصال؛ حذف آبشاری نداریم. اگر
    وصل بود، جواب ok=false با لیست اتصال‌ها می‌آید (برچسب، تعداد،
    نمونه شماره رهگیری، مسیر و دلیل) تا مودال «قابل حذف نیست» نشان
    بدهد به کجاها وصل است و چرا حذف نمی‌شود.
    """
    _find_module(module_key)
    result = deletion.delete_record(module_key, tracking_id)
    if result["not_found"]:
        raise HTTPException(status_code=404, detail=result["message_fa"])
    return result


# --- تب «فرم‌ها» (راوند ۵۹) ---
# ثبت‌ها از راه فرم، با همان قدم‌های workflow که چت صدا می‌زند؛ پس
# اعتبارسنجی، شماره رهگیری، سلسله‌مراتب و پیام «مرحله بعدی» دقیقاً
# همان چیزی است که چت می‌دهد. فرانت‌اند فقط ورودی‌ها را می‌گیرد و
# جواب قدم را نشان می‌دهد؛ هیچ منطق ثبت تازه‌ای اینجا نیست.


class FormResult(BaseModel):
    ok: bool
    tracking: str | None = None
    message: str
    # فقط وقتی قدم «درخواست تعمیراتی» تاییدیه در انتظار می‌سازد
    needs_confirmation: bool = False
    confirmation_id: str | None = None
    summary: dict | None = None


def _form_result(result: dict) -> FormResult:
    """دیکشنری قدم workflow را به جواب فرم تبدیل کن."""
    summary = result.get("summary")
    if summary is not None and result.get("needs_confirmation"):
        summary = dict(summary)
        ids = summary.get("fault_ids") or (
            [summary["fault_id"]] if summary.get("fault_id") else [])
        # کارت تاییدیه فرانت‌اند لیست خرابی‌ها را می‌خواهد، نه فقط شماره‌ها
        summary["faults"] = [
            {"tracking": f["tracking"], "description": f["description"]}
            for fid in ids
            if (f := store.get_fault(fid)) is not None
        ]
    return FormResult(
        ok=bool(result.get("ok")),
        tracking=result.get("tracking"),
        message=result.get("message", ""),
        needs_confirmation=bool(result.get("needs_confirmation", False)),
        confirmation_id=result.get("confirmation_id"),
        summary=summary,
    )


class EquipmentForm(BaseModel):
    plate: str
    name: str
    kind: str = ""
    unit: str


class EvaluationForm(BaseModel):
    plate: str
    subsystem: str = ""
    # خلاصه اختیاری است (وحید ۲۰۲۶-۱۲-۱۴)؛ خالی یعنی «ارزیابی»
    summary: str = ""
    date: str | None = None


class FaultForm(BaseModel):
    evaluation_id: str
    description: str
    subsystem: str = ""
    severity: str | None = None
    impact: float | None = None


class RepairRequestForm(BaseModel):
    evaluation_id: str
    fault_ids: list[str] | None = None


class RequestActionForm(BaseModel):
    request_id: str
    reason: str = ""


class WorkOrderForm(BaseModel):
    request_id: str
    garage: str = ""
    date: str | None = None


class WorkOrderMechanicForm(BaseModel):
    work_order_id: str
    personnel: str
    hours_normal: float = 0
    hours_overtime: float = 0


class WorkOrderPartForm(BaseModel):
    work_order_id: str
    part_name: str
    quantity: float = 1
    unit_price: float = 0


class WorkOrderCloseForm(BaseModel):
    work_order_id: str
    end_date: str | None = None
    reason: str = ""


class WorkOrderIdForm(BaseModel):
    work_order_id: str


class UnitForm(BaseModel):
    name: str
    code: str = ""


class GarageForm(BaseModel):
    name: str
    city: str = ""
    province: str = ""
    unit: str = ""
    manager_name: str = ""
    manager_phone: str = ""


class PersonnelForm(BaseModel):
    first_name: str
    last_name: str
    national_id: str = ""
    phone: str = ""
    unit: str = ""
    role: str = ""
    specialty: str = ""
    hourly_rate: float = 0
    overtime_rate: float = 0
    start_date: str | None = None


class AssignMechanicForm(BaseModel):
    garage: str
    personnel: str


@app.get("/api/forms/today")
def forms_today():
    """تاریخ امروز شمسی — فرم ارزیابی خالی یعنی همین تاریخ."""
    return {"today": today_shamsi()}


@app.post("/api/forms/equipment", response_model=FormResult)
def forms_equipment(req: EquipmentForm):
    return _form_result(register_equipment_step(
        req.plate, req.name, req.kind, unit=req.unit))


@app.post("/api/forms/evaluation", response_model=FormResult)
def forms_evaluation(req: EvaluationForm):
    return _form_result(register_evaluation_step(
        req.plate, req.subsystem, req.summary, date=req.date))


@app.post("/api/forms/fault", response_model=FormResult)
def forms_fault(req: FaultForm):
    return _form_result(register_fault_step(
        req.evaluation_id, req.description, req.subsystem,
        severity=req.severity, impact=req.impact))


@app.post("/api/forms/repair-request", response_model=FormResult)
def forms_repair_request(req: RepairRequestForm):
    return _form_result(register_repair_request_step(
        req.evaluation_id, fault_ids=req.fault_ids))


@app.post("/api/forms/approve-request", response_model=FormResult)
def forms_approve_request(req: RequestActionForm):
    return _form_result(approve_request_step(req.request_id))


@app.post("/api/forms/reject-request", response_model=FormResult)
def forms_reject_request(req: RequestActionForm):
    return _form_result(reject_request_step(req.request_id, req.reason))


@app.post("/api/forms/work-order", response_model=FormResult)
def forms_work_order(req: WorkOrderForm):
    return _form_result(register_work_order_step(
        req.request_id, req.garage, date=req.date))


@app.post("/api/forms/work-order-mechanic", response_model=FormResult)
def forms_work_order_mechanic(req: WorkOrderMechanicForm):
    return _form_result(add_mechanic_to_work_order_step(
        req.work_order_id, req.personnel,
        req.hours_normal, req.hours_overtime))


@app.post("/api/forms/work-order-part", response_model=FormResult)
def forms_work_order_part(req: WorkOrderPartForm):
    return _form_result(add_part_to_work_order_step(
        req.work_order_id, req.part_name, req.quantity, req.unit_price))


@app.post("/api/forms/complete-work-order", response_model=FormResult)
def forms_complete_work_order(req: WorkOrderCloseForm):
    return _form_result(complete_work_order_step(
        req.work_order_id, req.end_date))


@app.post("/api/forms/cancel-work-order", response_model=FormResult)
def forms_cancel_work_order(req: WorkOrderCloseForm):
    return _form_result(cancel_work_order_step(
        req.work_order_id, req.reason))


@app.post("/api/forms/work-order-cost", response_model=FormResult)
def forms_work_order_cost(req: WorkOrderIdForm):
    return _form_result(work_order_cost_step(req.work_order_id))


@app.post("/api/forms/unit", response_model=FormResult)
def forms_unit(req: UnitForm):
    record = store.get_or_create_unit(req.name, req.code)
    return FormResult(
        ok=True, tracking=record["code"],
        message=f"یگان ثبت شد: {record['name']} | کد: {record['code']}")


@app.post("/api/forms/garage", response_model=FormResult)
def forms_garage(req: GarageForm):
    record = store.add_garage(req.name, req.city, req.province, req.unit,
                              req.manager_name, req.manager_phone)
    return FormResult(
        ok=True, tracking=record["tracking"],
        message=(f"تعمیرگاه ثبت شد. شماره رهگیری: {record['tracking']} | {record['name']}"
                 + (f" | شهر: {req.city}" if req.city else "")
                 + (f" | یگان: {req.unit}" if req.unit else "")))


@app.post("/api/forms/personnel", response_model=FormResult)
def forms_personnel(req: PersonnelForm):
    # قانون وحید (۲۰۲۶-۱۲-۱۴): ثبت پرسنل از هرجا کد ملی اجباری دارد
    # و نام و نام خانوادگی کامل؛ تا دیتای تکراری ساخته نشود. همان
    # کد ملی دوباره یعنی پرونده قبلی به‌روز می‌شود.
    if not req.first_name.strip() or not req.last_name.strip():
        raise HTTPException(
            status_code=400,
            detail="نام و نام خانوادگی پرسنل را کامل وارد کن.")
    national = store.normalize_national_id(req.national_id)
    if national is None:
        raise HTTPException(
            status_code=400,
            detail="کد ملی پرسنل اجباری است و باید ۱۰ رقم باشد.")
    record = store.add_personnel(
        req.first_name, req.last_name, national, req.phone, req.unit,
        req.role, req.specialty, req.hourly_rate, req.overtime_rate,
        req.start_date)
    verb = "به‌روز شد" if record.get("_updated") else "ثبت شد"
    return FormResult(
        ok=True, tracking=record["code"],
        message=(f"پرسنل {verb}. کد پرسنلی: {record['code']} | "
                 f"{record['first_name']} {record['last_name']}"
                 + (f" | تخصص: {record['specialty']}" if record.get("specialty") else "")
                 + (f" | نرخ عادی: {record['hourly_rate']:,.0f}"
                    if record.get("hourly_rate") else "")
                 + (f" | نرخ اضافه‌کاری: {record['overtime_rate']:,.0f}"
                    if record.get("overtime_rate") else "")))


@app.post("/api/forms/assign-mechanic-to-garage", response_model=FormResult)
def forms_assign_mechanic_to_garage(req: AssignMechanicForm):
    return _form_result(assign_mechanic_to_garage_step(
        req.garage, req.personnel))


@app.get("/api/forms/garage-mechanics")
def forms_garage_mechanics(garage: str = ""):
    """تعمیرکاران یک تعمیرگاه برای لیست فرم (راوند ۷۰)."""
    record = None
    text = (garage or "").strip()
    if text.upper().startswith("GRG-"):
        record = store.get_garage(text)
    elif text:
        record = store.get_garage_by_name(text)
    if record is None:
        raise HTTPException(
            status_code=404,
            detail=f"تعمیرگاهی با نام «{garage}» پیدا نشد.")
    mechanics = store.list_garage_mechanics(record["tracking"])
    return {"garage": record["tracking"], "name": record["name"],
            "mechanics": [
                {"code": m["code"],
                 "name": f"{m['first_name']} {m['last_name']}",
                 "specialty": m.get("specialty") or ""}
                for m in mechanics]}


@app.post("/api/forms/remove-mechanic-from-garage", response_model=FormResult)
def forms_remove_mechanic_from_garage(req: AssignMechanicForm):
    return _form_result(remove_mechanic_from_garage_step(
        req.garage, req.personnel))
