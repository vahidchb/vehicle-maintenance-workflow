"""گزارش‌ساز — فیلتر و جستجو روی همه جدول‌ها، بدون اینکه مدل SQL بنویسد.

کاربر معمولا ترکیب می‌خواهد («تجهیزهای یگان اصفهان با آمادگی زیر ۵۰٪»،
«حکم کارهای تعمیرگاه شهید همت با جمع هزینه بالای ۵ میلیون») — نوشتن
JOIN و SQL درست برای مدل ضعیف خطاپذیر است. پس اینجا پنج «نما»ی ثابت هست
(تجهیزها، ارزیابی‌ها، خرابی‌ها، درخواست‌ها، حکم کارها) و مدل فقط می‌گوید:
کدام نما، چه فیلترهایی، چه مرتب‌سازی، چند ردیف.

امنیت: نام نما، نام فیلد و عملگر فقط از فهرست سفید همین فایل می‌آیند
(هیچ رشته‌ای از ورودی کاربر وارد SQL نمی‌شود) و همه مقدارها با
پارامتر «?» فرستاده می‌شوند — تزریق SQL ممکن نیست.
"""

import sqlite3

from . import db, query_log

# راوند ۴۲ — بازبینی مدل (query_optimizer) از مسیر گزارش حذف شد:
# بازنویسی مدل قطعی نبود (یک بار همان گزارش ۰ ردیف داد، یک بار ۶۳٬۴۱۳
# ردیف) و یک بازنویسی بد COUNT را ۲۰ دقیقه هنگ کرد (۲۰۲۶-۱۲-۰۳).
# به‌جاش هر نما دو SQL دارد: «sql» اصلی (مرجع، و برگشت موقع خطا) و
# «sql_fast» دست‌نویس قطعی (CTE به‌جای ساب‌کوئری همبسته به‌ازای هر
# ردیف) — همان SQL برای COUNT و ردیف‌ها. query_optimizer.py در ریپو
# می‌ماند ولی هیچ‌چیز در این مسیر صدایش نمی‌زند؛ هیچ ask() و هیچ
# optimize()ای در مسیر گزارش نیست.
from .dates import normalize_shamsi_date

# ارقام فارسی/عربی به لاتین — همان جدول tool_select است، اینجا تکرار شده
# تا report_builder از tool_select ایمپورت نکند (tool_select از tools
# ایمپورت می‌کند و tools از report_builder — چرخه ایمپورت می‌شود).
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _normalize_digits(text: str) -> str:
    """ارقام فارسی/عربی متن را به لاتین برگردان (مثلا پلاک «۷۸۹» → «789»)."""
    return text.translate(_FA_DIGITS)

# چت هیچ ردیفی نمی‌گیرد (راوند ۳۳): جواب چت فقط یک خط است (نام لیست +
# تعداد واقعی ردیف) و لیست کامل فقط در PDF است. PDF سقف ندارد و همه
# ردیف‌های مطابق را می‌گیرد.
DEFAULT_LIMIT = 50
MAX_LIMIT = 200


class ReportError(ValueError):
    """خطای گزارش‌ساز — پیامش فارسی است و مستقیم به کاربر نشان داده می‌شود."""


# پیشوند خطای build_report در متن چت؛ chat.py از روی آن می‌فهمد گزارش
# ساخته نشده و نباید دکمه دانلود PDF را نشان بدهد.
ERROR_PREFIX = "«گزارش‌ساز» خطا:"


# عملگرها: کلید → (قالب SQL، قالب جمله فارسی).
# نمادهای < و > در متن راست‌به‌چپ «آینه‌ای» می‌شوند و معنا برعکس می‌نماید
# (≥ در پاراگراف فارسی به شکل ≤ دیده می‌شود)؛ پس در جمله نمایشی فقط
# کلمه می‌آید («کمتر از»، «حداقل») و نماد هیچ‌وقت به کاربر نشان داده نمی‌شود.
_OPS = {
    "eq": ("{col} = ?", "{label}: {value}"),
    "ne": ("{col} != ?", "{label} غیر از «{value}»"),
    "lt": ("{col} < ?", "{label} کمتر از {value}"),
    "le": ("{col} <= ?", "{label} حداکثر {value}"),
    "gt": ("{col} > ?", "{label} بیشتر از {value}"),
    "ge": ("{col} >= ?", "{label} حداقل {value}"),
    "contains": ("{col} LIKE '%' || ? || '%' ESCAPE '\\'",
                 "{label} شامل «{value}»"),
    "starts_with": ("{col} LIKE ? || '%' ESCAPE '\\'",
                    "{label} شروع با «{value}»"),
}

