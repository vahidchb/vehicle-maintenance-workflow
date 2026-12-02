"""بازبینی و بهینه‌سازی کوئری گزارش با مدل، پیش از اجرا (راوند ۳۴).

ایده وحید: «کویری ها رو قبل از اجرا تو دیتابیس بره خوده مدل بررسی
کنه و کاملا بهینه کنه بدونه اینکه به بیزینس و خواسته طرف دستی ببره»
— یعنی قبل از اینکه SQL گزارش‌ساز روی دیتابیس اجرا شود، خود مدل
آن را می‌خواند و نسخه بهینه‌شده‌اش را می‌دهد؛ بدون اینکه فیلتر، ستون
یا مرتب‌سازی (یعنی بیزینس و خواسته کاربر) ذره‌ای عوض شود.

فقط مسیر گزارش (build_report — یعنی نماهای report_builder که چت و
PDF هر دو از آن می‌گذرند) بازبینی می‌شود؛ نه run_sql (آنجا مدل خودش
SQL را نوشته)، نه lookupهای ایندکس‌دار کوچک (get_vehicle و record_detail
و جستجوها — آن‌ها همین حالا سریع‌اند و بازبینی‌شان فقط یک فراخوانی
مدل اضافه است). گزارش‌های آماده reports.py هم بازبینی نمی‌شوند —
SQLشان دستی و از پیش تیون‌شده است؛ لیست‌های بی‌قیدشان هم در راوند ۳۳
به build_report سپرده می‌شوند، پس همان‌جا بازبینی می‌شوند.

جریان (در report_builder._optimized_core):
1. نقشه اجرای کوئری اصلی (EXPLAIN QUERY PLAN) گرفته می‌شود.
2. یک فراخوانی مدل (ask_text — بدون ابزار) با کوئری + ستون‌های خروجی
   + ایندکس‌های موجود + نقشه اجرا، با دستور سخت: همان ردیف‌ها با همان
   ستون‌ها؛ فقط JOIN/ساب‌کوئری/CTE را عوض کن؛ فقط جدول‌های همین کوئری؛
   فقط ایندکس‌های موجود؛ خروجی فقط SQL، بدون ORDER BY و LIMIT؛ اگر
   بهینه است همان را برگردان.
3. خروجی اعتبارسنجی می‌شود: گارد موجود reports._validate_sql
   (فقط SELECT/WITH، بدون کلمه تغییردهنده) + جدول‌ها زیرمجموعه جدول‌های
   کوئری اصلی + تعداد «?» همان + نداشتن ORDER BY/LIMIT + ستون‌های خروجی
   با LIMIT 0 یکی‌اند. هر خطا → برگشت به کوئری اصلی و ثبت دلیل.
4. نقشه اجرای نسخه بهینه هم گرفته می‌شود؛ هر دو SQL و هر دو نقشه و
   زمان‌ها در query_log ثبت می‌شوند (kind="optimization") تا وحید
   در کنسول بک‌اند و GET /api/debug/queries ببیندشان.

هزینه: یک فراخوانی مدل اضافه (~۳–۴ ثانیه، ~۲–۳ هزار توکن) برای هر
کوئریِ گزارشِ متفاوت. کوئری نماها ثابت‌اند، پس نتیجه بازبینی برای
هر متن کوئری کش می‌شود (یک بار در هر پروسه) — گزارش تکراری با همان
فیلترها دوباره مدل را صدا نمی‌زند. اگر فراخوانی مدل خطا داد (کلید
نیست، شبکه، ۴۰۴)، بی‌صدا به کوئری اصلی برمی‌گردیم — بازبینی هیچ‌وقت
گزارش را خراب نمی‌کند. با QUERY_REVIEW=off در .env خاموش می‌شود.

محدودیت صادقانه: هم‌ارزی ردیف‌ها با دستور + گارد + چک ستون‌ها و
برگشت در خطای اجرا تضمین می‌شود، ولی اثبات ریاضی نیست — یک بازنویسی
اشتباهِ قابل‌اجرا می‌تواند ردیف‌های اشتباه بدهد. برای همین هر دو SQL
در لاگ می‌مانند تا مقایسه شوند؛ و تست‌ها روی داده seedشده ثابت
می‌کنند بازنویسیِ مرجع (GROUP BY برای آخرین ارزیابی) دقیقاً همان
ردیف‌ها را به همان ترتیب می‌دهد.
"""

import re
import time

from . import config, db, query_log, reports
from .llm import ask_text

# شمارنده فراخوانی‌های واقعی مدل — برای تست (g): بازبینی فقط برای
# کوئری گزارش اجرا می‌شود، نه برای lookupهای ایندکس‌دار.
review_calls = 0

