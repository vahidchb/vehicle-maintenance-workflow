"""گزارش‌گیری از دیتابیس — SQL همین‌جا زندگی می‌کند، نه در tools.py.

دو راه برای گزارش هست:
1) گزارش‌های آماده (REPORTS): کوئری‌های از پیش تیون‌شده — فقط ستون‌های
   لازم (نه SELECT *)، جوین روی ستون‌های ایندکس‌دار، و سقف ردیف.
   همیشه اول این‌ها را امتحان کن.
2) کوئری آزاد (run_sql): وقتی هیچ گزارش آماده‌ای جواب نمی‌دهد، مدل یک
   SELECT می‌نویسد؛ با گاردریل اجرا می‌شود (فقط خواندنی، سقف ۵۰ ردیف،
   تایم‌اوت ۵ ثانیه) تا یک کوئری بد نتواند سیستم را قفل کند.

نکته مهم: داده‌ها هیچ‌وقت کامل وارد context مدل نمی‌شوند؛ فقط «نتیجه»
گزارش (چند ردیف) برمی‌گردد. دیتابیس حافظه است، مدل فقط سؤال می‌پرسد.
"""
import re
import sqlite3
import time
from urllib.parse import quote

from . import db, query_log

# سقف ردیف هر گزارش — برای اینکه جواب گزارش، context را پر نکند.
MAX_ROWS = 50

# تایم‌اوت کوئری آزاد (ثانیه).
SQL_TIMEOUT_SECONDS = 5

# کلمه‌هایی که در کوئری آزاد ممنوع‌اند (فقط خواندن مجاز است).
_FORBIDDEN_WORDS = (
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "REPLACE",
    "TRUNCATE", "VACUUM", "PRAGMA", "ATTACH", "DETACH", "REINDEX", "ANALYZE",
)


# --- اجرای کوئری و شکل یکنواخت نتیجه ---
def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    """یک SELECT اجرا کن و ردیف‌ها را به‌صورت دیکشنری برگردان."""
    cursor = conn.execute(sql, params)
    columns = [d[0] for d in cursor.description] if cursor.description else []
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _result(title: str, rows: list[dict], total: int, truncated: bool,
            summary_when_truncated: bool = False) -> dict:
    """نتیجه یک گزارش، با شکل یکنواخت برای همه گزارش‌ها.

    summary_when_truncated: اگر True و نتیجه بریده شد (total بیشتر از
    سقف)، format_result به‌جای ۵۰ ردیف اولِ یک مجموعه بزرگ، فقط خلاصه
    می‌دهد (راوند ۳۲). فقط برای لیست‌های بی‌قیدِ بزرگ درست است
    (خرابی همه خودروها، آمادگی همه تجهیزها) — لیست‌های محدود به یک
    پلاک یا یک حکم کار، جواب مستقیم‌اند و ردیف‌هایشان می‌ماند.
    """
    return {
        "ok": True,
        "title": title,
        "columns": list(rows[0].keys()) if rows else [],
        "rows": rows,
        "total": total,
        "truncated": truncated,
        "summary_when_truncated": summary_when_truncated,
    }


def _error(message: str) -> dict:
    """نتیجه خطا، با همان شکل یکنواخت."""
    return {"ok": False, "title": "", "columns": [], "rows": [],
            "total": 0, "truncated": False, "message": message}


def _cap(rows: list[dict], total: int) -> tuple[list[dict], bool]:
    """ردیف‌ها را به سقف برسان؛ بگو چیزی جا ماند یا نه."""
    if len(rows) > MAX_ROWS:
        return rows[:MAX_ROWS], True
    return rows, total > len(rows)


# --- گزارش‌های آماده (هر کدام یک کوئری تیون‌شده) ---
def _pending_approvals(conn, params: dict) -> dict:
    """درخواست‌های در انتظار تایید، با خرابی‌های هر کدام (چندخرابی)."""
    rows = _rows(conn, """
        SELECT r.tracking AS tracking,
               COALESCE(e.plate, o.plate, oe.plate, '') AS plate,
               r.description AS description,
               GROUP_CONCAT(f.description, '؛ ') AS fault
        FROM repair_requests r
        LEFT JOIN evaluations ev ON ev.tracking = r.evaluation_id
        LEFT JOIN equipment e ON e.tracking = ev.equipment_id
        LEFT JOIN legacy_plate_orphans o
          ON o.table_name = 'repair_requests' AND o.tracking = r.tracking
        LEFT JOIN legacy_plate_orphans oe
          ON oe.table_name = 'evaluations' AND oe.tracking = r.evaluation_id
        LEFT JOIN request_faults rf ON rf.request_id = r.tracking
        LEFT JOIN faults f ON f.tracking = rf.fault_id
        WHERE r.status = 'در انتظار تایید'
        GROUP BY r.tracking, COALESCE(e.plate, o.plate, oe.plate, ''), r.description
        ORDER BY r.rowid
        LIMIT 51
    """)
    total = conn.execute(
        "SELECT COUNT(*) FROM repair_requests WHERE status = 'در انتظار تایید'"
    ).fetchone()[0]
    rows, truncated = _cap(rows, total)
    return _result("درخواست‌های در انتظار تایید", rows, total, truncated)