# نوع ستون: عدد و تاریخ مقایسه عددی/تاریخی می‌خواهند، متن «شامل» هم می‌پذیرد.
_KIND_NUMBER = ("number", "money", "percent")
_KIND_DATE = ("date",)


def _col(key: str, label: str, kind: str = "text") -> dict:
    return {"key": key, "label": label, "kind": kind}


# --- نماها: هر نما یک SELECT ثابت است؛ ستون‌ها با اسم مستعار بیرون می‌آیند ---
VIEWS = {
    "equipment": {
        "title": "تجهیزها",
        "sql": """
            SELECT e.plate AS plate, e.name AS name, u.name AS unit,
                   ev.readiness AS readiness, ev.status AS status,
                   ev.date AS eval_date,
                   (SELECT COUNT(*) FROM faults f
                     WHERE f.plate = e.plate AND f.status = 'باز') AS open_faults
            FROM equipment e
            LEFT JOIN units u ON u.code = e.unit_code
            LEFT JOIN evaluations ev ON ev.rowid = (
                SELECT MAX(rowid) FROM evaluations WHERE plate = e.plate)
        """,
        # راوند ۴۲ — همان نما با CTE: آخرین ارزیابی هر پلاک و شمارش
        # خرابی‌های باز، هر کدام یک GROUP BY — نه یک ساب‌کوئری همبسته
        # به‌ازای هر ردیف تجهیز. ستون‌ها و ترتیب‌شان عین «sql» است؛
        # تست ردیف‌به‌ردیف (test_round42) یکی‌بودنشان را پین می‌کند.
        "sql_fast": """
            WITH latest_ev AS (
                SELECT plate, MAX(rowid) AS max_rowid
                FROM evaluations
                GROUP BY plate
            ),
            open_f AS (
                SELECT plate, COUNT(*) AS open_faults
                FROM faults
                WHERE status = 'باز'
                GROUP BY plate
            )
            SELECT e.plate AS plate, e.name AS name, u.name AS unit,
                   ev.readiness AS readiness, ev.status AS status,
                   ev.date AS eval_date,
                   COALESCE(of.open_faults, 0) AS open_faults
            FROM equipment e
            LEFT JOIN units u ON u.code = e.unit_code
            LEFT JOIN latest_ev le ON le.plate = e.plate
            LEFT JOIN evaluations ev ON ev.rowid = le.max_rowid
            LEFT JOIN open_f of ON of.plate = e.plate
        """,
        "columns": [
            _col("plate", "پلاک"),
            _col("name", "نام خودرو"),
            _col("unit", "یگان"),
            _col("readiness", "آمادگی ٪", "percent"),
            _col("status", "وضعیت"),
            _col("eval_date", "تاریخ ارزیابی", "date"),
            _col("open_faults", "خرابی باز", "number"),
        ],
    },
    "evaluations": {
        "title": "ارزیابی‌ها",
        "sql": """
            SELECT ev.tracking AS tracking, ev.plate AS plate, e.name AS vehicle,
                   ev.date AS date, ev.subsystem AS subsystem,
                   ev.readiness AS readiness, ev.status AS status,
                   ev.created_by AS created_by,
                   (SELECT COUNT(*) FROM faults f
                     WHERE f.evaluation_id = ev.tracking) AS faults
            FROM evaluations ev
            LEFT JOIN equipment e ON e.plate = ev.plate
        """,
        # راوند ۴۲ — شمارش خرابی‌های هر ارزیابی با یک GROUP BY.
        "sql_fast": """
            WITH fcount AS (
                SELECT evaluation_id, COUNT(*) AS faults
                FROM faults
                GROUP BY evaluation_id
            )
            SELECT ev.tracking AS tracking, ev.plate AS plate, e.name AS vehicle,
                   ev.date AS date, ev.subsystem AS subsystem,
                   ev.readiness AS readiness, ev.status AS status,
                   ev.created_by AS created_by,
                   COALESCE(fc.faults, 0) AS faults
            FROM evaluations ev
            LEFT JOIN equipment e ON e.plate = ev.plate
            LEFT JOIN fcount fc ON fc.evaluation_id = ev.tracking
        """,
        "columns": [
            _col("tracking", "شماره"),
            _col("plate", "پلاک"),
            _col("vehicle", "خودرو"),
            _col("date", "تاریخ", "date"),
            _col("subsystem", "زیرمجموعه"),
            _col("readiness", "آمادگی ٪", "percent"),
            _col("status", "وضعیت"),
            _col("created_by", "ثبت‌کننده"),
            _col("faults", "خرابی‌ها", "number"),
        ],
    },
    "faults": {
        "title": "خرابی‌ها",
        "sql": """
            SELECT f.tracking AS tracking, f.plate AS plate, e.name AS vehicle,
                   f.description AS description, f.subsystem AS subsystem,
                   f.severity AS severity, f.impact AS impact, f.status AS status,
                   ev.date AS eval_date
            FROM faults f
            LEFT JOIN equipment e ON e.plate = f.plate
            LEFT JOIN evaluations ev ON ev.tracking = f.evaluation_id
        """,
        # راوند ۴۲ — این نما ساب‌کوئری همبسته ندارد؛ sql_fast عین sql است.
        "sql_fast": """
            SELECT f.tracking AS tracking, f.plate AS plate, e.name AS vehicle,
                   f.description AS description, f.subsystem AS subsystem,
                   f.severity AS severity, f.impact AS impact, f.status AS status,
                   ev.date AS eval_date
            FROM faults f
            LEFT JOIN equipment e ON e.plate = f.plate
            LEFT JOIN evaluations ev ON ev.tracking = f.evaluation_id
        """,
        "columns": [
            _col("tracking", "شماره"),
            _col("plate", "پلاک"),
            _col("vehicle", "خودرو"),
            _col("description", "شرح خرابی"),
            _col("subsystem", "زیرمجموعه"),
            _col("severity", "دسته"),
            _col("impact", "تاثیر", "number"),
            _col("status", "وضعیت"),
            _col("eval_date", "تاریخ ارزیابی", "date"),
        ],
    },
    "requests": {
        "title": "درخواست‌های تعمیراتی",
        "sql": """
            SELECT r.tracking AS tracking, r.plate AS plate, e.name AS vehicle,
                   r.date AS date, r.created_by AS created_by, r.status AS status,
                   (SELECT GROUP_CONCAT(f.description, '؛ ')
                      FROM request_faults rf
                      JOIN faults f ON f.tracking = rf.fault_id
                     WHERE rf.request_id = r.tracking) AS faults,
                   r.evaluation_id AS evaluation_id
            FROM repair_requests r
            LEFT JOIN equipment e ON e.plate = r.plate
        """,
        # راوند ۴۲ — GROUP_CONCAT خرابی‌های هر درخواست با یک GROUP BY.
        # ترتیب چسبیدن شرح‌ها در GROUP_CONCAT تضمین‌شده نیست (در هر دو
        # کوئری ورودی join همان ترتیب rowid است)؛ تست ردیف‌به‌ردیف
        # قطعه‌های «؛ » را مرتب‌شده مقایسه می‌کند.
        "sql_fast": """
            WITH rf AS (
                SELECT rf.request_id AS request_id,
                       GROUP_CONCAT(f.description, '؛ ') AS faults
                FROM request_faults rf
                JOIN faults f ON f.tracking = rf.fault_id
                GROUP BY rf.request_id
            )
            SELECT r.tracking AS tracking, r.plate AS plate, e.name AS vehicle,
                   r.date AS date, r.created_by AS created_by, r.status AS status,
                   rf.faults AS faults,
                   r.evaluation_id AS evaluation_id
            FROM repair_requests r
            LEFT JOIN equipment e ON e.plate = r.plate
            LEFT JOIN rf ON rf.request_id = r.tracking
        """,
        "columns": [
            _col("tracking", "شماره درخواست"),
            _col("plate", "پلاک"),
            _col("vehicle", "خودرو"),
            _col("date", "تاریخ", "date"),
            _col("created_by", "ثبت‌کننده"),
            _col("status", "وضعیت"),
            _col("faults", "خرابی‌ها"),
            _col("evaluation_id", "ارزیابی"),
        ],
    },
    "work_orders": {
        "title": "حکم کارها",
        "sql": """
            SELECT wo.tracking AS tracking, wo.request_id AS request_id,
                   wo.plate AS plate, e.name AS vehicle, g.name AS garage,
                   wo.date AS date, wo.end_date AS end_date, wo.status AS status,
                   COALESCE((SELECT SUM(quantity * unit_price)
                               FROM work_order_parts
                              WHERE work_order_id = wo.tracking), 0)
                   + COALESCE((SELECT SUM(wom.hours_normal * p.hourly_rate
                                        + wom.hours_overtime * p.overtime_rate)
                                 FROM work_order_mechanics wom
                                 JOIN personnel p ON p.code = wom.personnel_code
                                WHERE wom.work_order_id = wo.tracking), 0)
                     AS total_cost
            FROM work_orders wo
            LEFT JOIN equipment e ON e.plate = wo.plate
            LEFT JOIN garages g ON g.tracking = wo.garage_id
        """,
        # راوند ۴۲ — جمع قطعات و جمع دستمزد مکانیک‌ها، هر کدام یک GROUP BY.
        "sql_fast": """
            WITH parts AS (
                SELECT work_order_id, SUM(quantity * unit_price) AS parts_cost
                FROM work_order_parts
                GROUP BY work_order_id
            ),
            mech AS (
                SELECT wom.work_order_id AS work_order_id,
                       SUM(wom.hours_normal * p.hourly_rate
                           + wom.hours_overtime * p.overtime_rate) AS mech_cost
                FROM work_order_mechanics wom
                JOIN personnel p ON p.code = wom.personnel_code
                GROUP BY wom.work_order_id
            )
            SELECT wo.tracking AS tracking, wo.request_id AS request_id,
                   wo.plate AS plate, e.name AS vehicle, g.name AS garage,
                   wo.date AS date, wo.end_date AS end_date, wo.status AS status,
                   COALESCE(pc.parts_cost, 0) + COALESCE(mc.mech_cost, 0)
                     AS total_cost
            FROM work_orders wo
            LEFT JOIN equipment e ON e.plate = wo.plate
            LEFT JOIN garages g ON g.tracking = wo.garage_id
            LEFT JOIN parts pc ON pc.work_order_id = wo.tracking
            LEFT JOIN mech mc ON mc.work_order_id = wo.tracking
        """,
        "columns": [
            _col("tracking", "شماره حکم کار"),
            _col("request_id", "درخواست"),
            _col("plate", "پلاک"),
            _col("vehicle", "خودرو"),
            _col("garage", "تعمیرگاه"),
            _col("date", "تاریخ صدور", "date"),
            _col("end_date", "تاریخ پایان", "date"),
            _col("status", "وضعیت"),
            _col("total_cost", "جمع هزینه", "money"),
        ],
    },
}