# کش نتیجه بازبینی برای هر متن کوئری (یک بار در هر پروسه).
_cache: dict[str, dict] = {}


REVIEW_SYSTEM = """تو یک بهینه‌ساز کوئری SQLite هستی. یک کوئری SELECT می‌گیری و نسخه بهینه‌شده همان کوئری را برمی‌گردانی.

قوانین سخت — هیچ‌کدام را نشکن:
1. نتیجه باید دقیقاً همان ردیف‌ها با همان ستون‌ها (نام و ترتیب ستون‌ها) باشد — فیلتر (WHERE)، ستون‌ها و شرط‌ها را عوض نکن، حذف نکن، اضافه نکن. این‌ها بیزینس و خواسته کاربرند و دست نمی‌خورند.
2. فقط می‌توانی ترتیب JOIN، شکل ساب‌کوئری (GROUP BY / EXISTS / CTE / window function) و جای فیلتر را عوض کنی تا دیتابیس به‌جای اسکن کامل، از ایندکس استفاده کند.
3. فقط از جدول‌هایی استفاده کن که در کوئری اصلی هستند؛ جدول تازه اضافه نکن.
4. فقط از ایندکس‌های موجود (فهرست پایین) استفاده کن؛ ایندکس تازه نساز، PRAGMA نده، ANALYZE نکن.
5. جای «?» ها را دقیقاً همان‌طور نگه دار — همان تعداد، همان ترتیب؛ مقدارها را داخل کوئری ننویس.
6. خروجی فقط SQL باشد — بدون توضیح، بدون مارک‌داون، بدون ORDER BY و بدون LIMIT.
7. اگر کوئری همین حالا بهینه است، همان را عیناً برگردان."""

REVIEW_USER_TEMPLATE = """کوئری:
{sql}

ستون‌های خروجی (نام و ترتیب، باید همان بمانند):
{columns}

ایندکس‌های موجود:
{indexes}

نقشه اجرای فعلی (EXPLAIN QUERY PLAN — SCAN یعنی اسکن کامل جدول، SEARCH یعنی استفاده از ایندکس):
{plan}

فقط کوئری بهینه‌شده را برگردان."""


def _strip_fences(text: str) -> str:
    """فنس مارک‌داون (```sql) دور جواب مدل را بردار."""
    text = (text or "").strip()
    match = re.match(r"(?s)```(?:sql)?\s*(.*?)\s*```$", text)
    if match:
        text = match.group(1).strip()
    return text


def _tables_in(sql: str) -> set[str]:
    """نام جدول‌های یک SQL — از روی FROM و JOIN (نام CTEها کنار گذاشته
    می‌شوند؛ آن‌ها جدول واقعی نیستند)."""
    stripped = reports._strip_literals(sql)
    ctes = set(re.findall(r"(?i)\bWITH\b\s+\"?(\w+)\"?\s+AS\b", stripped))
    ctes.update(re.findall(r"(?i),\s*\"?(\w+)\"?\s+AS\s*\(", stripped))
    tables = set(re.findall(r"(?i)\b(?:FROM|JOIN)\s+\"?(\w+)\"?", stripped))
    return {t.lower() for t in tables if t.lower() not in {c.lower() for c in ctes}}


def _count_placeholders(sql: str) -> int:
    """تعداد «?» بیرون از رشته‌ها."""
    return reports._strip_literals(sql).count("?")


def _output_columns(sql: str, params=()) -> list[str] | None:
    """نام ستون‌های خروجی یک SELECT — با LIMIT 0 (بدون اسکن داده)."""
    with db.connect() as conn:
        cursor = conn.execute(f"SELECT * FROM ({sql}) LIMIT 0",
                              tuple(params))
        return [d[0] for d in cursor.description] if cursor.description else []