def _faults_by_vehicle(conn, params: dict) -> dict:
    """خرابی‌ها با وضعیت درخواست و حکم کارشان؛ plate اختیاری است.

    خرابی‌ها از دو راه به درخواست وصل می‌شوند: جدول واسط request_faults
    (جدید، چندخرابی) یا ستون fault_id تکی درخواست (داده‌های قدیمی).
    """
    plate = (params.get("plate") or "").strip()
    # پلاک دم در به تجهیز resolve می‌شود (راوند ۵۱)؛ پلاک بی‌تجهیز
    # ردیف‌های یتیم قدیمی را با پلاک آرشیوشده می‌گیرد.
    vehicle = conn.execute(
        "SELECT tracking FROM equipment WHERE plate = ?",
        (plate,)).fetchone() if plate else None
    if vehicle is not None:
        where = "WHERE ev.equipment_id = ?"
        args = (vehicle["tracking"],)
    elif plate:
        where = "WHERE o.plate = ? OR oe.plate = ?"
        args = (plate, plate)
    else:
        where, args = "", ()
    rows = _rows(conn, f"""
        SELECT f.tracking AS tracking,
               COALESCE(e.plate, o.plate, oe.plate, '') AS plate,
               f.description AS description, f.subsystem AS subsystem,
               f.status AS fault_status,
               r.tracking AS request_id, r.status AS request_status,
               w.tracking AS work_order_id
        FROM faults f
        LEFT JOIN evaluations ev ON ev.tracking = f.evaluation_id
        LEFT JOIN equipment e ON e.tracking = ev.equipment_id
        LEFT JOIN legacy_plate_orphans o
          ON o.table_name = 'faults' AND o.tracking = f.tracking
        LEFT JOIN legacy_plate_orphans oe
          ON oe.table_name = 'evaluations' AND oe.tracking = f.evaluation_id
        LEFT JOIN request_faults rf ON rf.fault_id = f.tracking
        LEFT JOIN repair_requests r
          ON r.tracking = rf.request_id OR r.fault_id = f.tracking
        LEFT JOIN work_orders w ON w.request_id = r.tracking
        {where}
        ORDER BY COALESCE(e.plate, o.plate, oe.plate, ''), f.rowid
        LIMIT 51
    """, args)
    total = conn.execute(
        "SELECT COUNT(*) FROM faults f"
        " LEFT JOIN evaluations ev ON ev.tracking = f.evaluation_id"
        " LEFT JOIN legacy_plate_orphans o"
        "  ON o.table_name = 'faults' AND o.tracking = f.tracking"
        " LEFT JOIN legacy_plate_orphans oe"
        "  ON oe.table_name = 'evaluations'"
        f" AND oe.tracking = f.evaluation_id {where}", args
    ).fetchone()[0]
    rows, truncated = _cap(rows, total)
    title = "خرابی‌ها با وضعیت درخواست و حکم کار"
    if plate:
        title += f" — پلاک {plate}"
    # بدون پلاک، این لیستِ همه خرابی‌هاست (میلیون‌ها ردیف) — ۵۰ ردیف اول
    # نمونه بی‌معناست؛ بریده شد فقط خلاصه بده (راوند ۳۲). با پلاک، جواب
    # مستقیم یک خودروست و ردیف‌ها می‌مانند.
    return _result(title, rows, total, truncated,
                   summary_when_truncated=not plate)


def _faults_by_subsystem(conn, params: dict) -> dict:
    """تعداد خرابی هر زیرمجموعه (موتور، چرخ و...)."""
    rows = _rows(conn, """
        SELECT subsystem, COUNT(*) AS count
        FROM faults
        GROUP BY subsystem
        ORDER BY count DESC, subsystem
        LIMIT 51
    """)
    rows, truncated = _cap(rows, len(rows))
    return _result("تعداد خرابی هر زیرمجموعه", rows, len(rows), truncated)