def _view(entity: str) -> dict:
    view = VIEWS.get((entity or "").strip())
    if view is None:
        names = "، ".join(f"{key} ({v['title']})" for key, v in VIEWS.items())
        raise ReportError(f"نمای «{entity}» را نمی‌شناسم. نماها: {names}")
    return view


def _column(view: dict, field: str) -> dict:
    for column in view["columns"]:
        if column["key"] == field:
            return column
    fields = "، ".join(f"{c['key']} ({c['label']})" for c in view["columns"])
    raise ReportError(
        f"فیلد «{field}» در نمای «{view['title']}» نیست. فیلدها: {fields}")


def _escape_like(value: str) -> str:
    """«%» و «_» در مقدار LIKE را خنثی کن تا کاربر نتواند wildcard بفرستد."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _coerce_value(column: dict, op: str, raw) -> object:
    """مقدار فیلتر را به نوع درست ستون برگردان؛ خراب بود خطای فارسی بده."""
    kind = column["kind"]
    if op in ("contains", "starts_with"):
        if kind in _KIND_NUMBER:
            raise ReportError(
                f"روی فیلد عددی «{column['label']}» نمی‌شود «شامل» گذاشت؛ "
                "از =, < یا > استفاده کن.")
        text = str(raw or "").strip()
        return _escape_like(_normalize_digits(text)) if column["key"] == "plate" \
            else _escape_like(text)
    if kind in _KIND_NUMBER:
        try:
            number = float(str(raw).strip().replace(",", "").replace("٬", ""))
        except (TypeError, ValueError):
            raise ReportError(
                f"مقدار «{raw}» برای فیلد عددی «{column['label']}» عدد نیست.")
        return int(number) if number.is_integer() else number
    if kind in _KIND_DATE:
        # تاریخ شمسی «YYYY/MM/DD» — صفرگذاری شده، پس مقایسه متنی درست است.
        date = normalize_shamsi_date(str(raw or "").strip())
        if not date:
            raise ReportError(
                f"تاریخ «{raw}» درست نیست؛ به شکل شمسی «YYYY/MM/DD» بده "
                "(مثلا 1405/09/09).")
        return date
    text = str(raw or "").strip()
    return _normalize_digits(text) if column["key"] == "plate" else text


def normalize_spec(raw: dict | None, cap_limit: bool = True) -> dict:
    """ورودی خام (از ابزار چت یا API) را اعتبارسنجی و یکنواخت کن.

    برمی‌گرداند: {"entity", "filters": [{field, op, value}],
                  "sort_by", "sort_dir", "limit"}
    cap_limit=False یعنی limit سقف ندارد — فقط مسیر PDF از آن استفاده
    می‌کند (PDF همه ردیف‌ها را می‌گیرد و limit را نادیده می‌گیرد).
    limit در چت هیچ کاربردی ندارد — چت هیچ ردیفی نشان نمی‌دهد (راوند ۳۳).
    """
    raw = raw or {}
    view = _view(raw.get("entity"))
    filters = []
    for item in raw.get("filters") or []:
        if not isinstance(item, dict):
            raise ReportError("هر فیلتر باید {field, op, value} باشد.")
        field = str(item.get("field") or "").strip()
        op = str(item.get("op") or "").strip()
        if op not in _OPS:
            raise ReportError(
                f"عملگر «{op}» را نمی‌شناسم. عملگرها: "
                f"{'، '.join(_OPS)}.")
        column = _column(view, field)
        filters.append({
            "field": field,
            "op": op,
            "value": _coerce_value(column, op, item.get("value")),
        })
    sort_by = str(raw.get("sort_by") or "").strip()
    if sort_by:
        _column(view, sort_by)
    sort_dir = str(raw.get("sort_dir") or "asc").strip().lower()
    if sort_dir not in ("asc", "desc"):
        raise ReportError("جهت مرتب‌سازی باید asc یا desc باشد.")
    try:
        limit = int(raw.get("limit") or DEFAULT_LIMIT)
    except (TypeError, ValueError):
        raise ReportError("سقف ردیف (limit) باید عدد باشد.")
    limit = max(1, limit if not cap_limit else min(limit, MAX_LIMIT))
    return {
        "entity": str(raw.get("entity")).strip(),
        "filters": filters,
        "sort_by": sort_by or None,
        "sort_dir": sort_dir,
        "limit": limit,
    }


def view_info(entity: str) -> dict:
    """عنوان و ستون‌های یک نما را بده — بدون اینکه به دیتابیس بزند."""
    view = _view(entity)
    return {
        "title": view["title"],
        "columns": [
            {"key": c["key"], "label": c["label"], "kind": c["kind"]}
            for c in view["columns"]
        ],
    }


def _where_sql(spec: dict) -> tuple[str, list]:
    """بخش WHERE و پارامترهایش را از روی spec بساز (مشترک همه مسیرها)."""
    where, params = [], []
    for f in spec["filters"]:
        template = _OPS[f["op"]][0]
        where.append(template.format(col=f'"{f["field"]}"'))
        params.append(f["value"])
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    return where_sql, params


def _order_sql(spec: dict) -> str:
    """بخش ORDER BY — NULLS LAST: تجهیز بدون ارزیابی همیشه آخر لیست
    می‌آید، نه اول."""
    if not spec["sort_by"]:
        return ""
    return (f'ORDER BY "{spec["sort_by"]}" '
            f"{'ASC' if spec['sort_dir'] == 'asc' else 'DESC'} "
            "NULLS LAST")


def _core_sql(spec: dict, view_sql: str) -> tuple[str, list]:
    """کوئری هسته گزارش: SELECT * روی نما + WHERE — بدون ORDER BY/LIMIT.

    COUNT و ردیف‌ها هر دو از رویش ساخته می‌شوند: COUNT می‌شود
    `SELECT COUNT(*) FROM (core)` و ردیف‌ها می‌شوند `core + ORDER BY`.
    view_sql یا «sql» اصلی است یا «sql_fast» دست‌نویس (راوند ۴۲).
    """
    where_sql, params = _where_sql(spec)
    return f"SELECT * FROM ({view_sql}) {where_sql}", params


def prepare_report_query(spec: dict) -> dict:
    """کوئری هسته آماده برای ورکر پس‌زمینه — قطعی، بدون بازبینی مدل.

    راوند ۴۲: به‌جای بازبینی مدل (راوند ۳۴ — غیرقطعی، یک بار همان
    گزارش ۰ ردیف داد و یک بار ۶۳٬۴۱۳ ردیف، و یک بازنویسی بد COUNT را
    ۲۰ دقیقه هنگ کرد)، SQL دست‌نویس «sql_fast» همان‌جا ساخته می‌شود
    و به ورکر داده می‌شود؛ ورکر هیچ‌وقت بهینه‌ساز را نمی‌بیند (نه
    موقع spawn، نه موقع اولین ردیف) و openai را ایمپورت نمی‌کند.
    اگر ساخت کوئری خطا داد، با کوئری اصلی ادامه می‌دهیم.
    """
    spec = normalize_spec(spec, cap_limit=False)
    try:
        core_sql, params, original_core = _deterministic_core(spec)
    except Exception:
        # دفاع آخر: با کوئری اصلی ادامه بده.
        view = _view(spec["entity"])
        core_sql, params = _core_sql(spec, view["sql"])
        original_core = core_sql
    return {
        "sql": core_sql,
        "params": list(params),
        "original_sql": original_core,
        "optimized": core_sql.strip() != original_core.strip(),
        "order_sql": _order_sql(spec),
    }


def _deterministic_core(spec: dict) -> tuple[str, list, str]:
    """کوئری هسته دست‌نویس + پارامترها + کوئری هسته اصلی.

    راوند ۴۲ — جایگزین _optimized_core (بازبینی مدل): همان spec
    همیشه همان SQL را می‌دهد؛ COUNT چت و ردیف‌های PDF/CSV/Excel
    یک کوئری مشترک دارند، پس عدد چت و فایل نمی‌توانند با هم اختلاف
    داشته باشند. اگر «sql_fast» نبود، همان «sql» برمی‌گردد.
    """
    view = _view(spec["entity"])
    fast_sql, params = _core_sql(spec, view.get("sql_fast") or view["sql"])
    original_core, _ = _core_sql(spec, view["sql"])
    return fast_sql, params, original_core


def _log_execution_fallback(original_core: str, attempted_sql: str,
                            reason: str) -> None:
    """برگشت موقع اجرا (نسخه بهینه خطا داد) را در لاگ کوئری ثبت کن."""
    query_log.record(
        attempted_sql, (), kind="optimization", source="report_builder",
        extra={"original_sql": original_core,
               "optimized_sql": attempted_sql,
               "changed": True,
               "original_plan": None,
               "optimized_plan": None,
               "review_ms": 0.0,
               "fallback": reason},
    )


def _run_count(core_sql: str, params: list, original_core: str) -> int:
    """COUNT روی کوئری هسته؛ اگر SQL دست‌نویس موقع اجرا خطا داد، به
    کوئری اصلی برگرد (راوند ۴۲ — دیگر کش منفیِ بهینه‌ساز نیست)."""
    try:
        with db.connect() as conn:
            return conn.execute(
                f"SELECT COUNT(*) FROM ({core_sql})",
                tuple(params)).fetchone()[0]
    except sqlite3.Error as exc:
        reason = f"خطای اجرا در COUNT: {exc}"
        _log_execution_fallback(original_core, core_sql, reason)
        with db.connect() as conn:
            return conn.execute(
                f"SELECT COUNT(*) FROM ({original_core})",
                tuple(params)).fetchone()[0]


def _fetch_rows(core_sql: str, params: list, order_sql: str) -> list[dict]:
    """همه ردیف‌های یک کوئری هسته را بخوان (با ORDER BY بیرونی)."""
    with db.connect() as conn:
        cursor = conn.execute(f"{core_sql} {order_sql}", tuple(params))
        columns = [d[0] for d in cursor.description] if cursor.description else []
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def count_report_rows(spec: dict) -> int:
    """فقط تعداد ردیف‌های مطابق را بشمار — هیچ ردیفی ساخته نمی‌شود.

    همین است که چت برای خلاصه گزارش صدا می‌زند (راوند ۳۲): یک COUNT
    ارزان به‌جای خواندن ردیف‌ها. کوئری هسته دست‌نویس قطعی است
    (راوند ۴۲) — بدون بازبینی مدل، بدون فراخوانی شبکه.
    """
    spec = normalize_spec(spec)
    core_sql, params, original_core = _deterministic_core(spec)
    return _run_count(core_sql, params, original_core)


def iter_report_rows(spec: dict, chunk_size: int = 500,
                     prepared: dict | None = None):
    """همه ردیف‌های مطابق را دسته‌دسته بده — بدون LIMIT (راوند ۳۲، مسیر PDF).

    prepared (راوند ۳۸): کوئری هسته آماده از prepare_report_query —
    وقتی داده شد، همان SQL دست‌نویس (راوند ۴۲) اجرا می‌شود؛ ورکر
    پس‌زمینه با prepared کار می‌کند و openai را نمی‌بیند. اگر SQL
    دست‌نویس موقع اجرا خطا داد، به کوئری اصلی برمی‌گردیم.

    ردیف‌ها یک‌جا با یک fetchall خوانده می‌شوند و بعد دسته‌دسته داده
    می‌شوند؛ چرا نه کرسرِ باز: db.connect() قفل سراسری RLock را تا وقتی
    اتصال باز است نگه می‌دارد — یک کرسرِ بازِ چنددقیقه‌ای برای PDF بزرگ،
    همه درخواست‌های دیگر بک‌اند (چت، گریدها) را قفل می‌کرد — همان
    خانواده هنگ راند ۲۹. ردیف‌ها (دیکشنری) کم‌حجم‌اند — اندازه‌گیری‌شده:
    ۵٬۰۰۰ ردیف ~۷ مگابایت، یعنی ۶۳ هزار ردیف ~۸۸ مگابایت؛ هزینه واقعی
    حافظه رندر Canvas است که ردیف‌به‌ردیف مستقیم می‌کشد (راوند ۴۲؛
    دیگر Paragraph و TableHolderای در کار نیست) — پیک حافظه کل PDF
    پنج‌هزار ردیفی: ۷۴ مگابایت، در برابر ۱۵۸ مگابایت مسیر قدیمی.
    ترتیب همان sort_by است (NULLS LAST مثل بقیه مسیرها).
    اگر SQL دست‌نویس موقع اجرا خطا داد، به کوئری اصلی برمی‌گردیم.
    """
    spec = normalize_spec(spec, cap_limit=False)
    if prepared is not None:
        core_sql, params = prepared["sql"], list(prepared["params"])
        original_core = prepared["original_sql"]
        order_sql = prepared["order_sql"]
    else:
        core_sql, params, original_core = _deterministic_core(spec)
        order_sql = _order_sql(spec)
    try:
        rows = _fetch_rows(core_sql, params, order_sql)
    except sqlite3.Error as exc:
        reason = f"خطای اجرا در ردیف‌ها: {exc}"
        _log_execution_fallback(original_core, core_sql, reason)
        rows = _fetch_rows(original_core, params, order_sql)
    for start in range(0, len(rows), chunk_size):
        yield rows[start:start + chunk_size]


def _execute_with_fallback(conn, core_sql, original_core, params, order_sql):
    """کوئری هسته را اجرا کن؛ اگر SQL دست‌نویس خطا داد، به اصلی برگرد.

    مثل _fetch_rows ولی برای کرسرِ باز: خطا معمولا موقع execute یا
    اولین fetch می‌آید، پس برگشت فقط همان‌جا معنا دارد — بعد از
    اینکه اولین دسته ردیف بیرون رفت، دیگر نمی‌شود از اول شروع کرد.
    """
    try:
        return conn.execute(f"{core_sql} {order_sql}", tuple(params))
    except sqlite3.Error as exc:
        reason = f"خطای اجرا در ردیف‌ها: {exc}"
        _log_execution_fallback(original_core, core_sql, reason)
        return conn.execute(f"{original_core} {order_sql}", tuple(params))


def iter_report_rows_streaming(spec: dict, chunk_size: int = 1000,
                               prepared: dict | None = None):
    """همه ردیف‌های مطابق را دسته‌دسته بده — با کرسرِ باز، بدون fetchall.

    برخلاف iter_report_rows که همه ردیف‌ها را یک‌جا می‌خواند و بعد
    دسته می‌دهد، اینجا اتصال تا پایان تکرار باز می‌ماند و ردیف‌ها با
    fetchmany می‌آیند؛ حافظه با تعداد ردیف رشد نمی‌کند (فقط یک دسته
    در حافظه است). برای CSV بزرگ (۵۰۰ هزار ردیف ≈ ۷۰۰MB دیکشنری با
    fetchall) همین تفاوت است.

    هشدار — فقط در پروسه ورکر (راوند ۳۶/۳۷): db.connect() قفل سراسری
    RLock را تا وقتی اتصال باز است نگه می‌دارد؛ اگر این ژنراتور در
    پروسه اصلی بک‌اند مصرف شود، چت و گریدها تا پایان استریم قفل
    می‌مانند (همان خانواده هنگ راند ۲۹). مسیر همگام (sync) در api.py
    فقط iter_report_rows را با سقف ۲۰۰۰ ردیف صدا می‌زند؛ بالای آن،
    جاب پس‌زمینه در ورکر جدا استریم می‌کند.

    prepared (راوند ۳۸): کوئری هسته آماده از prepare_report_query —
    وقتی داده شد، همان SQL دست‌نویس (راوند ۴۲) اجرا می‌شود؛ ورکر
    با prepared کار می‌کند و openai را نمی‌بیند.
    """
    spec = normalize_spec(spec, cap_limit=False)
    if prepared is not None:
        core_sql, params = prepared["sql"], list(prepared["params"])
        original_core = prepared["original_sql"]
        order_sql = prepared["order_sql"]
    else:
        core_sql, params, original_core = _deterministic_core(spec)
        order_sql = _order_sql(spec)
    with db.connect() as conn:
        cursor = _execute_with_fallback(
            conn, core_sql, original_core, params, order_sql)
        columns = [d[0] for d in cursor.description] if cursor.description else []
        while True:
            batch = cursor.fetchmany(chunk_size)
            if not batch:
                break
            yield [dict(zip(columns, row)) for row in batch]


def build_report_summary(spec: dict) -> dict:
    """خلاصه گزارش: فقط تعداد واقعی + فیلترها + ستون‌ها — بدون هیچ ردیفی.

    همین است که ابزار build_report در چت برمی‌گرداند (راوند ۳۲): کاربر
    دامنه گزارش را می‌بیند (مثلا ۶۳٬۰۰۰ ردیف) و لیست کامل فقط در PDF است.
    شکل خروجی مثل build_report است، با rows خالی.
    """
    spec = normalize_spec(spec)
    info = view_info(spec["entity"])
    return {
        "ok": True,
        "title": info["title"],
        "columns": info["columns"],
        "rows": [],
        "total": count_report_rows(spec),
        "truncated": False,
        "spec": spec,
        "filters_text": filters_summary(spec),
    }


def filters_summary(spec: dict) -> str:
    """فیلترها را به جمله فارسی برگردان (برای زیرنویس PDF و چت)."""
    view = _view(spec["entity"])
    labels = {c["key"]: c["label"] for c in view["columns"]}
    parts = []
    for f in spec["filters"]:
        value = f["value"]
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        parts.append(_OPS[f["op"]][1].format(
            label=labels[f["field"]], value=value))
    if spec.get("sort_by"):
        direction = "صعودی" if spec["sort_dir"] == "asc" else "نزولی"
        parts.append(f"مرتب‌سازی: {labels[spec['sort_by']]} ({direction})")
    return "؛ ".join(parts) if parts else "بدون فیلتر"


def _format_value(kind: str, value) -> str:
    """مقدار را برای متن چت خوش‌خوان کن (ارقام لاتین، مثل بقیه گزارش‌ها)."""
    if value in ("", None):
        return "—"
    if kind in ("money", "number", "percent"):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        text = f"{number:,.0f}" if number.is_integer() else f"{number:,.2f}"
        return f"{text}٪" if kind == "percent" else text
    return str(value)


def format_report_summary(result: dict) -> str:
    """خلاصه گزارش را به متن فارسی برگردان — فقط یک خط (راوند ۳۳).

    همین یک خط در چت می‌آید: نام لیست + تعداد واقعی ردیف
    (مثلا «تجهیزها — 63,000 ردیف»). هیچ فیلتر، ستون یا ردیفی ندارد —
    لیست کامل فقط در PDF است و دکمه دانلود زیر پیام می‌آید.
    """
    if not result.get("ok"):
        return result.get("message", "گزارش اجرا نشد.")
    return (f"{result['title']} — "
            f"{_format_value('number', result['total'])} ردیف")