def _validate_optimized(original_sql: str, original_columns: list[str],
                        candidate: str, params=()) -> tuple[str | None, str | None]:
    """نسخه بهینه را چک کن؛ برمی‌گرداند (sql تمیز، دلیل برگشت).

    sql تمیز None یعنی رد شد و دلیل در مقدار دوم است؛ قبول شد، دلیل
    None است. ترتیب چک‌ها از ارزان به گران است (اول متن، بعد اجرا
    با LIMIT 0).
    """
    if not candidate:
        return None, "مدل چیزی برنگرداند"
    clean, error = reports._validate_sql(candidate)
    if error is not None:
        return None, f"گارد SQL رد کرد: {error}"
    stripped = reports._strip_literals(clean)
    if re.search(r"(?i)\b(ORDER\s+BY|LIMIT)\b", stripped):
        return None, "ORDER BY یا LIMIT در نسخه بهینه مجاز نیست"
    if _count_placeholders(clean) != _count_placeholders(original_sql):
        return None, "تعداد «?» عوض شده است"
    original_tables = _tables_in(original_sql)
    new_tables = _tables_in(clean) - original_tables
    if new_tables:
        return None, f"جدول تازه اضافه شده: {', '.join(sorted(new_tables))}"
    try:
        candidate_columns = _output_columns(clean, params)
    except Exception as exc:
        return None, f"ستون‌های خروجی خوانده نشد: {exc}"
    if candidate_columns != list(original_columns):
        return None, (f"ستون‌های خروجی عوض شده‌اند: {candidate_columns} "
                      f"در برابر {list(original_columns)}")
    return clean, None


def _log_optimization(core_sql: str, result: dict) -> None:
    """بازبینی (یا برگشت/خاموش‌بودن آن) را در لاگ کوئری ثبت کن."""
    query_log.record(
        core_sql, (), kind="optimization",
        source="optimize",
        extra={
            "original_sql": core_sql,
            "optimized_sql": result["sql"],
            "changed": result["changed"],
            "original_plan": result["original_plan"],
            "optimized_plan": result["optimized_plan"],
            "review_ms": result["review_ms"],
            "fallback": result["fallback"],
        },
    )


def optimize(core_sql: str, columns: list[str], params=(),
             ask_fn=None) -> dict:
    """یک کوئری گزارش (view+where، بدون ORDER BY/LIMIT) را با مدل
    بازبینی کن و نسخه نهایی برای اجرا را برگردان.

    برمی‌گرداند: {"sql": کوئری نهایی، "changed": bool،
    "original_plan": [...], "optimized_plan": [...],
    "review_ms": float، "fallback": None یا دلیل}.
    نتیجه برای هر متن کوئری کش می‌شود (یک بار در هر پروسه).
    ask_fn برای تست تزریق می‌شود (پیش‌فرض llm.ask_text).
    """
    global review_calls
    if core_sql in _cache:
        return _cache[core_sql]
    original_plan = reports.explain_query_plan(core_sql, tuple(params))
    result: dict = {
        "sql": core_sql,
        "changed": False,
        "original_plan": original_plan,
        "optimized_plan": original_plan,
        "review_ms": 0.0,
        "fallback": None,
    }
    if config.QUERY_REVIEW.strip().lower() != "on":
        result["fallback"] = "بازبینی خاموش است (QUERY_REVIEW=off)"
        _log_optimization(core_sql, result)
        _cache[core_sql] = result
        return result
    ask = ask_fn or ask_text
    user_text = REVIEW_USER_TEMPLATE.format(
        sql=core_sql,
        columns=", ".join(columns),
        indexes=db.INDEXES.strip(),
        plan="\n".join(original_plan or ["(نقشه‌ای نیست)"]),
    )
    started = time.monotonic()
    try:
        review_calls += 1
        raw = ask([{"role": "system", "content": REVIEW_SYSTEM},
                   {"role": "user", "content": user_text}])
        result["review_ms"] = round(time.monotonic() - started, 2)
        candidate = _strip_fences(raw)
        clean, problem = _validate_optimized(core_sql, columns, candidate,
                                             tuple(params))
        if problem is not None:
            result["fallback"] = problem
        else:
            optimized_plan = reports.explain_query_plan(clean, tuple(params))
            result["sql"] = clean
            result["changed"] = clean.strip() != core_sql.strip()
            result["optimized_plan"] = optimized_plan
    except Exception as exc:
        result["review_ms"] = round(time.monotonic() - started, 2)
        result["fallback"] = f"فراخوانی مدل خطا داد: {exc}"
    _log_optimization(core_sql, result)
    _cache[core_sql] = result
    return result


def mark_failed(core_sql: str, reason: str) -> None:
    """یک کوئری بهینه را که موقع اجرا خطا داده، از کش بیرون کن و
    نسخه اصلی را به‌جایش بنشان — تا فراخوانی بعدی دوباره همان SQL
    خراب را امتحان نکند (کش منفی)."""
    if core_sql in _cache:
        info = dict(_cache[core_sql])
        info["sql"] = core_sql
        info["changed"] = False
        info["fallback"] = reason
        _cache[core_sql] = info


def clear_cache() -> None:
    """کش بازبینی و شمارنده را پاک کن (برای تست)."""
    global review_calls
    _cache.clear()
    review_calls = 0