def _work_orders_by_shop(conn, params: dict) -> dict:
    """تعداد حکم کار هر تعمیرگاه (نام تعمیرگاه از جدول garages؛
    اگر نبود، متن قدیمی shop)."""
    rows = _rows(conn, """
        SELECT COALESCE(g.name, w.shop) AS shop, COUNT(*) AS count
        FROM work_orders w
        LEFT JOIN garages g ON g.tracking = w.garage_id
        GROUP BY shop
        ORDER BY count DESC, shop
        LIMIT 51
    """)
    rows, truncated = _cap(rows, len(rows))
    return _result("تعداد حکم کار هر تعمیرگاه", rows, len(rows), truncated)


def _vehicle_history(conn, params: dict) -> dict:
    """سابقه کامل یک خودرو: تجهیز، بازدیدها، ارزیابی‌ها، خرابی‌ها،
    درخواست‌ها و حکم کارها — هر کدام یک کوئری کوچک روی equipment_id."""
    plate = (params.get("plate") or "").strip()
    if not plate:
        return _error("برای گزارش سابقه خودرو، پلاک لازم است.")
    vehicle = conn.execute(
        "SELECT e.tracking, e.plate, e.name, e.kind, u.name AS unit_name "
        "FROM equipment e LEFT JOIN units u ON u.code = e.unit_code "
        "WHERE e.plate = ?",
        (plate,),
    ).fetchone()
    if vehicle is None:
        return _error(f"خودرویی با پلاک «{plate}» پیدا نشد.")

    rows: list[dict] = [{
        "section": "تجهیز",
        "detail": f"{vehicle['name']} — پلاک {vehicle['plate']} ({vehicle['tracking']}) · یگان {vehicle['unit_name'] or 'ثبت نشده'}",
    }]
    total = 1
    truncated = False
    sections = [
        ("بازدید", "SELECT tracking, subsystem, note FROM inspections "
         "WHERE equipment_id = ? ORDER BY rowid LIMIT 51",
         lambda r: f"{r['tracking']} | {r['subsystem']} | {r['note'] or '—'}"),
        ("ارزیابی", "SELECT tracking, subsystem, note, date, summary, readiness, status FROM evaluations "
         "WHERE equipment_id = ? ORDER BY rowid LIMIT 51",
         lambda r: f"{r['tracking']} | {r['subsystem'] or '—'} | {r['date'] or '—'} | {r['summary']} | آمادگی {r['readiness']}٪ · {r['status']}"),
        ("خرابی", "SELECT f.tracking AS tracking, f.description AS description,"
         " f.subsystem AS subsystem, f.status AS status,"
         " f.severity AS severity, f.impact AS impact FROM faults f"
         " JOIN evaluations ev ON ev.tracking = f.evaluation_id"
         " WHERE ev.equipment_id = ? ORDER BY f.rowid LIMIT 51",
         lambda r: f"{r['tracking']} | {r['description']} ({r['subsystem'] or '—'}) | {r['status']} | {r['severity']} (−{r['impact']}٪)"),
        ("درخواست", "SELECT r.tracking AS tracking,"
         " r.description AS description, r.status AS status,"
         " r.date AS date FROM repair_requests r"
         " JOIN evaluations ev ON ev.tracking = r.evaluation_id"
         " WHERE ev.equipment_id = ? ORDER BY r.rowid LIMIT 51",
         lambda r: f"{r['tracking']} | {r['description']} | {r['status']} | {r['date'] or '—'}"),
        ("حکم کار", "SELECT w.tracking AS tracking, COALESCE(g.name, w.shop) AS shop, "
         "w.date AS date, w.status AS status FROM work_orders w "
         "LEFT JOIN garages g ON g.tracking = w.garage_id "
         "JOIN repair_requests r ON r.tracking = w.request_id "
         "JOIN evaluations ev ON ev.tracking = r.evaluation_id "
         "WHERE ev.equipment_id = ? ORDER BY w.rowid LIMIT 51",
         lambda r: f"{r['tracking']} | {r['shop']} | {r['date'] or '—'} | {r['status']}"),
    ]
    for section, sql, fmt in sections:
        items = _rows(conn, sql, (vehicle["tracking"],))
        total += len(items)
        if len(items) > MAX_ROWS:
            items = items[:MAX_ROWS]
            truncated = True
        for item in items:
            rows.append({"section": section, "detail": fmt(item)})
    return _result(f"سابقه کامل خودروی پلاک {plate}", rows, total, truncated)


def _equipment_readiness(conn, params: dict) -> dict:
    """آمادگی فعلی هر تجهیز: درصد و وضعیت آخرین ارزیابی هر خودرو.

    برای نمودار آمادگی (gauge و روند) — هر ردیف یک خودرو است با
    آمادگی فعلی‌اش، وضعیتش و تعداد خرابی‌های بازش.

    total قبلاً len(rows) بود — یعنی روی دیتابیس بزرگ همیشه ۵۰ نشان
    می‌داد (راوند ۳۲: COUNT واقعی). لیست همه تجهیزها بی‌قید است، پس
    بریده شد فقط خلاصه می‌دهد؛ لیست کامل از گزارش‌ساز می‌آید.
    """
    rows = _rows(conn,
        "SELECT e.plate AS plate, e.name AS name, u.name AS unit_name,"
        " ev.readiness AS readiness, ev.status AS status,"
        " (SELECT COUNT(*) FROM faults f"
        "  JOIN evaluations fev ON fev.tracking = f.evaluation_id"
        "  WHERE fev.equipment_id = e.tracking"
        "  AND f.status = 'باز') AS open_faults"
        " FROM equipment e"
        " LEFT JOIN units u ON u.code = e.unit_code"
        " LEFT JOIN evaluations ev ON ev.rowid = (SELECT MAX(rowid)"
        "  FROM evaluations WHERE equipment_id = e.tracking)"
        " ORDER BY e.rowid LIMIT 51")
    total = conn.execute("SELECT COUNT(*) FROM equipment").fetchone()[0]
    rows, truncated = _cap(rows, total)
    return _result("آمادگی فعلی تجهیزات", rows, total, truncated,
                   summary_when_truncated=True)


def _work_order_cost(conn, params: dict) -> dict:
    """هزینه یک حکم کار: خط‌های قطعه و دستمزد + مجموع.

    محاسبه در store.work_order_cost است (قطعات + ساعت×نرخ)؛ اینجا
    فقط به شکل ردیف‌های گزارش درمی‌آید.
    """
    from . import store

    work_order_id = (params.get("work_order") or "").strip().upper()
    if not work_order_id:
        return _error("برای گزارش هزینه حکم کار، شماره رهگیری حکم کار (work_order) لازم است.")
    order = store.get_work_order(work_order_id)
    if order is None:
        return _error(f"حکم کاری با شماره «{work_order_id}» پیدا نشد.")
    cost = store.work_order_cost(work_order_id)
    rows: list[dict] = []
    for part in cost["parts"]:
        rows.append({
            "شناسه": f"PART-{part['id']}",
            "نوع": "قطعه",
            "شرح": part["part_name"],
            "مقدار": f"{part['quantity']:g} × {part['unit_price']:,.0f}",
            "هزینه": part["quantity"] * part["unit_price"],
        })
    for mechanic in cost["mechanics"]:
        name = f"{mechanic.get('first_name') or ''} {mechanic.get('last_name') or ''}".strip()
        rows.append({
            "شناسه": mechanic["personnel_code"],
            "نوع": "دستمزد",
            "شرح": name or mechanic["personnel_code"],
            "مقدار": f"{mechanic['hours_normal']:g} ساعت عادی + {mechanic['hours_overtime']:g} اضافه‌کاری",
            "هزینه": mechanic["cost"],
        })
    rows.append({"شناسه": "", "نوع": "مجموع", "شرح": "قطعات + دستمزد", "مقدار": "", "هزینه": cost["total"]})
    return _result(f"هزینه حکم کار {work_order_id}", rows, len(rows), False)


# نام گزارش → (عنوان، تابع، توضیح یک‌خطی برای مدل)
REPORTS = {
    "pending_approvals": (
        "درخواست‌های در انتظار تایید", _pending_approvals,
        "لیست و تعداد درخواست‌های تعمیراتی که هنوز تایید نشده‌اند",
    ),
    "faults_by_vehicle": (
        "خرابی‌ها با وضعیت درخواست و حکم کار", _faults_by_vehicle,
        "خرابی هر خودرو با شماره درخواست و حکم کارش (plate اختیاری است)",
    ),
    "faults_by_subsystem": (
        "تعداد خرابی هر زیرمجموعه", _faults_by_subsystem,
        "مثلا موتور چند خرابی داشته و چرخ چند تا",
    ),
    "work_orders_by_shop": (
        "تعداد حکم کار هر تعمیرگاه", _work_orders_by_shop,
        "هر تعمیرگاه چند حکم کار گرفته است",
    ),
    "vehicle_history": (
        "سابقه کامل یک خودرو", _vehicle_history,
        "همه بازدیدها، ارزیابی‌ها، خرابی‌ها، درخواست‌ها و حکم کارهای یک پلاک (plate لازم است)",
    ),
    "work_order_cost": (
        "هزینه یک حکم کار", _work_order_cost,
        "قطعات و دستمزد تعمیرکاران یک حکم کار با مجموع (work_order لازم است)",
    ),
    "equipment_readiness": (
        "آمادگی فعلی تجهیزات", _equipment_readiness,
        "درصد و وضعیت آخرین ارزیابی هر خودرو با تعداد خرابی‌های باز (برای نمودار)",
    ),
}


def run_report(name: str, params: dict | None = None) -> dict:
    """یک گزارش آماده را با نامش اجرا کن.

    name: یکی از کلیدهای REPORTS. params: مثلا {"plate": "123"}.
    اگر نام را نشناسیم، خطای فارسی با لیست گزارش‌ها برمی‌گردد.
    """
    entry = REPORTS.get((name or "").strip())
    if entry is None:
        available = "، ".join(
            f"{key} ({desc})" for key, (_, _, desc) in REPORTS.items()
        )
        return _error(f"گزارشی به اسم «{name}» نداریم. گزارش‌های آماده: {available}")
    _, fn, _ = entry
    with db.connect() as conn:
        return fn(conn, params or {})


# --- کوئری آزاد با گاردریل ---
def _strip_literals(sql: str) -> str:
    """متن داخل کوتیشن‌ها را حذف کن تا کلمه‌های ممنوعه داخل
    رشته‌ها (مثلا WHERE description LIKE '%update%') اشتباهی رد نشوند."""
    no_single = re.sub(r"'(?:[^']|'')*'", "''", sql)
    return re.sub(r'"(?:[^"]|"")*"', '""', no_single)


def _validate_sql(sql: str) -> tuple[str, str | None]:
    """کوئری آزاد را چک کن؛ اگر مشکل داشت، پیام خطای فارسی برگردان.

    قوانین: فقط یک کوئری؛ فقط SELECT یا WITH؛ هیچ کلمه تغییردهنده‌ای.
    """
    clean = sql.strip()
    # نقطه‌ویرگول‌های آخر را بردار؛ اگر وسط کوئری نقطه‌ویرگول ماند،
    # یعنی چند کوئری است و رد می‌شود.
    clean = clean.rstrip(";").strip()
    if ";" in _strip_literals(clean):
        return "", "فقط یک کوئری می‌توانم اجرا کنم؛ چند کوئری با نقطه‌ویرگول نفرست."
    # کامنت‌های اول کوئری را برای چک کردن شروع، کنار بگذار
    head = re.sub(r"^(--.*\n|\s|/\*.*?\*/)*", "", clean, flags=re.S)
    if not re.match(r"(?i)(SELECT|WITH)\b", head):
        return "", "فقط کوئری خواندنی (SELECT یا WITH) مجاز است."
    stripped = _strip_literals(clean).upper()
    for word in _FORBIDDEN_WORDS:
        if re.search(rf"\b{word}\b", stripped):
            return "", f"کلمه «{word}» در کوئری آزاد مجاز نیست؛ فقط خواندن."
    return clean, None


def _apply_limit(sql: str) -> str:
    """سقف ردیف را اعمال کن: اگر LIMIT نداشت اضافه کن،
    اگر داشت و بیشتر از سقف بود، به سقف برسان."""
    stripped = _strip_literals(sql)
    if not re.search(r"(?i)\bLIMIT\b", stripped):
        return sql + f" LIMIT {MAX_ROWS}"

    def _cap_match(match: re.Match) -> str:
        number = int(match.group(1))
        capped = MAX_ROWS if (number < 0 or number > MAX_ROWS) else number
        return f"LIMIT {capped}"

    return re.sub(r"(?i)\bLIMIT\s+(-?\d+)", _cap_match, sql)


def _read_only_connection() -> sqlite3.Connection:
    """اتصال فقط-خواندنی به دیتابیس (mode=ro)؛ حتی اگر کوئری بخواهد
    چیزی بنویسد، SQLite اجازه نمی‌دهد."""
    path = db.get_db_path()
    uri = "file:" + quote(path.as_posix(), safe="/:") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=SQL_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    return conn


def run_sql(sql: str) -> dict:
    """یک کوئری SELECT آزاد اجرا کن؛ با گاردریل (فقط خواندنی،
    سقف ۵۰ ردیف، تایم‌اوت ۵ ثانیه)."""
    clean, error = _validate_sql(sql)
    if error is not None:
        return _error(error)
    clean = _apply_limit(clean)
    started = time.monotonic()

    def _progress() -> int:
        # هر ۱۰۰۰ دستور ماشین صدا زده می‌شود؛ اگر تایم‌اوت شد،
        # با برگرداندن ۱ کوئری را قطع کن.
        return 1 if time.monotonic() - started > SQL_TIMEOUT_SECONDS else 0

    try:
        conn = query_log.traced_connection(_read_only_connection())
    except sqlite3.Error:
        return _error("دیتابیس پیدا نشد؛ اول برنامه را اجرا کن تا ساخته شود.")
    try:
        conn.set_progress_handler(_progress, 1000)
        cursor = conn.execute(clean)
        columns = [d[0] for d in cursor.description] if cursor.description else []
        fetched = cursor.fetchall()
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc):
            return _error(
                f"کوئری خیلی طول کشید (بیش از {SQL_TIMEOUT_SECONDS} ثانیه)؛ "
                "کوئری ساده‌تری بنویس یا از گزارش‌های آماده استفاده کن."
            )
        return _error(f"کوئری اجرا نشد: {exc}")
    except sqlite3.Error as exc:
        return _error(f"کوئری اجرا نشد: {exc}")
    finally:
        conn.close()
    rows = [dict(zip(columns, row)) for row in fetched]
    truncated = len(rows) >= MAX_ROWS
    return {
        "ok": True,
        "title": "نتیجه کوئری",
        "columns": columns,
        "rows": rows[:MAX_ROWS],
        "total": len(rows),
        "truncated": truncated,
    }


def explain_query_plan(sql: str, params: tuple = ()) -> list[str]:
    """نقشه اجرای یک کوئری را برگردان (برای چک کردن ایندکس).

    اگر روی جدول جوین‌شده SEARCH ... USING INDEX ببینی، یعنی ایندکس
    استفاده شده؛ SCAN یعنی اسکن کامل جدول.
    """
    with db.connect() as conn:
        rows = conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
    return [row[3] for row in rows]


# --- قالب‌بندی نتیجه برای چت ---
def format_result(result: dict) -> str:
    """نتیجه یک گزارش را به متن فارسی ساده تبدیل کن (برای ابزار چت).

    اگر نتیجه بریده شده و گزارش از نوع لیست بی‌قید بزرگ است
    (summary_when_truncated)، ۵۰ ردیف اولِ یک مجموعه میلیونی را نشان
    نمی‌دهم — فقط خلاصه با تعداد واقعی می‌دهم و می‌گویم لیست کامل از
    گزارش‌ساز (build_report) و PDF می‌آید (راوند ۳۲). لیست‌های کوچک یا
    محدود (یک پلاک، یک حکم کار، تجمیع‌ها) مثل قبل ردیف‌هایشان را دارند.
    """
    if not result.get("ok"):
        return result.get("message", "گزارش اجرا نشد.")
    rows = result["rows"]
    if not rows:
        return f"{result['title']}: چیزی پیدا نشد."
    if result.get("truncated") and result.get("summary_when_truncated"):
        return (f"{result['title']} ({result['total']:,} ردیف):\n"
                "فقط خلاصه می‌دهم — لیست کامل در چت جا نمی‌شود؛ "
                "همان گزارش را با گزارش‌ساز (build_report) بگیر و "
                "از دکمه «دانلود PDF گزارش» لیست کامل را دانلود کن.")
    lines = [f"{result['title']} ({result['total']} ردیف):"]
    for row in rows:
        parts = [str(value) if value not in ("", None) else "—"
                 for value in row.values()]
        lines.append("- " + " | ".join(parts))
    if result["truncated"]:
        lines.append(f"… فقط {MAX_ROWS} ردیف اول نشان داده شد.")
    return "\n".join(lines)
