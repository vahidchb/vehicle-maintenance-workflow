"""حافظه رکوردها — حالا روی دیتابیس SQLite ذخیره می‌شود.

قبلاً رکوردها فقط در حافظه (RAM) بودند و با خاموش شدن برنامه پاک می‌شدند.
حالا هر رکورد در فایل data/maintenance.db نوشته می‌شود و بعد از
ری‌استارت بک‌اند هم سر جایش هست.

این فایل «ظاهرش» عوض نشده: اسم و ورودی/خروجی تابع‌ها دقیقاً مثل قبل است،
پس workflow.py و tools.py و chat.py و api.py بدون هیچ تغییری کار می‌کنند.
فقط «داخل» تابع‌ها به‌جای دیکشنری، به دیتابیس حرف می‌زنند.
(اتصال و ساختار جدول‌ها در maintenance/db.py است.)

هر رکورد یک شماره رهگیری دارد: EQ-001 ، INSP-001 ، EV-001 ،
FLT-001 ، REQ-001 ، WO-001 — و از راوند ۱۶: FB-001 (بانک خرابی)،
GRG-001 (تعمیرگاه)، PER-001 (پرسنل). یگان با کد خودش شناخته می‌شود
(مثلاً «01») نه با شماره رهگیری.
"""
import json
import math
import random
import re

from . import dates, db
from .plates import is_official_plate, normalize_plate, random_official_plate

# برای راحتی: init_db و مسیر دیتابیس از همین‌جا هم در دسترس‌اند.
init_db = db.init_db
get_db_path = db.get_db_path

# هر پیشوند شماره رهگیری، مال کدام جدول و کدام ستون است؟
# (برای ادامه دادن شماره‌ها بعد از ری‌استارت لازم است.)
_PREFIX_TABLES = {
    "EQ": ("equipment", "tracking"),
    "INSP": ("inspections", "tracking"),
    "EV": ("evaluations", "tracking"),
    "FLT": ("faults", "tracking"),
    "REQ": ("repair_requests", "tracking"),
    "WO": ("work_orders", "tracking"),
    "CONF": ("pending_confirmations", "confirmation_id"),
    "FB": ("fault_bank", "tracking"),
    "GRG": ("garages", "tracking"),
    "PER": ("personnel", "code"),
}

# شمارنده هر پیشوند، داخل حافظه (برای اینکه دو next_tracking پشت سر هم
# شماره تکراری ندهند). موقع ری‌استارت خالی است و از دیتابیس پر می‌شود.
_counters: dict[str, int] = {}


def set_db_path(path) -> None:
    """مسیر فایل دیتابیس را عوض کن (برای تست)؛ شمارنده‌ها را هم صفر کن."""
    with db.lock:
        db.set_db_path(path)
        _counters.clear()


def _max_suffix(prefix: str) -> int:
    """بزرگ‌ترین عدد آخر شماره‌های یک پیشوند را از دیتابیس بخوان.

    مثلا اگر در جدول تجهیز EQ-001 تا EQ-003 باشد، 3 برمی‌گرداند.
    اگر جدول خالی باشد یا پیشوند را نشناسیم، 0 برمی‌گرداند.

    یک aggregate روی ستون است (بدون آوردن ردیف‌ها به پایتون)؛ قبلاً
    همه مقدارهای ستون خوانده و در پایتون تجزیه می‌شدند — با ۶ میلیون
    ردیف، هر next_tracking چند ثانیه طول می‌کشید (راوند ۲۹).
    """
    mapping = _PREFIX_TABLES.get(prefix)
    if mapping is None:
        return 0
    table, column = mapping
    with db.connect() as conn:
        row = conn.execute(
            f"SELECT MAX(CAST(substr({column}, instr({column}, '-') + 1)"
            f" AS INTEGER)) FROM {table}").fetchone()
    return row[0] or 0


def next_tracking(prefix: str) -> str:
    """شماره رهگیری بعدی را بساز، مثلا EQ-001.

    از بزرگ‌ترین شماره‌ای که در دیتابیس هست ادامه می‌دهد،
    پس بعد از ری‌استارت هم شماره تکراری ساخته نمی‌شود.

    شمارنده در حافظه نگه داشته می‌شود و فقط بار اول هر پیشوند از
    دیتابیس خوانده می‌شود؛ قبلاً _max_suffix در هر فراخوانی کل ستون
    را می‌خواند (راوند ۲۹). نویسنده بیرونی (سید) فقط با بک‌اند خاموش
    اجرا می‌شود، پس شمارنده کهنه نمی‌شود؛ set_db_path و reset هم
    شمارنده‌ها را صفر می‌کنند.
    """
    with db.lock:
        if prefix not in _counters:
            _counters[prefix] = _max_suffix(prefix)
        _counters[prefix] += 1
        return f"{prefix}-{_counters[prefix]:03d}"


# جدول‌هایی که ردیف‌هایشان هیچ‌وقت پاک نمی‌شوند و rowidشان یکنواخت
# زیاد می‌شود — برای پیدا کردن ردیف‌های ساخته‌شده در همین دور چت،
# بدون خواندن کل جدول (راوند ۲۹؛ جایگزین «مجموعه شناخته‌شده‌ها» در
# chat.py که همه خرابی‌ها و ارزیابی‌ها را می‌خواند).
_ROWID_TABLES = {"faults": "faults", "evaluations": "evaluations"}


def max_rowid(table: str) -> int:
    """بزرگ‌ترین rowid یک جدول؛ اگر خالی بود 0."""
    name = _ROWID_TABLES[table]  # KeyError برای جدول نامعتبر
    with db.connect() as conn:
        row = conn.execute(f"SELECT MAX(rowid) FROM {name}").fetchone()
    return row[0] or 0


def rows_after(table: str, rowid: int) -> list[dict]:
    """ردیف‌های ساخته‌شده بعد از rowid داده‌شده، به ترتیب ثبت."""
    _ROWID_TABLES[table]  # KeyError برای جدول نامعتبر
    select, alias = _CHILD_SELECTS[table]
    with db.connect() as conn:
        rows = conn.execute(
            f"{select} WHERE {alias}.rowid > ? ORDER BY {alias}.rowid",
            (rowid,)).fetchall()
    return [_record(r) for r in rows]


def reset() -> None:
    """همه رکوردها و شمارنده‌ها را پاک کن (برای تست). جدول‌ها می‌مانند.

    ترتیب حذف مهم است: اول جدول‌هایی که به بقیه اشاره می‌کنند
    (چون کلید خارجی روشن است، نمی‌شود اول جدول «پدر» را پاک کرد).
    """
    with db.lock:
        with db.connect() as conn:
            for table in (
                "session_memory",
                "vehicle_context",
                "legacy_plate_orphans",
                "pending_confirmations",
                "work_order_parts",
                "work_order_mechanics",
                "work_order_faults",
                "request_faults",
                "garage_mechanics",
                "work_orders",
                "repair_requests",
                "faults",
                "evaluations",
                "inspections",
                "fault_bank",
                "units",
                "garages",
                "personnel",
                "equipment",
            ):
                conn.execute(f"DELETE FROM {table}")
        _counters.clear()


# --- دیتای اضافی (extra): دیکشنری تخت رشته→رشته، به‌صورت JSON ---
def _dump_extra(extra: dict | None) -> str:
    """دیکشنری extra را به متن JSON تبدیل کن؛ اگر نبود '{}' برگردان."""
    if not isinstance(extra, dict) or not extra:
        return "{}"
    flat = {str(key): str(value) for key, value in extra.items()}
    return json.dumps(flat, ensure_ascii=False)


def _load_extra(raw) -> dict:
    """متن JSON ستون extra_data را به دیکشنری برگردان؛ اگر خراب بود {}."""
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


# --- تبدیل ردیف دیتابیس به دیکشنری رکورد ---
def _record(row) -> dict:
    """یک ردیف دیتابیس را به دیکشنری رکورد تبدیل کن.

    ستون extra_data (متن JSON) به کلید "extra" (دیکشنری) تبدیل می‌شود.
    """
    record = dict(row)
    record["extra"] = _load_extra(record.pop("extra_data", None))
    return record


def _pending_record(row) -> dict:
    """ردیف تاییدیه در انتظار را به دیکشنری تبدیل کن.

    گزارش بازدید (inspection) در دیتابیس به‌صورت متن JSON نگه داشته می‌شود؛
    موقع خواندن دوباره دیکشنری‌اش می‌کنیم (یا None اگر نبود).
    دیتای اضافی (extra) هم مثل بقیه رکوردها از ستون extra_data می‌آید.
    """
    record = dict(row)
    raw = record.pop("inspection_json", None)
    record["inspection"] = json.loads(raw) if raw else None
    raw_ids = record.pop("fault_ids", None)
    try:
        record["fault_ids"] = json.loads(raw_ids) if raw_ids else []
    except (ValueError, TypeError):
        record["fault_ids"] = []
    if not isinstance(record["fault_ids"], list):
        record["fault_ids"] = []
    record["extra"] = _load_extra(record.pop("extra_data", None))
    return record


# --- راوند ۵۱ (فارن‌کی): پلاک فقط در equipment است ---
# هر رکورد فرزند موقع خواندن پلاکش را با JOIN می‌گیرد تا شکل DTO
# (کلید "plate") دقیقاً مثل قبل بماند و فرانت‌اند عوض نشود. ردیف
# قدیمی بی‌تجهیز (equipment_id=NULL) پلاک آرشیوشده‌اش را از
# legacy_plate_orphans می‌گیرد؛ زنجیره خرابی/درخواست/حکم کار از
# ارزیابی به تجهیز می‌رسد.
_EV_FROM = ("FROM evaluations ev"
            " LEFT JOIN equipment e ON e.tracking = ev.equipment_id"
            " LEFT JOIN legacy_plate_orphans o"
            "  ON o.table_name = 'evaluations' AND o.tracking = ev.tracking")
_EV_SELECT = "SELECT ev.*, COALESCE(e.plate, o.plate, '') AS plate " + _EV_FROM
_INSP_FROM = ("FROM inspections i"
              " LEFT JOIN equipment e ON e.tracking = i.equipment_id"
              " LEFT JOIN legacy_plate_orphans o"
              "  ON o.table_name = 'inspections' AND o.tracking = i.tracking")
_INSP_SELECT = "SELECT i.*, COALESCE(e.plate, o.plate, '') AS plate " + _INSP_FROM
_FAULT_FROM = ("FROM faults f"
               " LEFT JOIN evaluations ev ON ev.tracking = f.evaluation_id"
               " LEFT JOIN equipment e ON e.tracking = ev.equipment_id"
               " LEFT JOIN legacy_plate_orphans o"
               "  ON o.table_name = 'faults' AND o.tracking = f.tracking"
               " LEFT JOIN legacy_plate_orphans oe"
               "  ON oe.table_name = 'evaluations'"
               " AND oe.tracking = f.evaluation_id")
_FAULT_SELECT = ("SELECT f.*, COALESCE(e.plate, o.plate, oe.plate, '')"
                 " AS plate " + _FAULT_FROM)
_REQ_FROM = ("FROM repair_requests r"
             " LEFT JOIN evaluations ev ON ev.tracking = r.evaluation_id"
             " LEFT JOIN equipment e ON e.tracking = ev.equipment_id"
             " LEFT JOIN legacy_plate_orphans o"
             "  ON o.table_name = 'repair_requests'"
             " AND o.tracking = r.tracking"
             " LEFT JOIN legacy_plate_orphans oe"
             "  ON oe.table_name = 'evaluations'"
             " AND oe.tracking = r.evaluation_id")
_REQ_SELECT = ("SELECT r.*, COALESCE(e.plate, o.plate, oe.plate, '')"
               " AS plate " + _REQ_FROM)
_WO_FROM = ("FROM work_orders w"
            " LEFT JOIN repair_requests r ON r.tracking = w.request_id"
            " LEFT JOIN evaluations ev ON ev.tracking = r.evaluation_id"
            " LEFT JOIN equipment e ON e.tracking = ev.equipment_id"
            " LEFT JOIN legacy_plate_orphans o"
            "  ON o.table_name = 'work_orders' AND o.tracking = w.tracking"
            " LEFT JOIN legacy_plate_orphans oe"
            "  ON oe.table_name = 'evaluations'"
            " AND oe.tracking = r.evaluation_id")
_WO_SELECT = ("SELECT w.*, COALESCE(e.plate, o.plate, oe.plate, '')"
              " AS plate " + _WO_FROM)
_PENDING_SELECT = (
    "SELECT p.*, COALESCE(e.plate, o.plate, oe.plate, '') AS plate"
    " FROM pending_confirmations p"
    " LEFT JOIN equipment e ON e.tracking = p.equipment_id"
    " LEFT JOIN legacy_plate_orphans o"
    "  ON o.table_name = 'pending_confirmations'"
    " AND o.tracking = p.confirmation_id"
    " LEFT JOIN legacy_plate_orphans oe"
    "  ON oe.table_name = 'evaluations'"
    " AND oe.tracking = p.evaluation_id")
# انتخاب هر جدول فرزند برای لیست/جزئیات عمومی (list_records_page و
# get_record)؛ alias جدول برای WHERE/ORDER BY هم همین‌جاست.
_CHILD_SELECTS = {
    "inspections": (_INSP_SELECT, "i"),
    "evaluations": (_EV_SELECT, "ev"),
    "faults": (_FAULT_SELECT, "f"),
    "requests": (_REQ_SELECT, "r"),
    "work_orders": (_WO_SELECT, "w"),
}


def _normalize_name(text: str) -> str:
    """نام را یکنواخت کن: فاصله‌های اضافه را بگیر و ی/ک عربی را فارسی کن.

    برای اینکه «یگان اصفهان» و «یگان  اصفهان» دو یگان نشوند، همه
    تطبیق‌های نام (یگان، بانک خرابی) با همین نرمال‌سازی انجام می‌شوند.
    """
    text = re.sub(r"\s+", " ", (text or "").strip())
    return text.replace("ي", "ی").replace("ك", "ک")


def _load_json_list(raw) -> list:
    """متن JSON یک لیست را بخوان؛ اگر خراب بود لیست خالی بده."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return []
    return data if isinstance(data, list) else []


# --- تجهیز (خودرو) ---
def add_vehicle(plate: str, name: str, kind: str = "", unit: str = "",
                date: str | None = None, extra: dict | None = None) -> dict:
    """یک تجهیز/خودرو با شماره پلاک ثبت کن.

    unit: نام یگان (مثلا «یگان اصفهان») — اگر یگان نبود ساخته می‌شود؛
    اگر بود همان کد قبلی‌اش استفاده می‌شود (دو یگان ساخته نمی‌شود).
    date: تاریخ شمسی ثبت (خالی یعنی امروز سیستم).
    extra: دیتای اضافی که کاربر گفته ولی فیلد ندارد،
    مثلا {"رنگ": "سفید"} — به‌صورت JSON ذخیره می‌شود.
    """
    # پلاک همیشه به شکل کانونی ذخیره می‌شود (ارقام فارسی، فاصله و
    # خط‌تیره جامانده درست می‌شوند)؛ «123» درست‌نشدنی است و همان‌طور
    # می‌ماند تا کاربر با update_equipment_plate درستش کند.
    plate = normalize_plate(plate)
    with db.lock:
        unit_code = ""
        unit_name = ""
        if (unit or "").strip():
            created = get_or_create_unit(unit)
            unit_code = created["code"]
            unit_name = created["name"]
        record = {
            "tracking": next_tracking("EQ"),
            "plate": plate.strip(),
            "name": name,
            "kind": kind,
            "unit_code": unit_code,
            "unit_name": unit_name,
            "date": dates.or_today(date),
            "extra": _load_extra(_dump_extra(extra)),
        }
        with db.connect() as conn:
            # اگر همین پلاک قبلاً بود، رکوردش جایگزین می‌شود (مثل قبل).
            conn.execute(
                "INSERT OR REPLACE INTO equipment"
                " (tracking, plate, name, kind, unit_code, date, extra_data)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (record["tracking"], record["plate"], record["name"], record["kind"],
                 record["unit_code"], record["date"], _dump_extra(extra)),
            )
        return record


def set_vehicle_unit(plate: str, unit: str) -> dict | None:
    """یگان یک تجهیز ثبت‌شده را عوض کن.

    شماره رهگیری خودرو عوض نمی‌شود؛ فقط unit_code به‌روز می‌شود.
    پلاک ناشناس یا یگان خالی → None.
    """
    plate = (plate or "").strip()
    clean_unit = (unit or "").strip()
    if not plate or not clean_unit:
        return None
    vehicle = get_vehicle(plate)
    if vehicle is None:
        return None
    unit_code = get_or_create_unit(clean_unit)["code"]
    with db.lock:
        with db.connect() as conn:
            conn.execute(
                "UPDATE equipment SET unit_code = ? WHERE tracking = ?",
                (unit_code, vehicle["tracking"]),
            )
    return get_vehicle(vehicle["plate"])


def update_equipment_plate(old_plate: str, new_plate: str) -> dict:
    """پلاک یک تجهیز را عوض کن (راوند ۲۷؛ تک‌ردیفی از راوند ۵۱).

    پلاک واقعی بدفرم («123») را فقط کاربر می‌داند؛ این تابع پلاک
    تازه‌ای را که کاربر در چت می‌گوید جای پلاک قدیمی می‌گذارد. از
    راوند ۵۱ پلاک فقط در equipment است و فرزندها با equipment_id
    وصل‌اند، پس تغییر پلاک یک UPDATE روی همان یک ردیف است — تاریخچه
    (ارزیابی/خرابی/درخواست/حکم کار/کانتکس) خودکار با پلاک تازه
    دیده می‌شود و cascadeای در کار نیست. فقط active_plate سشن‌ها
    (حالت مرزی چت، نه رابطه داده) هم به‌روز می‌شود.
    """
    old = normalize_plate(old_plate)
    new = normalize_plate(new_plate)
    with db.lock:
        # جستجو با ورودی خام، نه شکل نرمال‌شده: اگر «12ب34511» و
        # «12ب345-11» هر دو ثبت شده باشند، نرمال‌سازی هر دو را یکی
        # می‌کند و خودروی اشتباهی پیدا می‌شود (get_vehicle خام‌اول است).
        existing = get_vehicle(old_plate)
        if not old or existing is None:
            return {"ok": False, "tracking": None,
                    "message": f"خودرویی با پلاک «{old}» پیدا نشد."}
        # شکل واقعی ذخیره‌شده (ممکن است بی‌خط باشد — مثلا «12ب34511»
        # که قبل از راوند ۲۷ ثبت شده): WHERE باید با همین شکل
        # بخورد، وگرنه UPDATE هیچ ردیفی را نمی‌گیرد و تابع دروغکی
        # «تغییر کرد» برمی‌گرداند.
        stored_old = existing["plate"]
        if stored_old == new:
            return {"ok": True, "tracking": existing["tracking"],
                    "message": f"پلاک همین «{new}» است؛ تغییری نکرد."}
        if not is_official_plate(new):
            return {"ok": False, "tracking": None,
                    "message": f"پلاک تازه «{new}» به قالب رسمی نیست؛ قالب رسمی «12ب345-11» است (دو رقم، حرف، سه رقم، خط‌تیره، دو رقم کد شهر)."}
        # یکتایی: همان خودروی در حال اصلاح استثناست — مثلا پلاک بی‌خط
        # «12ب34511» که به شکل خط‌دار خودش «12ب345-11» درمی‌آید،
        # نباید «تکراری» شمرده شود (get_vehicle شکل بی‌خط را هم پیدا
        # می‌کند). خودروی دیگری با همان پلاک رد می‌شود.
        other = get_vehicle(new)
        if other is not None and other["tracking"] != existing["tracking"]:
            return {"ok": False, "tracking": None,
                    "message": f"پلاک «{new}» قبلاً برای خودروی دیگری ثبت شده است."}
        with db.connect() as conn:
            conn.execute(
                "UPDATE equipment SET plate = ? WHERE tracking = ?",
                (new, existing["tracking"]))
            conn.execute(
                "UPDATE session_memory SET active_plate = ?"
                " WHERE active_plate = ?",
                (new, stored_old))
    # ایمپورت محلی: vehicle_context خودش store را ایمپورت می‌کند.
    from . import vehicle_context
    vehicle_context.refresh_vehicle_context(new)
    return {"ok": True, "tracking": existing["tracking"],
            "message": f"پلاک {stored_old} به {new} تغییر کرد."}


def assign_random_official_plates() -> dict:
    """به همه تجهیزهای با پلاک بدفرم، پلاک رسمی رندوم یکتا بده (راوند ۲۸).

    پلاک واقعی را فقط کاربر می‌داند؛ این تابع فقط وقتی صدا زده
    می‌شود که خودش صریحاً «رندوم» بخواهد. پلاک‌های تازه موقت‌اند و
    بعداً با `update_equipment_plate` به پلاک واقعی قابل اصلاح‌اند.

    - یکتایی: همه پلاک‌های موجود یکجا در یک set خوانده می‌شوند
      (شکل خام + شکل نرمال‌شده — تا «12ب345-11» با همتای بی‌خطش
      «12ب34511» برخورد نکند)؛ هر پلاک تازه تا وقتی در set هست
      دوباره ساخته می‌شود.
    - تراکنش: هر پلاک با همان مسیر `update_equipment_plate` در یک
      تراکنش جداگانه عوض می‌شود (cascade همه جدول‌ها + refresh
      کانتکس). اگر یک پلاک خطا داد، فقط همان یکی در `failed` می‌آید
      و بقیه ادامه می‌دهند — تراکنشِ یک‌جا برای کل اجرا انتخاب نشد،
      چون با صدها هزار رکورد یک قفل نوشتنِ غول‌پیکر می‌سازد و یک
      خطا همه را برمی‌گرداند؛ در عوض اجرا idempotent است: اجرای
      دوباره فقط بدفرم‌های باقی‌مانده را می‌گیرد.
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT tracking, plate FROM equipment ORDER BY rowid").fetchall()
    used: set = set()
    for row in rows:
        used.add(row["plate"])
        used.add(normalize_plate(row["plate"]))
    targets = [r for r in rows if not is_official_plate(r["plate"])]
    if not targets:
        return {"ok": True, "changed": [], "failed": [],
                "message": "همه پلاک‌ها رسمی‌اند."}
    rnd = random.Random()
    changed, failed = [], []
    for row in targets:
        new_plate = random_official_plate(rnd, used)
        try:
            result = update_equipment_plate(row["plate"], new_plate)
        except Exception as exc:  # یک پلاک خراب، کل گزارش را نکشد
            result = {"ok": False, "message": f"خطا: {exc}"}
        if result["ok"]:
            changed.append({"old": row["plate"], "new": new_plate,
                            "tracking": row["tracking"]})
        else:
            failed.append({"old": row["plate"], "error": result["message"]})
    lines = [f"{c['old']} ← {c['new']}" for c in changed[:200]]
    if len(changed) > 200:
        lines.append(f"… و {len(changed) - 200} پلاک دیگر")
    message = (f"{len(changed)} پلاک بدفرم به پلاک رسمی رندوم تغییر کرد:\n"
               + "\n".join(lines))
    if failed:
        message += (f"\n{len(failed)} پلاک عوض نشد:"
                    + "".join(f"\n- {f['old']}: {f['error']}"
                              for f in failed))
    return {"ok": not failed, "changed": changed, "failed": failed,
            "message": message}


def get_vehicle(plate: str) -> dict | None:
    """خودرو را با پلاک پیدا کن (نام یگان و آمادگی فعلی هم همراهش است).

    پلاک ورودی اول نرمال می‌شود — جستجو با ارقام فارسی یا بدون
    خط‌تیره هم همان خودروی رسمی را پیدا می‌کند. اگر با شکل نرمال
    پیدا نشد، شکل خامِ تایپ‌شده هم امتحان می‌شود تا پلاکی که قبل
    از راوند ۲۷ بی‌خط ثبت شده بود (مثل «12ب34511») گم نشود.
    ترتیب کاندیدها عمداً خام‌اول است: اگر «12ب34511» و «12ب345-11»
    هر دو ثبت شده باشند (از نظر کانونی یک پلاک‌اند)، تطابق دقیق
    باید برنده باشد، نه نرمال‌سازی — وگرنه خودروی اشتباهی برمی‌گردد.
    """
    raw = (plate or "").strip()
    candidates = [raw, normalize_plate(plate),
                  normalize_plate(plate).replace("-", "")]
    candidates = [c for c in dict.fromkeys(candidates) if c]
    row = None
    with db.connect() as conn:
        for cand in candidates:
            row = conn.execute(
                "SELECT e.*, u.name AS unit_name FROM equipment e "
                "LEFT JOIN units u ON u.code = e.unit_code WHERE e.plate = ?",
                (cand,),
            ).fetchone()
            if row is not None:
                break
    if row is None:
        return None
    record = _record(row)
    # آمادگی/وضعیت از آخرین ارزیابی همین تجهیز — یک کوئری با ایندکس
    # equipment_id. قبلاً latest_readiness_by_plate() صدا زده می‌شد که
    # کل جدول ارزیابی (۶ میلیون ردیف) را می‌خواند؛ برای یک تجهیز لازم
    # نیست (راوند ۲۴).
    with db.connect() as conn:
        latest = conn.execute(
            "SELECT readiness, status FROM evaluations"
            " WHERE equipment_id = ? ORDER BY rowid DESC LIMIT 1",
            (record["tracking"],),
        ).fetchone()
    record["readiness"] = latest["readiness"] if latest else None
    record["status"] = latest["status"] if latest else None
    return record


def has_equipment() -> bool:
    """آیا حداقل یک تجهیز ثبت شده؟ — فقط برای چک «دیتابیس خالی است؟»

    یک ردیف با LIMIT 1 می‌خواند (~۰ میلی‌ثانیه)؛ هرگز کل جدول را
    نمی‌خواند. راوند ۳۹: قبلاً seed_demo_data با list_vehicles() این
    چک را می‌کرد — یعنی خواندن همه تجهیزها + GROUP BY روی همه
    ارزیابی‌ها — و هر استارت بک‌اند روی دیتابیس واقعی ~۱۰ ثانیه طول
    می‌کشید (list_vehicles ‏۲۷۵۰ms + latest_readiness_by_plate ‏۷۵۴۷ms).
    """
    with db.connect() as conn:
        row = conn.execute("SELECT 1 FROM equipment LIMIT 1").fetchone()
    return row is not None


def list_vehicles() -> list[dict]:
    """همه تجهیزها را برگردان (به ترتیب ثبت) — نام یگان و آمادگی فعلی هم همراهش است.

    هشدار: کل جدول تجهیز + GROUP BY روی کل جدول ارزیابی را می‌خواند؛
    روی دیتابیس بزرگ کند است (روی ۵۰۰ هزار تجهیز ~۱۰ ثانیه). برای
    گریدها از list_records_page، برای یک پلاک از get_vehicle، و برای
    چک «دیتابیس خالی است؟» از has_equipment استفاده کن — این تابع فقط
    برای تست‌ها و جاهای غیرحساس مانده است.
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT e.*, u.name AS unit_name FROM equipment e "
            "LEFT JOIN units u ON u.code = e.unit_code ORDER BY e.rowid"
        ).fetchall()
    records = [_record(r) for r in rows]
    latest_map = latest_readiness_by_plate()
    for record in records:
        latest = latest_map.get(record["plate"], {})
        record["readiness"] = latest.get("readiness")
        record["status"] = latest.get("status")
    return records


# --- تعداد رکوردهای ماژول‌ها (راوند ۲۳: آمار صفحه خانه) ---
# فقط COUNT(*) — بدون خواندن ردیف‌ها. قبلاً /api/modules برای شمارش،
# کل لیست هر ماژول را می‌خواند (len(list_fn()))؛ با ۶ میلیون ارزیابی
# جواب چند گیگابایت JSON می‌شد و صفحه خانه صفر نشان می‌داد.
_MODULE_TABLES = {
    "equipment": "equipment",
    "inspections": "inspections",
    "evaluations": "evaluations",
    "faults": "faults",
    "requests": "repair_requests",
    "work_orders": "work_orders",
    "fault_bank": "fault_bank",
    "units": "units",
    "garages": "garages",
    "personnel": "personnel",
}


def count_module_records(key: str) -> int:
    """تعداد رکوردهای یک ماژول را با COUNT(*) برگردان (سریع، بدون لیست)."""
    # نام جدول فقط از همین دیکشنری سفید می‌آید، نه از ورودی کاربر.
    table = _MODULE_TABLES[key]  # KeyError برای کلید نامعتبر
    with db.connect() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# --- پیجینگ سمت سرور + تاریخچه یک پلاک (راوند ۲۴) ---
# قبلاً گرید و گاراژ برای نمایش، کل جدول را می‌خواندند (list_fn بدون
# LIMIT)؛ با ۵۰۰ هزار تجهیز و ۶ میلیون ارزیابی، صفحه گاراژ هیچ‌وقت
# لود نمی‌شد. حالا فقط همین صفحه + تعداد کل خوانده می‌شود.
_PAGE_SIZE_DEFAULT = 12
_PAGE_SIZE_MAX = 100

# نام مرحله بعدی هر خودرو، برای بج کارت گاراژ — همان کلید/نام‌های
# stageForPlate سمت فرانت‌اند (منطق ساده، نه current_stage کامل workflow).
_STAGE_NAMES = {
    "evaluation": "ثبت ارزیابی",
    "fault": "ثبت خرابی",
    "repair_request": "ثبت درخواست تعمیراتی",
    "approval": "تایید درخواست",
    "work_order": "ثبت حکم کار",
}

_Q_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _normalize_search_query(text: str) -> str:
    """متن جستجو را یکنواخت کن: ارقام فارسی/عربی → لاتین، ي/ك عربی → ی/ک."""
    return (text or "").strip().translate(_Q_DIGITS).replace("ي", "ی").replace("ك", "ک").lower()


def _search_variants(q: str) -> list[str]:
    """گونه‌های متن جستجو برای LIKE: نرمال (ارقام لاتین، ی/ک فارسی) +
    ارقام فارسی (برای مقادیر ذخیره‌شده با ارقام فارسی) + حروف عربی
    (برای مقادیر ذخیره‌شده با ي/ك عربی)."""
    base = _normalize_search_query(q)
    variants = [base]
    fa_digits = base.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
    if fa_digits != base:
        variants.append(fa_digits)
    arabic = base.replace("ی", "ي").replace("ک", "ك")
    if arabic != base:
        variants.append(arabic)
    return variants


def _like_param(variant: str) -> str:
    """یک گونه جستجو را به الگوی LIKE تبدیل کن (٪ و _ کاربر wildcard نشوند)."""
    escaped = variant.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _equipment_search_where(q: str | None) -> tuple[str, list]:
    """شرط WHERE جستجوی تجهیز (نام/پلاک/یگان) + پارامترهایش."""
    if not (q or "").strip():
        return "", []
    terms: list[str] = []
    params: list = []
    for col in ("e.name", "e.plate", "u.name"):
        for variant in _search_variants(q):
            terms.append(f"{col} LIKE ? ESCAPE '\\'")
            params.append(_like_param(variant))
    return "WHERE (" + " OR ".join(terms) + ")", params


# --- جستجوی SQL ابزارهای چت (راوند ۲۹) ---
# قبلاً ابزارهای جستجو (search_vehicle و...) کل جدول را با list_* می‌خواندند
# و در پایتون فیلتر می‌کردند — با ۵۰۰ هزار تجهیز / ۶ میلیون ارزیابی، هر
# جستجو دقیقه‌ها طول می‌کشید. حالا جستجو در SQL انجام می‌شود و فقط
# limit+1 ردیف برمی‌گردد (ردیف اضافه یعنی «موارد بیشتری هم هست»).
# LIKE با ٪ اول نمی‌تواند از ایندکس استفاده کند، ولی با LIMIT زود
# می‌ایستد: اگر تطابق زیاد باشد، بعد از چند ردیف تمام می‌شود؛ فقط
# وقتی هیچ تطابقی نیست کل جدول یک بار اسکن می‌شود (فقط همان ستون‌ها).

def _like_where(fields: list[str], q: str) -> tuple[str, list]:
    """شرط WHERE برای جستجوی زیررشته‌ای روی چند ستون (با گونه‌های ارقام/حروف)."""
    if not (q or "").strip():
        return "", []
    terms: list[str] = []
    params: list = []
    for field in fields:
        for variant in _search_variants(q):
            terms.append(f"{field} LIKE ? ESCAPE '\\'")
            params.append(_like_param(variant))
    return "WHERE (" + " OR ".join(terms) + ")", params


def search_vehicles_like(query: str, limit: int = 10) -> list[dict]:
    """تجهیزها با تطابق زیررشته روی پلاک/نام/نوع/یگان — حداکثر limit+1 ردیف."""
    where, params = _like_where(["e.plate", "e.name", "e.kind", "u.name"], query)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT e.*, u.name AS unit_name FROM equipment e "
            "LEFT JOIN units u ON u.code = e.unit_code "
            + where + " ORDER BY e.rowid LIMIT ?",
            params + [limit + 1]).fetchall()
    return [_record(r) for r in rows]


def search_requests_like(query: str, limit: int = 10) -> list[dict]:
    """درخواست‌ها با تطابق زیررشته روی رهگیری/پلاک/شرح/وضعیت — حداکثر limit+1 ردیف."""
    where, params = _like_where(
        ["r.tracking", "COALESCE(e.plate, o.plate, oe.plate, '')",
         "r.description", "r.status"], query)
    with db.connect() as conn:
        rows = conn.execute(
            _REQ_SELECT + " " + where
            + " ORDER BY r.rowid LIMIT ?", params + [limit + 1]).fetchall()
    return [_record(r) for r in rows]


def search_evaluations_like(query: str, limit: int = 10) -> list[dict]:
    """ارزیابی‌ها با تطابق زیررشته روی رهگیری/پلاک/خلاصه/زیرمجموعه/تاریخ."""
    where, params = _like_where(
        ["ev.tracking", "COALESCE(e.plate, o.plate, '')",
         "ev.summary", "ev.subsystem", "ev.date"], query)
    with db.connect() as conn:
        rows = conn.execute(
            _EV_SELECT + " " + where
            + " ORDER BY ev.rowid LIMIT ?", params + [limit + 1]).fetchall()
    return [_record(r) for r in rows]


def search_work_orders_like(query: str, limit: int = 10) -> list[dict]:
    """حکم کارها با تطابق زیررشته روی رهگیری/پلاک/تعمیرگاه/قطعات/درخواست."""
    where, params = _like_where(
        ["w.tracking", "COALESCE(e.plate, o.plate, oe.plate, '')",
         "w.shop", "w.parts", "w.request_id"], query)
    with db.connect() as conn:
        rows = conn.execute(
            _WO_SELECT + " " + where
            + " ORDER BY w.rowid LIMIT ?", params + [limit + 1]).fetchall()
    return [_record(r) for r in rows]


# جدول‌هایی که جستجوی دقیق پلاک روی آن‌ها معتبر است. پلاک اول به
# تجهیز resolve می‌شود (تطابق دقیق شکل ذخیره‌شده — جستجوی دقیق پلاک
# «10» نباید «100» را بیاورد) و ردیف‌ها با equipment_id/زنجیره
# خوانده می‌شوند؛ اگر تجهیزی با آن پلاک نبود، ردیف‌های یتیم قدیمی با
# پلاک آرشیوشده‌شان پیدا می‌شوند (راوند ۵۱).
_PLATE_TABLES = {"evaluations": "evaluations", "faults": "faults",
                 "requests": "repair_requests", "work_orders": "work_orders"}
_RECORDS_BY_EQUIPMENT = {
    "evaluations": _EV_SELECT + " WHERE ev.equipment_id = ?"
                   " ORDER BY ev.rowid",
    "faults": _FAULT_SELECT + " WHERE ev.equipment_id = ? ORDER BY f.rowid",
    "requests": _REQ_SELECT + " WHERE ev.equipment_id = ? ORDER BY r.rowid",
    "work_orders": _WO_SELECT + " WHERE ev.equipment_id = ? ORDER BY w.rowid",
}
_RECORDS_BY_ORPHAN_PLATE = {
    "evaluations": _EV_SELECT + " WHERE o.plate = ? ORDER BY ev.rowid",
    "faults": _FAULT_SELECT
              + " WHERE o.plate = ? OR oe.plate = ? ORDER BY f.rowid",
    "requests": _REQ_SELECT
                + " WHERE o.plate = ? OR oe.plate = ? ORDER BY r.rowid",
    "work_orders": _WO_SELECT
                   + " WHERE o.plate = ? OR oe.plate = ? ORDER BY w.rowid",
}


def records_by_plate(table: str, plate: str) -> list[dict]:
    """ردیف‌های یک پلاک دقیق در یک جدول (راوند ۲۹؛ فارن‌کی راوند ۵۱).

    برای جستجوی دقیق پلاک در ابزارهای جستجو؛ تجهیزها از get_vehicle
    می‌گذرند (جوین یگان + آمادگی را هم دارد).
    """
    _PLATE_TABLES[table]  # KeyError برای جدول نامعتبر
    plate = plate.strip()
    with db.connect() as conn:
        vehicle = conn.execute(
            "SELECT tracking FROM equipment WHERE plate = ?",
            (plate,)).fetchone()
        if vehicle is not None:
            rows = conn.execute(
                _RECORDS_BY_EQUIPMENT[table],
                (vehicle["tracking"],)).fetchall()
        elif table == "evaluations":
            rows = conn.execute(
                _RECORDS_BY_ORPHAN_PLATE[table], (plate,)).fetchall()
        else:
            rows = conn.execute(
                _RECORDS_BY_ORPHAN_PLATE[table], (plate, plate)).fetchall()
    return [_record(r) for r in rows]


def _clamp_page(page, page_size) -> tuple[int, int]:
    """شماره صفحه و اندازه صفحه را به بازه معتبر ببر (پیش‌فرض ۱۲، سقف ۱۰۰)."""
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(page_size)
    except (TypeError, ValueError):
        page_size = _PAGE_SIZE_DEFAULT
    return max(1, page), min(max(1, page_size), _PAGE_SIZE_MAX)


def _equipment_ids_for_plates(conn, plates: list[str]) -> dict[str, str]:
    """پلاک‌های ذخیره‌شده صفحه ← tracking تجهیز (یک کوئری)."""
    if not plates:
        return {}
    placeholders = ",".join("?" for _ in plates)
    return {r["plate"]: r["tracking"] for r in conn.execute(
        f"SELECT plate, tracking FROM equipment"
        f" WHERE plate IN ({placeholders})", plates)}


def _open_counts_for_plates(conn, plates: list[str]) -> dict[str, dict[str, int]]:
    """تعداد درخواست باز و حکم کار باز چند پلاک — دو کوئری دسته‌ای.

    «باز» برای درخواست یعنی وضعیت «در انتظار تایید» (تایید شده و رد
    شده باز نیستند) و برای حکم کار یعنی وضعیت «باز» (بسته شده و لغو
    شده باز نیستند). پلاک بدون مورد باز → صفر. شمارش با
    equipment_id/زنجیره است (راوند ۵۱)، خروجی با کلید پلاک مثل قبل.
    """
    if not plates:
        return {}
    id_by_plate = _equipment_ids_for_plates(conn, plates)
    ids = list(id_by_plate.values())
    req: dict[str, int] = {}
    wo: dict[str, int] = {}
    if ids:
        placeholders = ",".join("?" for _ in ids)
        req = {r["equipment_id"]: r["n"] for r in conn.execute(
            "SELECT ev.equipment_id AS equipment_id, COUNT(*) AS n"
            " FROM repair_requests r"
            " JOIN evaluations ev ON ev.tracking = r.evaluation_id"
            f" WHERE ev.equipment_id IN ({placeholders})"
            " AND r.status = 'در انتظار تایید' GROUP BY ev.equipment_id",
            ids)}
        wo = {r["equipment_id"]: r["n"] for r in conn.execute(
            "SELECT ev.equipment_id AS equipment_id, COUNT(*) AS n"
            " FROM work_orders w"
            " JOIN repair_requests r ON r.tracking = w.request_id"
            " JOIN evaluations ev ON ev.tracking = r.evaluation_id"
            f" WHERE ev.equipment_id IN ({placeholders})"
            " AND w.status = 'باز' GROUP BY ev.equipment_id",
            ids)}
    return {plate: {"open_requests": req.get(id_by_plate.get(plate), 0),
                    "open_work_orders": wo.get(id_by_plate.get(plate), 0)}
            for plate in plates}


def _stage_map_for_plates(conn, plates: list[str]) -> dict[str, str]:
    """مرحله فعلی چند پلاک — با چهار کوئری دسته‌ای (ایندکس equipment_id).

    همان منطق ساده stageForPlate سمت فرانت‌اند: بدون ارزیابی → ثبت
    ارزیابی؛ خرابی بدون درخواست → ثبت خرابی؛ آخرین درخواست تاییدنشده →
    ثبت درخواست؛ درخواست تاییدشده بدون حکم کار → تایید درخواست؛ آخرین
    حکم کار بسته‌شده → ثبت ارزیابی؛ وگرنه ثبت حکم کار.
    """
    if not plates:
        return {}
    id_by_plate = _equipment_ids_for_plates(conn, plates)
    ids = list(id_by_plate.values())
    has_eval: set = set()
    has_fault: set = set()
    latest_req: dict = {}
    latest_wo: dict = {}
    if ids:
        placeholders = ",".join("?" for _ in ids)
        has_eval = {r["equipment_id"] for r in conn.execute(
            "SELECT equipment_id FROM evaluations"
            f" WHERE equipment_id IN ({placeholders})"
            " GROUP BY equipment_id", ids)}
        has_fault = {r["equipment_id"] for r in conn.execute(
            "SELECT ev.equipment_id AS equipment_id FROM faults f"
            " JOIN evaluations ev ON ev.tracking = f.evaluation_id"
            f" WHERE ev.equipment_id IN ({placeholders})"
            " GROUP BY ev.equipment_id", ids)}
        latest_req = {r["equipment_id"]: r["status"] for r in conn.execute(
            "SELECT ev.equipment_id AS equipment_id, r.status AS status"
            " FROM repair_requests r"
            " JOIN evaluations ev ON ev.tracking = r.evaluation_id"
            f" WHERE ev.equipment_id IN ({placeholders})"
            " AND r.rowid IN (SELECT MAX(r2.rowid) FROM repair_requests r2"
            "  JOIN evaluations ev2 ON ev2.tracking = r2.evaluation_id"
            f"  WHERE ev2.equipment_id IN ({placeholders})"
            "  GROUP BY ev2.equipment_id)",
            ids + ids)}
        latest_wo = {r["equipment_id"]: r["status"] for r in conn.execute(
            "SELECT ev.equipment_id AS equipment_id, w.status AS status"
            " FROM work_orders w"
            " JOIN repair_requests r ON r.tracking = w.request_id"
            " JOIN evaluations ev ON ev.tracking = r.evaluation_id"
            f" WHERE ev.equipment_id IN ({placeholders})"
            " AND w.rowid IN (SELECT MAX(w2.rowid) FROM work_orders w2"
            "  JOIN repair_requests r2 ON r2.tracking = w2.request_id"
            "  JOIN evaluations ev2 ON ev2.tracking = r2.evaluation_id"
            f"  WHERE ev2.equipment_id IN ({placeholders})"
            "  GROUP BY ev2.equipment_id)",
            ids + ids)}
    out: dict[str, str] = {}
    for plate in plates:
        equipment_id = id_by_plate.get(plate)
        if equipment_id not in has_eval:
            key = "evaluation"
        elif equipment_id not in has_fault and equipment_id not in latest_req:
            key = "evaluation"
        elif equipment_id in has_fault and equipment_id not in latest_req:
            key = "fault"
        elif latest_req.get(equipment_id) != "تایید شده":
            key = "repair_request"
        elif equipment_id not in latest_wo:
            key = "approval"
        elif latest_wo.get(equipment_id) == "بسته شده":
            key = "evaluation"
        else:
            key = "work_order"
        out[plate] = key
    return out


_OFFICIAL_PLATE_GLOB = "[0-9]*[0-9][0-9][0-9]-[0-9][0-9]"


def _list_vehicles_page(page: int, page_size: int, q: str | None):
    """یک صفحه تجهیز + تعداد کل — با جوین یگان، آمادگی/وضعیت و مرحله.

    راوند ۶۹ (وحید ۲۰۲۶-۱۲-۱۵): پلاک بدفرم حذف منطقی است — در لیست
    گاراژ/گرید نشان داده نمی‌شود و در تعداد کل هم نیست؛ رکورد در
    دیتابیس می‌ماند و با جستجوی دقیق همان پلاک پیدا می‌شود. قبلاً
    بدفرم‌ها آخر لیست می‌آمدند و مرتب‌سازی GLOB روی ۵۰۰ هزار ردیف
    هر صفحه را اسکن+سورت می‌کرد (گاراژ لود نمی‌شد). حالا فیلتر
    رسمی با ایندکس عبارتی idx_equipment_official و ترتیب فقط rowid.
    آمادگی/وضعیت از آخرین ارزیابی با یک جوین می‌آید (نه دو
    ساب‌کوئری همبسته)؛ مرحله/شمارش باز دسته‌ای و ارزان‌اند.
    """
    where, params = _equipment_search_where(q)
    official = f"e.plate GLOB '{_OFFICIAL_PLATE_GLOB}'"
    if where:
        # جستجوی دقیق پلاک بدفرم پیدایش می‌کند؛ جستجوی عمومی نه.
        variants = _search_variants((q or "").strip())
        exact = ",".join("?" for _ in variants)
        where = where + f" AND ({official} OR e.plate IN ({exact}))"
        params = params + variants
    else:
        where = f"WHERE {official}"
    with db.connect() as conn:
        if q:
            total = conn.execute(
                "SELECT COUNT(*) FROM equipment e "
                "LEFT JOIN units u ON u.code = e.unit_code " + where,
                params).fetchone()[0]
        else:
            total = conn.execute(
                "SELECT COUNT(*) FROM equipment e " + where,
                params).fetchone()[0]
        rows = conn.execute(
            "SELECT e.*, u.name AS unit_name, "
            "ev.readiness AS readiness, ev.status AS status "
            "FROM equipment e LEFT JOIN units u ON u.code = e.unit_code "
            "LEFT JOIN evaluations ev ON ev.rowid = ("
            "  SELECT MAX(ev2.rowid) FROM evaluations ev2"
            "  WHERE ev2.equipment_id = e.tracking) "
            + where + " ORDER BY e.rowid LIMIT ? OFFSET ?",
            params + [page_size, (page - 1) * page_size]).fetchall()
        records = [_record(r) for r in rows]
        stage_map = _stage_map_for_plates(conn, [r["plate"] for r in records])
        open_map = _open_counts_for_plates(conn, [r["plate"] for r in records])
        for record in records:
            key = stage_map.get(record["plate"], "evaluation")
            record["stage_key"] = key
            record["stage_name"] = _STAGE_NAMES[key]
            counts = open_map.get(record["plate"],
                                  {"open_requests": 0, "open_work_orders": 0})
            record["open_requests"] = counts["open_requests"]
            record["open_work_orders"] = counts["open_work_orders"]
    return page, page_size, total, records

def list_records_page(key: str, page: int = 1, page_size: int = 12,
                      q: str | None = None):
    """یک صفحه از رکوردهای یک ماژول + تعداد کل (راوند ۲۴).

    فقط همین صفحه خوانده می‌شود؛ قبلاً گرید/گاراژ کل جدول را می‌خواندند.
    برمی‌گرداند (page, page_size, total, records). q فقط برای تجهیزها
    (نام/پلاک/یگان)؛ برای بقیه ماژول‌ها نادیده گرفته می‌شود.
    """
    page, page_size = _clamp_page(page, page_size)
    table = _MODULE_TABLES[key]  # KeyError برای کلید نامعتبر
    if key == "equipment":
        return _list_vehicles_page(page, page_size, q)
    with db.connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if key in _CHILD_SELECTS:
            select, alias = _CHILD_SELECTS[key]
            rows = conn.execute(
                f"{select} ORDER BY {alias}.rowid LIMIT ? OFFSET ?",
                (page_size, (page - 1) * page_size)).fetchall()
        else:
            rows = conn.execute(
                f"SELECT * FROM {table} ORDER BY rowid LIMIT ? OFFSET ?",
                (page_size, (page - 1) * page_size)).fetchall()
    return page, page_size, total, [_record(r) for r in rows]


# ستون شناسه هر ماژول برای جزئیات یک رکورد (راوند ۲۸) — یگان و پرسنل
# ستون tracking ندارند؛ شناسه‌شان code است.
_RECORD_ID_COLUMNS = {
    "equipment": ("equipment", "tracking"),
    "inspections": ("inspections", "tracking"),
    "evaluations": ("evaluations", "tracking"),
    "faults": ("faults", "tracking"),
    "requests": ("repair_requests", "tracking"),
    "work_orders": ("work_orders", "tracking"),
    "fault_bank": ("fault_bank", "tracking"),
    "units": ("units", "code"),
    "garages": ("garages", "tracking"),
    "personnel": ("personnel", "code"),
}


def get_record(key: str, tracking_id: str) -> dict | None:
    """یک رکورد را مستقیم با شناسه‌اش برگردان — بدون خواندن کل جدول.

    قبلاً `record_detail` در api.py کل `list_fn()` ماژول را می‌ساخت و
    حلقه می‌زد تا یکی را پیدا کند (روی دموی ۵۰۰۰ تجهیز: جزئیات یک
    ارزیابی ۰٫۷ ثانیه؛ روی دیتابیس واقعی با ۶ میلیون ارزیابی چند
    ده ثانیه + گیگابایت JSON). حالا یک کوئری با ایندکس کلید اصلی
    (tracking یا code) — همان شکل رکورد `list_*`؛ برای تجهیزها همان
    DTO با نام یگان + آمادگی/وضعیت آخرین ارزیابی. شناسه ناشناس →
    None (مثل قبل ۴۰۴). مقایسه بدون توجه به بزرگی/کوچکی حروف، مثل قبل.
    """
    table, id_col = _RECORD_ID_COLUMNS[key]  # KeyError برای کلید نامعتبر
    tid = (tracking_id or "").strip()
    if not tid:
        return None
    with db.connect() as conn:
        if key == "equipment":
            row = conn.execute(
                "SELECT e.*, u.name AS unit_name FROM equipment e "
                "LEFT JOIN units u ON u.code = e.unit_code "
                "WHERE UPPER(e.tracking) = UPPER(?)",
                (tid,)).fetchone()
            if row is None:
                return None
            record = _record(row)
            latest = conn.execute(
                "SELECT readiness, status FROM evaluations"
                " WHERE equipment_id = ? ORDER BY rowid DESC LIMIT 1",
                (record["tracking"],)).fetchone()
            record["readiness"] = latest["readiness"] if latest else None
            record["status"] = latest["status"] if latest else None
            return record
        # نام جدول و ستون فقط از دیکشنری سفید می‌آیند، نه از ورودی کاربر.
        if key in _CHILD_SELECTS:
            select, alias = _CHILD_SELECTS[key]
            row = conn.execute(
                f"{select} WHERE UPPER({alias}.{id_col}) = UPPER(?)",
                (tid,)).fetchone()
        else:
            row = conn.execute(
                f"SELECT * FROM {table} WHERE UPPER({id_col}) = UPPER(?)",
                (tid,)).fetchone()
    if row is None:
        return None
    record = _record(row)
    # راوند ۵۴ (پیگیری): جزئیات درخواست حکم کارهایش را با وضعیت هر
    # کدام دارد؛ جزئیات حکم کار هم خرابی‌های خودش را.
    if key == "requests":
        record["work_orders"] = [
            {"tracking": w["tracking"], "status": w["status"],
             "shop": w.get("shop") or "", "garage_id": w.get("garage_id") or "",
             "date": w.get("date") or "", "end_date": w.get("end_date") or "",
             "fault_ids": fault_ids_for_work_order(w["tracking"])}
            for w in work_orders_for_request(record["tracking"])]
        record["fault_ids"] = fault_ids_for_request(record["tracking"])
    elif key == "work_orders":
        record["fault_ids"] = fault_ids_for_work_order(record["tracking"])
    return record


def vehicle_history(plate: str) -> dict | None:
    """تاریخچه کامل یک پلاک — DTO برای مودال گاراژ و لودر کانتکس چت.

    دیکشنری ساده برمی‌گرداند: تجهیز (با نام یگان + آمادگی/وضعیت آخرین
    ارزیابی + مرحله فعلی) + بازدیدها + ارزیابی‌ها + خرابی‌ها +
    درخواست‌ها + حکم‌کارهای همان پلاک. همه کوئری‌ها با ایندکس پلاک؛
    هیچ جدول کاملی خوانده نمی‌شود. پلاک ناشناس → None.
    """
    plate = (plate or "").strip()
    if not plate:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT e.*, u.name AS unit_name FROM equipment e "
            "LEFT JOIN units u ON u.code = e.unit_code WHERE e.plate = ?",
            (plate,)).fetchone()
        if row is None:
            return None
        vehicle = _record(row)
        latest = conn.execute(
            "SELECT readiness, status FROM evaluations"
            " WHERE equipment_id = ? ORDER BY rowid DESC LIMIT 1",
            (vehicle["tracking"],)).fetchone()
        vehicle["readiness"] = latest["readiness"] if latest else None
        vehicle["status"] = latest["status"] if latest else None
        stage_key = _stage_map_for_plates(conn, [plate]).get(plate, "evaluation")
        vehicle["stage_key"] = stage_key
        vehicle["stage_name"] = _STAGE_NAMES[stage_key]
        out: dict = {"vehicle": vehicle}
        for key in ("inspections", "evaluations", "faults",
                    "requests", "work_orders"):
            rows = conn.execute(
                _RECORDS_BY_EQUIPMENT.get(key)
                or (_INSP_SELECT + " WHERE i.equipment_id = ?"
                    " ORDER BY i.rowid"),
                (vehicle["tracking"],)).fetchall()
            out[key] = [_record(r) for r in rows]
    return out


def _archive_orphan_plate(conn, table: str, tracking: str,
                          plate: str) -> None:
    """پلاک ردیف بی‌تجهیز را آرشیو کن تا با همان پلاک پیدا شود."""
    conn.execute(
        "INSERT OR IGNORE INTO legacy_plate_orphans"
        " (table_name, tracking, plate) VALUES (?, ?, ?)",
        (table, tracking, plate))


# --- بازدید ---
def add_inspection(plate: str, subsystem: str, note: str = "", extra: dict | None = None) -> dict:
    """یک بازدید برای یک خودرو ثبت کن (با equipment_id؛ راوند ۵۱)."""
    vehicle = get_vehicle(plate)
    with db.lock:
        record = {
            "tracking": next_tracking("INSP"),
            "equipment_id": vehicle["tracking"] if vehicle else None,
            "plate": vehicle["plate"] if vehicle else normalize_plate(plate),
            "subsystem": subsystem,
            "note": note,
            "extra": _load_extra(_dump_extra(extra)),
        }
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO inspections"
                " (tracking, equipment_id, subsystem, note, extra_data)"
                " VALUES (?, ?, ?, ?, ?)",
                (record["tracking"], record["equipment_id"],
                 record["subsystem"], record["note"], _dump_extra(extra)),
            )
            if vehicle is None:
                _archive_orphan_plate(conn, "inspections",
                                      record["tracking"], record["plate"])
        return record


def get_inspection(tracking: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            _INSP_SELECT + " WHERE i.tracking = ?",
            (tracking.strip().upper(),)).fetchone()
    return _record(row) if row is not None else None


def list_inspections() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            _INSP_SELECT + " ORDER BY i.rowid").fetchall()
    return [_record(r) for r in rows]


# --- ارزیابی (می‌تواند بدون خرابی باشد) ---
# راوند ۱۶: بازدید جدا حذف شد؛ ارزیابی مستقیم بعد از تجهیز می‌آید و
# زیرمجموعه/توضیح/تاریخ را خودش دارد. inspection_id فقط برای داده‌های
# قدیمی است و دیگر لازم نیست.
def add_evaluation(plate: str, subsystem: str, summary: str, note: str = "",
                   date: str | None = None, created_by: str = "شما",
                   inspection_id: str = "", extra: dict | None = None) -> dict:
    """یک ارزیابی برای یک خودرو ثبت کن (قدم اول روال نت).

    از راوند ۵۱ ارزیابی با equipment_id به تجهیز وصل است، نه با متن
    پلاک؛ پلاک با هر شکلی که مدل بفرستد (ارقام فارسی، «ایران ۴۱»)
    اول به تجهیز resolve می‌شود و رابطه دیگر به شکل پلاک حساس نیست
    (ریشه باگ راوند ۵۰ همین کپی متنی بود). خودروی ناشناس: ارزیابی
    با equipment_id=NULL ثبت و پلاکش آرشیو می‌شود (مثل قبل گم نمی‌شود).
    """
    vehicle = get_vehicle(plate)
    canonical_plate = vehicle["plate"] if vehicle else normalize_plate(plate)
    with db.lock:
        record = {
            "tracking": next_tracking("EV"),
            "equipment_id": vehicle["tracking"] if vehicle else None,
            "plate": canonical_plate,
            "inspection_id": inspection_id.strip().upper() if inspection_id else "",
            "subsystem": subsystem,
            "note": note,
            "date": dates.or_today(date),
            "created_by": created_by or "شما",
            "readiness": 100,
            "status": "عملیاتی",
            "summary": summary,
            "extra": _load_extra(_dump_extra(extra)),
        }
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO evaluations"
                " (tracking, equipment_id, inspection_id, subsystem, note,"
                "  date, created_by, readiness, status, summary, extra_data)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (record["tracking"], record["equipment_id"],
                 record["inspection_id"] or None,
                 record["subsystem"], record["note"], record["date"],
                 record["created_by"], record["readiness"], record["status"],
                 record["summary"], _dump_extra(extra)),
            )
            if vehicle is None:
                _archive_orphan_plate(conn, "evaluations",
                                      record["tracking"], record["plate"])
        return record


def get_evaluation(tracking: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            _EV_SELECT + " WHERE ev.tracking = ?",
            (tracking.strip().upper(),)).fetchone()
    return _record(row) if row is not None else None


def list_evaluations() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(_EV_SELECT + " ORDER BY ev.rowid").fetchall()
    return [_record(r) for r in rows]



_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _plate_variants(plate: str) -> list[str]:
    """شکل‌های مختلف یک پلاک برای خواندن ردیف‌های قدیمی.

    ارزیابی‌هایی که قبل از راوند ۵۰ با پلاک خام مدل ذخیره شده‌اند
    (ارقام فارسی، شکل «ایران ۴۱»، بی‌خط) با پلاک کانونی خودرو جور
    نمی‌شدند و مرحله آن‌ها را نمی‌دید. خواندن با همه شکل‌ها آن
    ردیف‌ها را هم پیدا می‌کند؛ نوشتن از این به بعد کانونی است.
    """
    raw = (plate or "").strip()
    canon = normalize_plate(raw)
    variants = {raw, canon, canon.replace("-", "")}
    fa = canon.translate(_FA_DIGITS)
    variants.add(fa)
    variants.add(fa.replace("-", ""))
    match = re.match(r"^(.*)-(\d{2})$", canon)
    if match:
        variants.add(f"{match.group(1)}-ایران {match.group(2)}")
        variants.add(f"{match.group(1)} ایران {match.group(2)}")
        fa_head, _, fa_tail = fa.rpartition("-")
        variants.add(f"{fa_head}-ایران {fa_tail}")
        variants.add(f"{fa_head} ایران {fa_tail}")
    return [v for v in variants if v]


def _plate_in_clause(plate: str) -> tuple[str, list[str]]:
    variants = _plate_variants(plate)
    return ",".join("?" * len(variants)), variants

def evaluations_for_plate(plate: str) -> list[dict]:
    """ارزیابی‌های یک پلاک، به ترتیب ثبت — با ایندکس equipment_id.

    پلاک یک بار دم در به تجهیز resolve می‌شود (هر شکلی از پلاک:
    ارقام فارسی، «ایران NN»، بی‌خط) و بعد فقط ارزیابی‌های همان
    تجهیز خوانده می‌شوند؛ قبلاً workflow.current_stage همه ارزیابی‌ها
    (۶ میلیون ردیف) را می‌خواند (راوند ۲۹). پلاک بی‌تجهیز: ارزیابی‌های
    یتیم قدیمی با پلاک آرشیوشده (همه شکل‌هایش) پیدا می‌شوند.
    """
    vehicle = get_vehicle(plate)
    with db.connect() as conn:
        if vehicle is not None:
            rows = conn.execute(
                _EV_SELECT + " WHERE ev.equipment_id = ? ORDER BY ev.rowid",
                (vehicle["tracking"],)).fetchall()
        else:
            clause, variants = _plate_in_clause(plate)
            rows = conn.execute(
                _EV_SELECT + f" WHERE o.plate IN ({clause})"
                " ORDER BY ev.rowid", variants).fetchall()
    return [_record(r) for r in rows]


# --- دسته خرابی و آمادگی تجهیز (راوند ۱۹؛ اصلاح: تاثیر را مدل تعیین می‌کند) ---
# هر خرابی یک دسته و یک تاثیر دارد: دسته را مدل از روی شرح کاربر قضاوت
# می‌کند و تاثیر (چند درصد از آمادگی کم شود، ۰ تا ۱۰۰) را هم خودش از روی
# اینکه خرابی روی کدام جزء است تعیین می‌کند (گیربکس/ترمز/موتور = حیاتی و
# تاثیر زیاد؛ چراغ/بوق/بدنه = کم‌اهمیت و تاثیر کم). بانک خرابی دسته و
# تاثیر را به خاطر می‌سپارد تا دفعه بعد همان خرابی همان‌ها را بگیرد.
# تاثیر هیچ‌وقت از روی دسته حساب نمی‌شود — عدد ثابتِ هر دسته (۵/۲۰/۵۰)
# میان‌بر اشتباه راوند ۱۹ بود و در اصلاح حذف شد.
# اگر حتی یک خرابی «غیر عملیاتی» باز باشد، آمادگی حداکثر ۲۹٪ می‌شود.
NON_OPERATIONAL_READINESS_CAP = 29
_SEVERITY_ORDER: dict[str, int] = {
    "عملیاتی": 0,
    "عملیاتی مشروط": 1,
    "غیر عملیاتی": 2,
}
_SEVERITIES = frozenset(_SEVERITY_ORDER)


def _clean_severity(severity: str | None) -> str | None:
    """دسته خرابی را یکنواخت کن؛ اگر معتبر نبود None بده."""
    clean = _normalize_name(severity) if severity else ""
    return clean if clean in _SEVERITIES else None


def _clean_impact(impact) -> int | None:
    """تاثیر را به عدد ۰ تا ۱۰۰ برگردان؛ اگر عدد نبود None بده."""
    try:
        value = int(impact)
    except (TypeError, ValueError):
        return None
    return value if 0 <= value <= 100 else None


def latest_evaluation_for_plate(plate: str) -> dict | None:
    """آخرین ارزیابی یک پلاک (بیشترین rowid)؛ اگر نداشت None."""
    vehicle = get_vehicle(plate)
    with db.connect() as conn:
        if vehicle is not None:
            row = conn.execute(
                _EV_SELECT + " WHERE ev.equipment_id = ?"
                " ORDER BY ev.rowid DESC LIMIT 1",
                (vehicle["tracking"],)).fetchone()
        else:
            clause, variants = _plate_in_clause(plate)
            row = conn.execute(
                _EV_SELECT + f" WHERE o.plate IN ({clause})"
                " ORDER BY ev.rowid DESC LIMIT 1", variants).fetchone()
    return _record(row) if row is not None else None


def latest_readiness_by_plate() -> dict[str, dict]:
    """آخرین آمادگی و وضعیت هر پلاک، با یک کوئری.

    وضعیت فعلی تجهیز از آخرین ارزیابی‌اش خوانده می‌شود؛ خودروی بدون
    ارزیابی در نقشه نیست (آمادگی‌اش None است).
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT e.plate AS plate, ev.readiness AS readiness,"
            " ev.status AS status FROM evaluations ev"
            " JOIN equipment e ON e.tracking = ev.equipment_id"
            " WHERE ev.rowid IN (SELECT MAX(rowid) FROM evaluations"
            "  WHERE equipment_id IS NOT NULL GROUP BY equipment_id)"
        ).fetchall()
    return {r["plate"]: {"readiness": r["readiness"], "status": r["status"]}
            for r in rows}


def latest_readiness_for_plate(plate: str) -> dict:
    """آمادگی و وضعیت آخرین ارزیابی یک پلاک؛ اگر ارزیابی نداشت {} (راوند ۲۹).

    همان کوئری ایندکس‌دار get_vehicle است، بدون خواندن رکورد خودرو —
    برای خلاصه وضعیت کانتکس که فقط همین دو عدد را می‌خواهد.
    """
    vehicle = get_vehicle(plate)
    if vehicle is None:
        return {}
    with db.connect() as conn:
        row = conn.execute(
            "SELECT readiness, status FROM evaluations"
            " WHERE equipment_id = ? ORDER BY rowid DESC LIMIT 1",
            (vehicle["tracking"],),
        ).fetchone()
    return {"readiness": row["readiness"], "status": row["status"]} if row is not None else {}


def plate_counts(plate: str) -> dict:
    """تعداد رکوردهای یک پلاک در هر جدول + درخواست‌های در انتظار تایید.

    پنج COUNT(*) ایندکس‌دار روی equipment_id/زنجیره همان تجهیز؛ قبلاً
    خلاصه وضعیت کانتکس چهار جدول کامل (میلیون‌ها ردیف) را می‌خواند و
    در پایتون می‌شمرد (راوند ۲۹). پلاک بی‌تجهیز: ردیف‌های یتیم قدیمی
    با پلاک آرشیوشده شمرده می‌شوند.
    """
    plate = (plate or "").strip()
    counts = {"evaluations": 0, "faults": 0, "requests": 0,
              "work_orders": 0, "pending_requests": 0}
    if not plate:
        return counts
    vehicle = get_vehicle(plate)
    with db.connect() as conn:
        if vehicle is not None:
            equipment_id = vehicle["tracking"]
            counts["evaluations"] = conn.execute(
                "SELECT COUNT(*) FROM evaluations WHERE equipment_id = ?",
                (equipment_id,)).fetchone()[0]
            counts["faults"] = conn.execute(
                "SELECT COUNT(*) FROM faults f"
                " JOIN evaluations ev ON ev.tracking = f.evaluation_id"
                " WHERE ev.equipment_id = ?",
                (equipment_id,)).fetchone()[0]
            counts["requests"] = conn.execute(
                "SELECT COUNT(*) FROM repair_requests r"
                " JOIN evaluations ev ON ev.tracking = r.evaluation_id"
                " WHERE ev.equipment_id = ?",
                (equipment_id,)).fetchone()[0]
            counts["work_orders"] = conn.execute(
                "SELECT COUNT(*) FROM work_orders w"
                " JOIN repair_requests r ON r.tracking = w.request_id"
                " JOIN evaluations ev ON ev.tracking = r.evaluation_id"
                " WHERE ev.equipment_id = ?",
                (equipment_id,)).fetchone()[0]
            counts["pending_requests"] = conn.execute(
                "SELECT COUNT(*) FROM repair_requests r"
                " JOIN evaluations ev ON ev.tracking = r.evaluation_id"
                " WHERE ev.equipment_id = ?"
                " AND r.status = 'در انتظار تایید'",
                (equipment_id,)).fetchone()[0]
        else:
            clause, variants = _plate_in_clause(plate)
            counts["evaluations"] = conn.execute(
                "SELECT COUNT(*) FROM evaluations ev"
                " JOIN legacy_plate_orphans o"
                "  ON o.table_name = 'evaluations'"
                " AND o.tracking = ev.tracking"
                f" WHERE o.plate IN ({clause})", variants).fetchone()[0]
            counts["faults"] = conn.execute(
                "SELECT COUNT(*) FROM faults f"
                " LEFT JOIN legacy_plate_orphans o"
                "  ON o.table_name = 'faults' AND o.tracking = f.tracking"
                " LEFT JOIN legacy_plate_orphans oe"
                "  ON oe.table_name = 'evaluations'"
                " AND oe.tracking = f.evaluation_id"
                f" WHERE o.plate IN ({clause}) OR oe.plate IN ({clause})",
                variants + variants).fetchone()[0]
            counts["requests"] = conn.execute(
                "SELECT COUNT(*) FROM repair_requests r"
                " LEFT JOIN legacy_plate_orphans o"
                "  ON o.table_name = 'repair_requests'"
                " AND o.tracking = r.tracking"
                " LEFT JOIN legacy_plate_orphans oe"
                "  ON oe.table_name = 'evaluations'"
                " AND oe.tracking = r.evaluation_id"
                f" WHERE o.plate IN ({clause}) OR oe.plate IN ({clause})",
                variants + variants).fetchone()[0]
            counts["work_orders"] = conn.execute(
                "SELECT COUNT(*) FROM work_orders w"
                " LEFT JOIN repair_requests r ON r.tracking = w.request_id"
                " LEFT JOIN legacy_plate_orphans o"
                "  ON o.table_name = 'work_orders'"
                " AND o.tracking = w.tracking"
                " LEFT JOIN legacy_plate_orphans oe"
                "  ON oe.table_name = 'evaluations'"
                " AND oe.tracking = r.evaluation_id"
                f" WHERE o.plate IN ({clause}) OR oe.plate IN ({clause})",
                variants + variants).fetchone()[0]
            counts["pending_requests"] = conn.execute(
                "SELECT COUNT(*) FROM repair_requests r"
                " LEFT JOIN legacy_plate_orphans o"
                "  ON o.table_name = 'repair_requests'"
                " AND o.tracking = r.tracking"
                " LEFT JOIN legacy_plate_orphans oe"
                "  ON oe.table_name = 'evaluations'"
                " AND oe.tracking = r.evaluation_id"
                f" WHERE (o.plate IN ({clause}) OR oe.plate IN ({clause}))"
                " AND r.status = 'در انتظار تایید'",
                variants + variants).fetchone()[0]
    return counts


def recompute_evaluation_readiness(evaluation_id: str) -> dict | None:
    """آمادگی و وضعیت یک ارزیابی را از روی خرابی‌های «باز»اش از اول حساب کن.

    آمادگی = ۱۰۰ منهای مجموع تاثیر خرابی‌های باز (کف صفر)؛ اگر حتی یک
    خرابی «غیر عملیاتی» باز باشد، آمادگی حداکثر ۲۹٪ می‌شود. وضعیت =
    بدترین دسته در میان خرابی‌های باز؛ بدون خرابی باز، ۱۰۰٪ و «عملیاتی».
    روی ارزیابیِ منبع (قدیمی) صدا زده نمی‌شود: آن ارزیابی عکسِ لحظه
    ثبت است و دست نمی‌خورد — وضعیت فعلی همیشه در آخرین ارزیابی است.
    """
    evaluation = get_evaluation(evaluation_id)
    if evaluation is None:
        return None
    open_faults = [f for f in faults_for_evaluation(evaluation["tracking"])
                   if f.get("status", "باز") == "باز"]
    readiness = 100
    status = "عملیاتی"
    for fault in open_faults:
        severity = _clean_severity(fault.get("severity")) or "عملیاتی"
        impact = _clean_impact(fault.get("impact"))
        readiness -= impact if impact is not None else 5
        if _SEVERITY_ORDER[severity] > _SEVERITY_ORDER[status]:
            status = severity
    readiness = max(0, readiness)
    if status == "غیر عملیاتی":
        readiness = min(readiness, NON_OPERATIONAL_READINESS_CAP)
    with db.lock:
        with db.connect() as conn:
            conn.execute(
                "UPDATE evaluations SET readiness = ?, status = ? WHERE tracking = ?",
                (readiness, status, evaluation["tracking"]),
            )
    return {"tracking": evaluation["tracking"],
            "readiness": readiness, "status": status}


# --- خرابی (قدم جدا، وصل به یک ارزیابی) ---
def add_fault(evaluation_id: str, description: str, subsystem: str = "",
              bank_id: str = "", severity: str | None = None,
              impact=None, extra: dict | None = None) -> dict:
    """یک خرابی برای یک ارزیابی ثبت کن؛ وضعیت اول: «باز».

    bank_id: ردیف بانک خرابی که این خرابی از آن آمده (اگر از بانک
    انتخاب شده باشد)؛ اگر خرابی جدید است، workflow اول آن را در بانک
    ثبت می‌کند و بعد bank_id را می‌دهد.

    severity: دسته خرابی («عملیاتی» / «عملیاتی مشروط» / «غیر عملیاتی») —
    قضاوت مدل از روی شرح کاربر. impact: تاثیر خرابی روی آمادگی (۰ تا ۱۰۰) —
    قضاوت مدل از روی اینکه خرابی روی کدام جزء است. اگر ردیف بانک دسته یا
    تاثیر داشته باشد، بانک می‌برد (بانک حافظه دسته‌بندی است)؛ اگر ردیف بانک
    چیزی نداشت (ردیف قدیمی)، مقدار داده‌شده هم در خرابی و هم در بانک
    ذخیره می‌شود. اگر هیچ‌کدام نبود، دسته «عملیاتی» و تاثیر ۵٪ پیش‌فرض است.
    بعد از ثبت، آمادگی و وضعیت ارزیابیِ مادر از اول حساب می‌شود و در
    رکورد برمی‌گردد (evaluation_readiness / evaluation_status).
    """
    with db.lock:
        evaluation = get_evaluation(evaluation_id)
        if evaluation is None:
            raise ValueError(f"ارزیابی {evaluation_id} وجود ندارد؛ خرابی بدون ارزیابی ثبت نمی‌شود.")
        if not (description or "").strip():
            raise ValueError("شرح خرابی نمی‌تواند خالی باشد.")
        if impact is not None and _clean_impact(impact) is None:
            raise ValueError("impact باید عدد صحیح بین ۰ تا ۱۰۰ باشد.")
        bank_entry = get_fault_bank_entry(bank_id) if bank_id else None
        if bank_id and bank_entry is None:
            raise ValueError(f"ردیف بانک خرابی {bank_id} وجود ندارد.")
        bank_severity = (_clean_severity(bank_entry.get("severity"))
                         if bank_entry else None)
        bank_impact = (_clean_impact(bank_entry.get("impact"))
                       if bank_entry else None)
        passed_severity = _clean_severity(severity)
        passed_impact = _clean_impact(impact)
        effective_severity = bank_severity or passed_severity or "عملیاتی"
        if bank_impact is not None:
            effective_impact = bank_impact
        elif passed_impact is not None:
            effective_impact = passed_impact
        else:
            effective_impact = 5
        if bank_entry is not None and (bank_severity is None or bank_impact is None):
            with db.connect() as conn:
                conn.execute(
                    "UPDATE fault_bank SET severity = COALESCE(severity, ?),"
                    " impact = COALESCE(impact, ?) WHERE tracking = ?",
                    (effective_severity, effective_impact, bank_entry["tracking"]),
                )
        record = {
            "tracking": next_tracking("FLT"),
            "evaluation_id": evaluation_id.strip().upper(),
            "plate": evaluation["plate"] if evaluation else "",
            "description": description,
            "subsystem": subsystem,
            "status": "باز",
            "severity": effective_severity,
            "impact": effective_impact,
            "bank_id": bank_id.strip().upper() if bank_id else "",
            "extra": _load_extra(_dump_extra(extra)),
        }
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO faults"
                " (tracking, evaluation_id, description, subsystem,"
                "  status, severity, impact, bank_id, extra_data)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (record["tracking"], record["evaluation_id"],
                 record["description"], record["subsystem"], record["status"],
                 record["severity"], record["impact"], record["bank_id"],
                 _dump_extra(extra)),
            )
        refreshed = recompute_evaluation_readiness(evaluation_id)
        record["evaluation_readiness"] = refreshed["readiness"] if refreshed else 100
        record["evaluation_status"] = refreshed["status"] if refreshed else "عملیاتی"
        return record


def set_fault_status(tracking: str, status: str) -> dict | None:
    """وضعیت یک خرابی را عوض کن («باز» / «رفع شده» / «منتقل شده»).

    خرابی هیچ‌وقت پاک نمی‌شود؛ فقط وضعیتش عوض می‌شود تا تاریخچه بماند.
    """
    with db.lock:
        record = get_fault(tracking)
        if record is None:
            return None
        with db.connect() as conn:
            conn.execute(
                "UPDATE faults SET status = ? WHERE tracking = ?",
                (status, tracking.strip().upper()),
            )
        record["status"] = status
        return record


def open_faults_for_evaluation(evaluation_id: str) -> list[dict]:
    """خرابی‌های باز یک ارزیابی را برگردان (وضعیت «باز»)."""
    return [f for f in faults_for_evaluation(evaluation_id)
            if f.get("status", "باز") == "باز"]


def get_fault(tracking: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            _FAULT_SELECT + " WHERE f.tracking = ?",
            (tracking.strip().upper(),)).fetchone()
    return _record(row) if row is not None else None


def list_faults() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(_FAULT_SELECT + " ORDER BY f.rowid").fetchall()
    return [_record(r) for r in rows]


def faults_for_evaluation(evaluation_id: str) -> list[dict]:
    """خرابی‌های یک ارزیابی را برگردان."""
    with db.connect() as conn:
        rows = conn.execute(
            _FAULT_SELECT + " WHERE f.evaluation_id = ? ORDER BY f.rowid",
            (evaluation_id.strip().upper(),),
        ).fetchall()
    return [_record(r) for r in rows]


def open_faults_for_plate(plate: str) -> list[dict]:
    """خرابی‌های «باز» یک پلاک، به ترتیب ثبت — از زنجیره equipment_id."""
    vehicle = get_vehicle(plate)
    with db.connect() as conn:
        if vehicle is not None:
            rows = conn.execute(
                _FAULT_SELECT + " WHERE ev.equipment_id = ?"
                " AND f.status = 'باز' ORDER BY f.rowid",
                (vehicle["tracking"],)).fetchall()
        else:
            clause, variants = _plate_in_clause(plate)
            rows = conn.execute(
                _FAULT_SELECT
                + f" WHERE (o.plate IN ({clause})"
                f" OR oe.plate IN ({clause}))"
                " AND f.status = 'باز' ORDER BY f.rowid",
                variants + variants).fetchall()
    return [_record(r) for r in rows]


# --- درخواست تعمیراتی ---
def add_repair_request(evaluation_id: str, fault_id: str = "", description: str = "",
                       date: str | None = None, created_by: str = "شما",
                       extra: dict | None = None) -> dict:
    """یک درخواست تعمیراتی ثبت کن؛ وضعیت اول: در انتظار تایید.

    fault_id: اولین خرابی درخواست (برای سازگاری با داده‌های قدیمی)؛
    لیست کامل خرابی‌ها در جدول request_faults است و با
    add_request_faults ثبت می‌شود.
    """
    with db.lock:
        evaluation = get_evaluation(evaluation_id)
        if evaluation is None:
            raise ValueError(f"ارزیابی {evaluation_id} وجود ندارد؛ درخواست بدون ارزیابی ثبت نمی‌شود.")
        record = {
            "tracking": next_tracking("REQ"),
            "evaluation_id": evaluation_id.strip().upper(),
            "fault_id": fault_id.strip().upper() if fault_id else "",
            "plate": evaluation["plate"] if evaluation else "",
            "description": description,
            "status": "در انتظار تایید",
            "date": dates.or_today(date),
            "created_by": created_by or "شما",
            "extra": _load_extra(_dump_extra(extra)),
        }
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO repair_requests"
                " (tracking, evaluation_id, fault_id, description,"
                "  status, date, created_by, extra_data)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (record["tracking"], record["evaluation_id"], record["fault_id"],
                 record["description"], record["status"],
                 record["date"], record["created_by"], _dump_extra(extra)),
            )
        return record


# --- خرابی‌های یک درخواست (چندخرابی) ---
def add_request_faults(request_id: str, fault_ids: list[str]) -> list[str]:
    """خرابی‌ها را به یک درخواست وصل کن؛ لیست ثبت‌شده را برگردان."""
    with db.lock:
        clean = list(dict.fromkeys(f.strip().upper() for f in (fault_ids or []) if (f or "").strip()))
        with db.connect() as conn:
            request = conn.execute(
                "SELECT evaluation_id FROM repair_requests WHERE tracking = ?",
                (request_id.strip().upper(),),
            ).fetchone()
            if request is None:
                raise ValueError(f"درخواست {request_id} وجود ندارد.")
            for fault_id in clean:
                fault = conn.execute(
                    "SELECT evaluation_id, status FROM faults WHERE tracking = ?", (fault_id,)
                ).fetchone()
                if fault is None or fault["evaluation_id"] != request["evaluation_id"]:
                    raise ValueError(f"خرابی {fault_id} متعلق به ارزیابی این درخواست نیست.")
                if fault["status"] != "باز":
                    raise ValueError(f"خرابی {fault_id} باز نیست و به درخواست وصل نمی‌شود.")
            for fault_id in clean:
                conn.execute(
                    "INSERT OR IGNORE INTO request_faults (request_id, fault_id)"
                    " VALUES (?, ?)",
                    (request_id.strip().upper(), fault_id),
                )
        return clean


def fault_ids_for_request(request_id: str) -> list[str]:
    """شماره رهگیری خرابی‌های یک درخواست را برگردان."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT fault_id FROM request_faults WHERE request_id = ? ORDER BY rowid",
            (request_id.strip().upper(),),
        ).fetchall()
    ids = [row[0] for row in rows]
    if ids:
        return ids
    # داده‌های قدیمی واسط ندارند؛ fault_id تکی درخواست را بده.
    request = get_request(request_id)
    if request is not None and request.get("fault_id"):
        return [request["fault_id"]]
    return []


def faults_for_request(request_id: str) -> list[dict]:
    """رکورد خرابی‌های یک درخواست را برگردان."""
    faults = []
    for fault_id in fault_ids_for_request(request_id):
        fault = get_fault(fault_id)
        if fault is not None:
            faults.append(fault)
    return faults


def is_fault_requested(fault_id: str) -> bool:
    """آیا این خرابی به درخواستی وصل شده؟ (راوند ۲۹).

    هم واسط چندخرابی (request_faults) و هم ستون تکی قدیمی
    (repair_requests.fault_id) چک می‌شوند؛ هر دو ایندکس دارند.
    قبلاً برای همین سوال همه درخواست‌ها (۳ میلیون ردیف) خوانده می‌شدند.
    """
    fault_id = (fault_id or "").strip().upper()
    if not fault_id:
        return False
    with db.connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM request_faults WHERE fault_id = ? LIMIT 1",
            (fault_id,)).fetchone()
        if row is not None:
            return True
        row = conn.execute(
            "SELECT 1 FROM repair_requests WHERE fault_id = ? LIMIT 1",
            (fault_id,)).fetchone()
        return row is not None


def get_request(tracking: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            _REQ_SELECT + " WHERE r.tracking = ?",
            (tracking.strip().upper(),)).fetchone()
    return _record(row) if row is not None else None


def list_requests() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(_REQ_SELECT + " ORDER BY r.rowid").fetchall()
    return [_record(r) for r in rows]


def requests_for_plate(plate: str) -> list[dict]:
    """درخواست‌های یک پلاک، به ترتیب ثبت — از زنجیره equipment_id."""
    vehicle = get_vehicle(plate)
    with db.connect() as conn:
        if vehicle is not None:
            rows = conn.execute(
                _REQ_SELECT + " WHERE ev.equipment_id = ? ORDER BY r.rowid",
                (vehicle["tracking"],)).fetchall()
        else:
            clause, variants = _plate_in_clause(plate)
            rows = conn.execute(
                _REQ_SELECT
                + f" WHERE o.plate IN ({clause})"
                f" OR oe.plate IN ({clause}) ORDER BY r.rowid",
                variants + variants).fetchall()
    return [_record(r) for r in rows]


def requests_for_evaluation(evaluation_id: str) -> list[dict]:
    """درخواست‌های یک ارزیابی — با ایندکس evaluation_id (راوند ۲۹).

    قبلاً _requested_fault_ids_for_evaluation همه درخواست‌ها را می‌خواند.
    """
    with db.connect() as conn:
        rows = conn.execute(
            _REQ_SELECT + " WHERE r.evaluation_id = ? ORDER BY r.rowid",
            (evaluation_id.strip().upper(),),
        ).fetchall()
    return [_record(r) for r in rows]


def confirm_pending_confirmation(confirmation_id: str, confirmed: bool) -> dict | None:
    """تایید/رد تاییدیه و در صورت تایید ساخت درخواست را اتمیک انجام بده."""
    with db.lock:
        pending = get_pending_confirmation(confirmation_id)
        if pending is None:
            return None
        extra = dict(pending.get("extra") or {})
        request_record = None
        if confirmed:
            request_id = next_tracking("REQ")
            request_date = dates.or_today(extra.pop("date", None))
            created_by = extra.pop("created_by", "شما") or "شما"
            fault_ids = pending.get("fault_ids") or ([pending["fault_id"]] if pending.get("fault_id") else [])
            with db.connect() as conn:
                current = conn.execute(
                    "SELECT * FROM pending_confirmations WHERE confirmation_id = ?",
                    (confirmation_id.strip().upper(),),
                ).fetchone()
                if current is None:
                    return None
                for fault_id in fault_ids:
                    row = conn.execute(
                        "SELECT evaluation_id FROM faults WHERE tracking = ?", (fault_id,)
                    ).fetchone()
                    if row is None or row["evaluation_id"] != pending["evaluation_id"]:
                        raise ValueError(f"خرابی {fault_id} دیگر متعلق به این ارزیابی نیست؛ تاییدیه حفظ شد.")
                conn.execute(
                    "INSERT INTO repair_requests"
                    " (tracking, evaluation_id, fault_id, description, status, date, created_by, extra_data)"
                    # تایید در مودال یعنی هم ثبت درخواست هم تایید آن
                    # (قانون وحید ۲۰۲۶-۱۲-۱۴)؛ تایید دوباره لازم نیست و
                    # قدم بعدی مستقیم حکم کار است.
                    " VALUES (?, ?, ?, ?, 'تایید شده', ?, ?, ?)",
                    (request_id, pending["evaluation_id"], pending.get("fault_id") or "",
                     pending.get("description") or "", request_date,
                     created_by, _dump_extra(extra)),
                )
                for fault_id in fault_ids:
                    conn.execute(
                        "INSERT OR IGNORE INTO request_faults (request_id, fault_id) VALUES (?, ?)",
                        (request_id, fault_id),
                    )
                conn.execute("DELETE FROM pending_confirmations WHERE confirmation_id = ?",
                             (confirmation_id.strip().upper(),))
            request_record = {
                "tracking": request_id, "evaluation_id": pending["evaluation_id"],
                "fault_id": pending.get("fault_id") or "", "plate": pending["plate"],
                "description": pending.get("description") or "", "status": "تایید شده",
                "date": request_date, "created_by": created_by, "extra": extra,
            }
        else:
            with db.connect() as conn:
                conn.execute("DELETE FROM pending_confirmations WHERE confirmation_id = ?",
                             (confirmation_id.strip().upper(),))
        return {"pending": pending, "request": request_record, "confirmed": bool(confirmed)}


def complete_work_order_and_rollover(tracking: str, end_date: str | None = None) -> dict | None:
    """حکم کار را ببند؛ فقط خرابی‌های خودش رفع و باقی‌مانده‌ها منتقل شوند.

    راوند ۵۴ (قانون وحید): با اتمام هر حکم کار فقط خرابی‌های همان
    حکم «رفع شده» می‌شوند و یک ارزیابی سیستمی تازه ثبت می‌شود که
    خرابی‌های بازِ باقی‌مانده تویش هستند (خرابی‌های این حکم تویش
    نیستند)؛ آمادگی و وضعیت عملیاتی از روی همان‌ها حساب می‌شود.
    خرابی‌های باقی‌مانده مثل قبل کپی می‌شوند و ردیف قدیمی‌شان
    «منتقل شده» می‌شود، ولی اتصال‌هایشان (request_faults و
    work_order_faults حکم‌های دیگر) به ردیف تازه منتقل می‌شود تا
    پیگیری درخواست و حکم‌های باز دیگر قطع نشود.
    درخواست وقتی «اتمام شده» می‌شود که همه خرابی‌هایش رفع شده و
    هیچ حکم کار بازی نداشته باشد؛ تا آن وقت «در حال انجام» می‌ماند
    (خرابی حکم لغوشده هم تا صدور و اتمام حکم تازه، درخواست را نگه
    می‌دارد).
    حکم قدیمی بدون اتصال خرابی (قبل از بک‌فیل راوند ۵۴) رفتار قبلی
    را دارد: همه خرابی‌های درخواستش رفع می‌شوند.
    """
    with db.lock:
        order = get_work_order(tracking)
        if order is None or order.get("status") in ("بسته شده", "لغو شده"):
            return None
        request = get_request(order["request_id"])
        if request is None:
            raise ValueError("درخواست متصل به حکم کار پیدا نشد؛ حکم کار بسته نشد.")
        if request.get("status") not in ("تایید شده", "در حال انجام"):
            raise ValueError("درخواست حکم کار تایید نشده است؛ حکم کار بسته نشد.")
        evaluation = get_evaluation(request["evaluation_id"])
        if evaluation is None:
            raise ValueError("ارزیابی درخواست پیدا نشد؛ حکم کار بسته نشد.")
        linked_ids = fault_ids_for_work_order(order["tracking"])
        # حکم بدون اتصال = داده قدیمی؛ رفتار قبلی: همه خرابی‌های درخواست.
        fixed_ids = linked_ids or fault_ids_for_request(request["tracking"])
        # ارزیابی‌هایی که خرابی بازشان باید به ارزیابی سیستمی بیاید:
        # ارزیابی درخواست، ارزیابی خرابی‌های همین حکم (بعد از اولین
        # انتقال، خرابی‌ها در ارزیابی سیستمی قبلی‌اند) و آخرین
        # ارزیابی خودرو (آمادگی فعلی از آن خوانده می‌شود). خرابی باز
        # ارزیابی‌های قدیمی‌ترِ بی‌ربط عمدا نمی‌آید تا ناگهان در
        # آمادگی ظاهر نشود.
        source_evaluation_ids = {evaluation["tracking"]}
        for fault_id in fixed_ids:
            fault = get_fault(fault_id)
            if fault is not None:
                source_evaluation_ids.add(fault["evaluation_id"])
        plate = order.get("plate") or request.get("plate") or ""
        if plate:
            latest = latest_evaluation_for_plate(plate)
            if latest is not None:
                source_evaluation_ids.add(latest["tracking"])
        # شناسه‌ها پیش از باز کردن تراکنش اصلی و زیر همان قفل سراسری تخصیص می‌یابند.
        end = dates.or_today(end_date)
        new_evaluation_id = next_tracking("EV")
        with db.connect() as conn:
            current = conn.execute("SELECT status FROM work_orders WHERE tracking = ?",
                                   (order["tracking"],)).fetchone()
            if current is None or current["status"] in ("بسته شده", "لغو شده"):
                return None
            if fixed_ids:
                placeholders = ",".join("?" for _ in fixed_ids)
                conn.execute(f"UPDATE faults SET status = 'رفع شده' WHERE tracking IN ({placeholders})", tuple(fixed_ids))
            placeholders = ",".join("?" for _ in source_evaluation_ids)
            remaining_rows = conn.execute(
                f"SELECT * FROM faults WHERE evaluation_id IN ({placeholders})"
                " AND status = 'باز' ORDER BY rowid",
                tuple(source_evaluation_ids),
            ).fetchall()
            remaining = [dict(row) for row in remaining_rows]
            readiness = 100
            status = "عملیاتی"
            for fault in remaining:
                impact = _clean_impact(fault.get("impact"))
                readiness -= impact if impact is not None else 5
                severity = _clean_severity(fault.get("severity")) or "عملیاتی"
                if _SEVERITY_ORDER[severity] > _SEVERITY_ORDER[status]:
                    status = severity
            readiness = max(0, readiness)
            if status == "غیر عملیاتی":
                readiness = min(readiness, NON_OPERATIONAL_READINESS_CAP)
            # شناسه‌های FLT هم در همین قفل تخصیص می‌یابند؛ برای جلوگیری از
            # چند اتصال داخل تراکنش، شمارنده را قبل از INSERT محاسبه می‌کنیم.
            new_fault_ids = [next_tracking("FLT") for _ in remaining]
            conn.execute(
                "UPDATE work_orders SET status = 'بسته شده', end_date = ? WHERE tracking = ?",
                (end, order["tracking"]),
            )
            conn.execute(
                "INSERT INTO evaluations (tracking, equipment_id, inspection_id, subsystem, note, date, created_by, readiness, status, summary, extra_data)"
                " VALUES (?, ?, NULL, ?, '', ?, 'سیستم', ?, ?, ?, '{}')",
                (new_evaluation_id, evaluation.get("equipment_id"),
                 evaluation.get("subsystem") or "", end,
                 readiness, status,
                 f"ارزیابی سیستمی پس از بسته شدن حکم کار {order['tracking']} (تاریخ {end})"),
            )
            for fault, new_fault_id in zip(remaining, new_fault_ids):
                conn.execute(
                    "INSERT INTO faults (tracking, evaluation_id, description, subsystem, status, severity, impact, bank_id, extra_data)"
                    " VALUES (?, ?, ?, ?, 'باز', ?, ?, ?, ?)",
                    (new_fault_id, new_evaluation_id, fault["description"],
                     fault.get("subsystem") or "", fault.get("severity") or "عملیاتی",
                     (_clean_impact(fault.get("impact")) if _clean_impact(fault.get("impact")) is not None else 5), fault.get("bank_id") or "",
                     fault.get("extra_data") or "{}"),
                )
                conn.execute("UPDATE faults SET status = 'منتقل شده' WHERE tracking = ?",
                             (fault["tracking"],))
                # اتصال‌ها دنبال خرابی می‌آیند: درخواست و حکم‌های دیگر
                # (باز یا لغوشده) حالا به ردیف تازه اشاره می‌کنند.
                # INSERT OR IGNORE + DELETE به‌جای UPDATE تا اگر مقصد
                # از قبل بود، کلید اصلی واسط خطا ندهد.
                conn.execute(
                    "INSERT OR IGNORE INTO request_faults (request_id, fault_id)"
                    " SELECT request_id, ? FROM request_faults WHERE fault_id = ?",
                    (new_fault_id, fault["tracking"]))
                conn.execute("DELETE FROM request_faults WHERE fault_id = ?",
                             (fault["tracking"],))
                conn.execute(
                    "INSERT OR IGNORE INTO work_order_faults (work_order_id, fault_id)"
                    " SELECT work_order_id, ? FROM work_order_faults WHERE fault_id = ?",
                    (new_fault_id, fault["tracking"]))
                conn.execute("DELETE FROM work_order_faults WHERE fault_id = ?",
                             (fault["tracking"],))
            # وضعیت درخواست: اتمام فقط وقتی همه خرابی‌هایش رفع شده و
            # حکم کار بازی ندارد؛ وگرنه در حال انجام می‌ماند.
            request_fault_rows = conn.execute(
                "SELECT f.status FROM request_faults rf"
                " JOIN faults f ON f.tracking = rf.fault_id"
                " WHERE rf.request_id = ?", (request["tracking"],)).fetchall()
            if not request_fault_rows and request.get("fault_id"):
                row = conn.execute(
                    "SELECT status FROM faults WHERE tracking = ?",
                    (request["fault_id"],)).fetchone()
                request_fault_rows = [row] if row is not None else []
            open_orders = [row[0] for row in conn.execute(
                "SELECT tracking FROM work_orders WHERE request_id = ?"
                " AND status NOT IN ('بسته شده', 'لغو شده') ORDER BY rowid",
                (request["tracking"],)).fetchall()]
            all_fixed = all(row[0] == "رفع شده" for row in request_fault_rows)
            request_completed = bool(all_fixed and not open_orders)
            request_status = "اتمام شده" if request_completed else "در حال انجام"
            conn.execute(
                "UPDATE repair_requests SET status = ? WHERE tracking = ?",
                (request_status, request["tracking"]))
        return {"order": {**order, "status": "بسته شده", "end_date": end},
                "evaluation": {"tracking": new_evaluation_id,
                               "equipment_id": evaluation.get("equipment_id"),
                               "plate": order["plate"],
                               "readiness": readiness, "status": status,
                               "subsystem": evaluation.get("subsystem") or ""},
                "fixed_ids": fixed_ids, "remaining_count": len(remaining),
                "request_id": request["tracking"],
                "request_status": request_status,
                "request_completed": request_completed,
                "open_work_order_ids": open_orders}



def approve_request(tracking: str) -> dict | None:
    """درخواست را تایید کن؛ اگر نبود None برگردان."""
    with db.lock:
        record = get_request(tracking)
        if record is None or record.get("status") != "در انتظار تایید":
            return None
        with db.connect() as conn:
            conn.execute(
                "UPDATE repair_requests SET status = 'تایید شده' WHERE tracking = ?",
                (tracking.strip().upper(),),
            )
        record["status"] = "تایید شده"
        return record


def reject_request(tracking: str, reason: str = "") -> dict | None:
    """درخواست را رد کن؛ اگر نبود None برگردان.

    وضعیت «رد شده» می‌شود و دلیل (اگر داده شد) در extra می‌ماند.
    درخواست از تاریخچه پاک نمی‌شود؛ خرابی‌هایش «باز» می‌مانند و
    می‌شود برایشان دوباره درخواست داد یا ارزیابی تازه ثبت کرد.
    درخواست ردشده دیگر تایید نمی‌شود (approve_request_step جلویش را می‌گیرد).
    """
    with db.lock:
        record = get_request(tracking)
        if record is None:
            return None
        extra = dict(record.get("extra") or {})
        if (reason or "").strip():
            extra["reject_reason"] = reason.strip()
        with db.connect() as conn:
            conn.execute(
                "UPDATE repair_requests SET status = 'رد شده', extra_data = ?"
                " WHERE tracking = ?",
                (_dump_extra(extra), tracking.strip().upper()),
            )
        record["status"] = "رد شده"
        record["extra"] = extra
        return record


# --- تاییدیه در انتظار (قبل از ثبت درخواست تعمیراتی) ---
def add_pending_confirmation(plate: str, equipment_name: str, evaluation_id: str,
                             fault_id: str, fault_description: str,
                             description: str = "",
                             inspection: dict | None = None,
                             fault_ids: list[str] | None = None,
                             extra: dict | None = None) -> dict:
    """یک درخواست تعمیراتی آماده کن که هنوز ثبت نشده و منتظر تایید کاربر است.

    inspection: گزارش ارزیابی که درخواست از آن می‌آید، برای نمایش
    در پنجره تایید (شماره رهگیری، زیرمجموعه، توضیح)؛ اگر نبود None است.
    fault_ids: لیست کامل خرابی‌های درخواست (fault_id تکی، اولین آن‌هاست).
    extra: دیتای اضافی درخواست؛ موقع تایید، همراه درخواست ثبت می‌شود.
    """
    evaluation = get_evaluation(evaluation_id)
    with db.lock:
        clean_ids = [f.strip().upper() for f in (fault_ids or []) if (f or "").strip()]
        if not clean_ids and fault_id:
            clean_ids = [fault_id.strip().upper()]
        record = {
            "confirmation_id": next_tracking("CONF"),
            # تجهیز از ارزیابی می‌آید (راوند ۵۱)؛ پلاک DTO از همان زنجیره.
            "equipment_id": evaluation.get("equipment_id") if evaluation else None,
            "plate": (evaluation["plate"] if evaluation and evaluation.get("plate")
                      else plate.strip()),
            "equipment": equipment_name,
            "evaluation_id": evaluation_id.strip().upper(),
            "fault_id": fault_id.strip().upper() if fault_id else "",
            "fault": fault_description,
            "description": description,
            "inspection": inspection,
            "fault_ids": clean_ids,
            "extra": _load_extra(_dump_extra(extra)),
        }
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO pending_confirmations"
                " (confirmation_id, equipment_id, equipment, evaluation_id,"
                " fault_id, fault, description, inspection_json, fault_ids,"
                " extra_data) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (record["confirmation_id"], record["equipment_id"],
                 record["equipment"],
                 record["evaluation_id"], record["fault_id"], record["fault"],
                 record["description"],
                 json.dumps(inspection, ensure_ascii=False) if inspection else None,
                 json.dumps(clean_ids, ensure_ascii=False),
                 _dump_extra(extra)),
            )
        return record


def get_pending_confirmation(confirmation_id: str) -> dict | None:
    """تاییدیه در انتظار را با شماره‌اش پیدا کن."""
    with db.connect() as conn:
        row = conn.execute(
            _PENDING_SELECT + " WHERE p.confirmation_id = ?",
            (confirmation_id.strip().upper(),),
        ).fetchone()
    return _pending_record(row) if row is not None else None


def list_pending_confirmations() -> list[dict]:
    """همه تاییدیه‌های در انتظار را برگردان."""
    with db.connect() as conn:
        rows = conn.execute(
            _PENDING_SELECT + " ORDER BY p.rowid"
        ).fetchall()
    return [_pending_record(r) for r in rows]


def remove_pending_confirmation(confirmation_id: str) -> dict | None:
    """تاییدیه در انتظار را حذف کن (بعد از تایید یا رد)؛ اگر نبود None برگردان."""
    with db.lock:
        record = get_pending_confirmation(confirmation_id)
        if record is None:
            return None
        with db.connect() as conn:
            conn.execute(
                "DELETE FROM pending_confirmations WHERE confirmation_id = ?",
                (confirmation_id.strip().upper(),),
            )
        return record


# --- حکم کار ---
def add_work_order(request_id: str, shop: str = "", parts: str = "",
                   garage_id: str = "", date: str | None = None,
                   created_by: str = "شما", extra: dict | None = None) -> dict:
    """یک حکم کار برای یک درخواست تاییدشده ثبت کن.

    garage_id: تعمیرگاه حکم کار (shop نام همان تعمیرگاه است و برای
    نمایش می‌ماند). parts متن آزاد قدیمی است؛ قطعات جدید خط‌به‌خط در
    work_order_parts ثبت می‌شوند.

    راوند ۵۴: صدور مستقیم (فرم‌ها/seed) همه خرابی‌های بازِ بدون حکم
    درخواست را به همین حکم وصل می‌کند و درخواست «در حال انجام»
    می‌شود؛ گروه‌بندی چندحکمی از مودال و create_grouped_work_orders
    می‌آید. اگر درخواست خرابی دارد ولی همه‌شان در حکم‌های بازند،
    حکم تازه‌ای صادر نمی‌شود (خرابی‌ای برایش نمی‌ماند).
    """
    with db.lock:
        request = get_request(request_id)
        if request is None:
            raise ValueError(f"درخواست {request_id} وجود ندارد؛ حکم کار ثبت نمی‌شود.")
        if request.get("status") not in ("تایید شده", "در حال انجام"):
            raise ValueError("فقط برای درخواست تاییدشده می‌توان حکم کار ثبت کرد.")
        if garage_id and get_garage(garage_id) is None:
            raise ValueError(f"تعمیرگاه {garage_id} وجود ندارد.")
        unassigned = unassigned_faults_for_request(request["tracking"])
        if fault_ids_for_request(request["tracking"]) and not unassigned:
            raise ValueError(
                "همه خرابی‌های این درخواست در حکم کارهای باز هستند؛ "
                "حکم کار تازه‌ای برای صدور نمانده است.")
        record = {
            "tracking": next_tracking("WO"),
            "request_id": request_id.strip().upper(),
            "plate": request["plate"] if request else "",
            "shop": shop,
            "parts": parts,
            "status": "ثبت شده",
            "garage_id": garage_id.strip().upper() if garage_id else "",
            "date": dates.or_today(date),
            "end_date": "",
            "created_by": created_by or "شما",
            "extra": _load_extra(_dump_extra(extra)),
            "fault_ids": [f["tracking"] for f in unassigned],
        }
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO work_orders"
                " (tracking, request_id, shop, parts, status,"
                "  garage_id, date, end_date, created_by, extra_data)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (record["tracking"], record["request_id"],
                 record["shop"], record["parts"], record["status"],
                 record["garage_id"], record["date"], record["end_date"],
                 record["created_by"], _dump_extra(extra)),
            )
            for fault in unassigned:
                conn.execute(
                    "INSERT OR IGNORE INTO work_order_faults"
                    " (work_order_id, fault_id) VALUES (?, ?)",
                    (record["tracking"], fault["tracking"]),
                )
            conn.execute(
                "UPDATE repair_requests SET status = 'در حال انجام'"
                " WHERE tracking = ?", (record["request_id"],))
        return record


def complete_work_order(tracking: str, end_date: str | None = None) -> dict | None:
    """یک حکم کار را ببند؛ وضعیت «بسته شده» و تاریخ پایان شمسی می‌گیرد.

    اگر حکم کار نبود، قبلاً بسته شده بود یا لغو شده بود، None برگردان.
    """
    with db.lock:
        record = get_work_order(tracking)
        if record is None or record.get("status") in ("بسته شده", "لغو شده"):
            return None
        end = dates.or_today(end_date)
        with db.connect() as conn:
            conn.execute(
                "UPDATE work_orders SET status = 'بسته شده', end_date = ?"
                " WHERE tracking = ?",
                (end, tracking.strip().upper()),
            )
        record["status"] = "بسته شده"
        record["end_date"] = end
        return record


def cancel_work_order(tracking: str, reason: str = "") -> dict | None:
    """یک حکم کار باز را لغو کن؛ اگر نبود، بسته شده بود یا قبلاً لغو شده بود، None برگردان.

    وضعیت «لغو شده» می‌شود و دلیل (اگر داده شد) در extra می‌ماند.
    تعمیرکاران و قطعات ثبت‌شده‌اش به‌عنوان سابقه می‌مانند؛ خرابی‌هایش
    «باز» و بدون حکم می‌شوند (راوند ۵۴) چون هنوز رفع نشده‌اند.
    اگر هیچ حکم غیرلغوشده‌ای برای درخواست نماند، درخواست به
    «تایید شده» برمی‌گردد تا صدور دوباره یا ردش ممکن بماند؛ وگرنه
    «در حال انجام» می‌ماند و تا اتمام حکم تازه برای خرابی‌های
    آزادشده اتمام نمی‌شود.
    """
    with db.lock:
        record = get_work_order(tracking)
        if record is None or record.get("status") in ("بسته شده", "لغو شده"):
            return None
        extra = dict(record.get("extra") or {})
        if (reason or "").strip():
            extra["cancel_reason"] = reason.strip()
        with db.connect() as conn:
            conn.execute(
                "UPDATE work_orders SET status = 'لغو شده', extra_data = ?"
                " WHERE tracking = ?",
                (_dump_extra(extra), tracking.strip().upper()),
            )
            remaining = conn.execute(
                "SELECT COUNT(*) FROM work_orders WHERE request_id = ?"
                " AND status != 'لغو شده'",
                (record["request_id"],)).fetchone()[0]
            if remaining == 0:
                conn.execute(
                    "UPDATE repair_requests SET status = 'تایید شده'"
                    " WHERE tracking = ? AND status = 'در حال انجام'",
                    (record["request_id"],))
        record["status"] = "لغو شده"
        record["extra"] = extra
        return record


# --- تعمیرکاران و قطعات یک حکم کار ---
def add_work_order_mechanic(work_order_id: str, personnel_code: str,
                            hours_normal: float = 0, hours_overtime: float = 0) -> dict:
    """یک تعمیرکار را با ساعت عادی و اضافه‌کاری‌اش به حکم کار اضافه کن.

    اگر تعمیرکار قبلاً در این حکم کار بود، ساعت‌هایش جایگزین می‌شود.
    """
    with db.lock:
        clean_id = work_order_id.strip().upper()
        clean_code = personnel_code.strip().upper()
        try:
            normal = float(hours_normal or 0)
            overtime = float(hours_overtime or 0)
        except (TypeError, ValueError):
            raise ValueError("ساعت کار باید عدد معتبر باشد.")
        if not math.isfinite(normal) or not math.isfinite(overtime) or normal < 0 or overtime < 0:
            raise ValueError("ساعت عادی و اضافه‌کاری باید عدد متناهی و نامنفی باشند.")
        with db.connect() as conn:
            order = conn.execute("SELECT status, garage_id FROM work_orders WHERE tracking = ?", (clean_id,)).fetchone()
            person = conn.execute("SELECT code, active FROM personnel WHERE code = ?", (clean_code,)).fetchone()
            if order is None or person is None:
                raise ValueError("حکم کار یا پرسنل موردنظر وجود ندارد.")
            if order["status"] in ("بسته شده", "لغو شده"):
                raise ValueError("برای حکم کار بسته‌شده یا لغوشده نمی‌توان تعمیرکار ثبت کرد.")
            if not person["active"]:
                raise ValueError("پرسنل غیرفعال را نمی‌توان به حکم کار اضافه کرد.")
            # زنجیره همیشه اجباری است (وحید ۲۰۲۶-۱۲-۱۴): پرسنل ←
            # تعمیرکار تعمیرگاه ← تعمیرکار حکم کار. حکم بدون تعمیرگاه
            # تعمیرکار نمی‌گیرد؛ اول تعمیرگاهش مشخص شود.
            if not order["garage_id"]:
                raise ValueError(
                    "این حکم کار تعمیرگاه ندارد؛ اول تعمیرگاه حکم کار را "
                    "مشخص کن، بعد تعمیرکار همان تعمیرگاه را اضافه کن.")
            if order["garage_id"]:
                membership = conn.execute(
                    "SELECT 1 FROM garage_mechanics WHERE garage_id = ? AND personnel_code = ?",
                    (order["garage_id"], clean_code),
                ).fetchone()
                if membership is None:
                    raise ValueError("این پرسنل تعمیرکار تعمیرگاه حکم کار نیست.")
            conn.execute(
                "INSERT INTO work_order_mechanics"
                " (work_order_id, personnel_code, hours_normal, hours_overtime)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(work_order_id, personnel_code) DO UPDATE SET"
                " hours_normal = excluded.hours_normal,"
                " hours_overtime = excluded.hours_overtime",
                (clean_id, clean_code, normal, overtime),
            )
        return {
            "work_order_id": clean_id,
            "personnel_code": clean_code,
            "hours_normal": normal,
            "hours_overtime": overtime,
        }


def list_work_order_mechanics(work_order_id: str) -> list[dict]:
    """تعمیرکاران یک حکم کار را با نام و نرخ‌شان برگردان."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT m.personnel_code AS personnel_code,"
            " m.hours_normal AS hours_normal,"
            " m.hours_overtime AS hours_overtime,"
            " p.first_name AS first_name, p.last_name AS last_name,"
            " p.specialty AS specialty, p.hourly_rate AS hourly_rate,"
            " p.overtime_rate AS overtime_rate"
            " FROM work_order_mechanics m"
            " LEFT JOIN personnel p ON p.code = m.personnel_code"
            " WHERE m.work_order_id = ? ORDER BY m.rowid",
            (work_order_id.strip().upper(),),
        ).fetchall()
    return [dict(r) for r in rows]


def add_work_order_part(work_order_id: str, part_name: str,
                        quantity: float = 1, unit_price: float = 0) -> dict:
    """یک قطعه را دستی به حکم کار اضافه کن (نام + تعداد + قیمت واحد).

    بدون کنترل موجودی انبار — انبار داستان جداست و فعلاً رد شده.
    """
    with db.lock:
        clean_id = work_order_id.strip().upper()
        clean_name = (part_name or "").strip()
        try:
            clean_quantity = float(quantity)
            clean_price = float(unit_price)
        except (TypeError, ValueError):
            raise ValueError("تعداد و قیمت واحد باید عدد معتبر باشند.")
        if not clean_name:
            raise ValueError("نام قطعه نمی‌تواند خالی باشد.")
        if (not math.isfinite(clean_quantity) or not math.isfinite(clean_price)
                or clean_quantity <= 0 or clean_price < 0):
            raise ValueError("تعداد باید بزرگ‌تر از صفر و قیمت واحد عدد متناهی و نامنفی باشد.")
        with db.connect() as conn:
            order = conn.execute("SELECT status FROM work_orders WHERE tracking = ?", (clean_id,)).fetchone()
            if order is None:
                raise ValueError("حکم کار موردنظر وجود ندارد.")
            if order["status"] in ("بسته شده", "لغو شده"):
                raise ValueError("برای حکم کار بسته‌شده یا لغوشده نمی‌توان قطعه ثبت کرد.")
            cursor = conn.execute(
                "INSERT INTO work_order_parts"
                " (work_order_id, part_name, quantity, unit_price)"
                " VALUES (?, ?, ?, ?)",
                (clean_id, clean_name, clean_quantity, clean_price),
            )
            part_id = cursor.lastrowid
        return {"id": part_id, "work_order_id": clean_id, "part_name": clean_name,
                "quantity": clean_quantity, "unit_price": clean_price}


def remove_work_order_mechanic(work_order_id: str, personnel_code: str) -> bool:
    """ردیف دستمزد یک تعمیرکار را از حکم کار حذف کن (راوند ۵۹)."""
    with db.lock, db.connect() as conn:
        cur = conn.execute(
            "DELETE FROM work_order_mechanics"
            " WHERE work_order_id = ? AND personnel_code = ?",
            (work_order_id.strip().upper(), personnel_code.strip().upper()))
        return cur.rowcount > 0


def remove_work_order_part(work_order_id: str, part_name: str) -> int:
    """ردیف قطعه را از حکم کار حذف کن؛ با شناسه PART-<id> یا نام.

    شناسه دقیقاً همان یک ردیف را حذف می‌کند (وحید ۲۰۲۶-۱۲-۱۴: هر
    رکورد شناسه دارد تا کاربر مشخص کند کدام پاک شود).
    """
    text = (part_name or "").strip()
    with db.lock, db.connect() as conn:
        if text.upper().startswith("PART-") and text[5:].isdigit():
            cur = conn.execute(
                "DELETE FROM work_order_parts WHERE work_order_id = ? AND id = ?",
                (work_order_id.strip().upper(), int(text[5:])))
        else:
            cur = conn.execute(
                "DELETE FROM work_order_parts WHERE work_order_id = ? AND part_name = ?",
                (work_order_id.strip().upper(), text))
        return cur.rowcount


def update_work_order_mechanic_hours(work_order_id: str, personnel_code: str,
                                     hours_normal: float | None = None,
                                     hours_overtime: float | None = None) -> dict | None:
    """ساعت‌های ردیف دستمزد را ویرایش کن (راوند ۶۴).

    فقط فیلدی که داده شده عوض می‌شود (None یعنی دست نخورد؛ صفر صریح
    یعنی صفر شود). ردیف قبلی و جدید برگردانده می‌شوند تا پیام
    «قدیم ← جدید» ساخته شود؛ ردیف نبود None. حکم بسته/لغوشده و
    ساعت منفی/نامتناهی ValueError می‌دهند، مثل ثبت تعمیرکار.
    """
    with db.lock:
        clean_id = work_order_id.strip().upper()
        clean_code = personnel_code.strip().upper()
        for value in (hours_normal, hours_overtime):
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError("ساعت عادی و اضافه‌کاری باید عدد متناهی و نامنفی باشند.")
        with db.connect() as conn:
            order = conn.execute(
                "SELECT status FROM work_orders WHERE tracking = ?",
                (clean_id,)).fetchone()
            if order is None:
                raise ValueError("حکم کار موردنظر وجود ندارد.")
            if order["status"] in ("بسته شده", "لغو شده"):
                raise ValueError("ردیف دستمزد حکم کار بسته‌شده یا لغوشده ویرایش نمی‌شود.")
            row = conn.execute(
                "SELECT hours_normal, hours_overtime FROM work_order_mechanics"
                " WHERE work_order_id = ? AND personnel_code = ?",
                (clean_id, clean_code)).fetchone()
            if row is None:
                return None
            old = dict(row)
            new = {
                "hours_normal": old["hours_normal"] if hours_normal is None else float(hours_normal),
                "hours_overtime": old["hours_overtime"] if hours_overtime is None else float(hours_overtime),
            }
            conn.execute(
                "UPDATE work_order_mechanics SET hours_normal = ?,"
                " hours_overtime = ?"
                " WHERE work_order_id = ? AND personnel_code = ?",
                (new["hours_normal"], new["hours_overtime"], clean_id, clean_code))
        return {"work_order_id": clean_id, "personnel_code": clean_code,
                "old": old, "new": new}


def update_work_order_part(work_order_id: str, part_id: int,
                           quantity: float | None = None,
                           unit_price: float | None = None,
                           part_name: str | None = None) -> dict | None:
    """ردیف قطعه را با شناسه‌اش ویرایش کن (راوند ۶۴).

    فقط فیلد داده‌شده عوض می‌شود؛ ردیف قبلی و جدید برمی‌گردند،
    ردیف نبود None. حکم بسته/لغوشده، تعداد نامثبت، قیمت منفی و
    نام خالی ValueError می‌دهند، مثل ثبت قطعه.
    """
    with db.lock:
        clean_id = work_order_id.strip().upper()
        if quantity is not None and (not math.isfinite(quantity) or quantity <= 0):
            raise ValueError("تعداد قطعه باید عدد متناهی و بزرگ‌تر از صفر باشد.")
        if unit_price is not None and (not math.isfinite(unit_price) or unit_price < 0):
            raise ValueError("قیمت واحد قطعه باید عدد متناهی و نامنفی باشد.")
        clean_name = None if part_name is None else (part_name or "").strip()
        if part_name is not None and not clean_name:
            raise ValueError("نام قطعه نمی‌تواند خالی باشد.")
        with db.connect() as conn:
            order = conn.execute(
                "SELECT status FROM work_orders WHERE tracking = ?",
                (clean_id,)).fetchone()
            if order is None:
                raise ValueError("حکم کار موردنظر وجود ندارد.")
            if order["status"] in ("بسته شده", "لغو شده"):
                raise ValueError("ردیف قطعه حکم کار بسته‌شده یا لغوشده ویرایش نمی‌شود.")
            row = conn.execute(
                "SELECT id, part_name, quantity, unit_price FROM work_order_parts"
                " WHERE work_order_id = ? AND id = ?",
                (clean_id, int(part_id))).fetchone()
            if row is None:
                return None
            old = dict(row)
            new = {
                "id": old["id"],
                "part_name": old["part_name"] if clean_name is None else clean_name,
                "quantity": old["quantity"] if quantity is None else float(quantity),
                "unit_price": old["unit_price"] if unit_price is None else float(unit_price),
            }
            conn.execute(
                "UPDATE work_order_parts SET part_name = ?, quantity = ?,"
                " unit_price = ? WHERE work_order_id = ? AND id = ?",
                (new["part_name"], new["quantity"], new["unit_price"],
                 clean_id, old["id"]))
        return {"work_order_id": clean_id, "old": old, "new": new}


def list_work_order_parts(work_order_id: str) -> list[dict]:
    """قطعات یک حکم کار را برگردان."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, part_name, quantity, unit_price FROM work_order_parts"
            " WHERE work_order_id = ? ORDER BY id",
            (work_order_id.strip().upper(),),
        ).fetchall()
    return [dict(r) for r in rows]


def work_order_cost(work_order_id: str) -> dict:
    """هزینه یک حکم کار را حساب کن: قطعات + دستمزد تعمیرکاران.

    دستمزد = ساعت عادی × نرخ عادی + ساعت اضافه‌کاری × نرخ اضافه‌کاری
    (نرخ‌ها از پرونده پرسنل می‌آیند).
    """
    parts = list_work_order_parts(work_order_id)
    parts_total = sum(p["quantity"] * p["unit_price"] for p in parts)
    mechanics = list_work_order_mechanics(work_order_id)
    labor_lines = []
    labor_total = 0.0
    for mechanic in mechanics:
        cost = (mechanic["hours_normal"] * (mechanic["hourly_rate"] or 0)
                + mechanic["hours_overtime"] * (mechanic["overtime_rate"] or 0))
        labor_total += cost
        labor_lines.append({**mechanic, "cost": cost})
    return {
        "work_order_id": work_order_id.strip().upper(),
        "parts": parts,
        "parts_total": parts_total,
        "mechanics": labor_lines,
        "labor_total": labor_total,
        "total": parts_total + labor_total,
    }


def get_work_order(tracking: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            _WO_SELECT + " WHERE w.tracking = ?",
            (tracking.strip().upper(),)).fetchone()
    return _record(row) if row is not None else None


def list_work_orders() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(_WO_SELECT + " ORDER BY w.rowid").fetchall()
    return [_record(r) for r in rows]


def work_orders_for_request(request_id: str) -> list[dict]:
    """حکم کارهای یک درخواست، به ترتیب ثبت — با ایندکس request_id (راوند ۲۹).

    قبلاً _open_work_order_for_request همه حکم کارها (۲ میلیون ردیف) را می‌خواند.
    """
    with db.connect() as conn:
        rows = conn.execute(
            _WO_SELECT + " WHERE w.request_id = ? ORDER BY w.rowid",
            (request_id.strip().upper(),),
        ).fetchall()
    return [_record(r) for r in rows]


# --- خرابی‌های یک حکم کار (راوند ۵۴: گروه‌بندی درخواست چندخرابی) ---
def fault_ids_for_work_order(work_order_id: str) -> list[str]:
    """شماره رهگیری خرابی‌های یک حکم کار را برگردان."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT fault_id FROM work_order_faults"
            " WHERE work_order_id = ? ORDER BY rowid",
            (work_order_id.strip().upper(),),
        ).fetchall()
    return [row[0] for row in rows]


def faults_for_work_order(work_order_id: str) -> list[dict]:
    """رکورد خرابی‌های یک حکم کار را برگردان."""
    faults = []
    for fault_id in fault_ids_for_work_order(work_order_id):
        fault = get_fault(fault_id)
        if fault is not None:
            faults.append(fault)
    return faults


def unassigned_faults_for_request(request_id: str) -> list[dict]:
    """خرابی‌های باز درخواست که در هیچ حکم کار بازی نیستند.

    همین‌ها در مودال گروه‌بندی انتخاب می‌شوند: خرابی حکم کار لغوشده
    هم اینجاست (لغو یعنی خرابی آزاد شد) و خرابی رفع‌شده نیست.
    «حکم کار باز» یعنی نه بسته‌شده نه لغوشده.
    """
    assigned: set[str] = set()
    for order in work_orders_for_request(request_id):
        if order.get("status") not in ("بسته شده", "لغو شده"):
            assigned.update(fault_ids_for_work_order(order["tracking"]))
    return [f for f in faults_for_request(request_id)
            if f.get("status", "باز") == "باز"
            and f["tracking"] not in assigned]


def open_work_orders_for_plate(plate: str) -> list[dict]:
    """حکم کارهای باز یک پلاک (نه بسته، نه لغوشده)، به ترتیب ثبت.

    برای پیگیری وضعیت تجهیز: «این تجهیز چه حکم کارهای بازی دارد؟»
    """
    orders = []
    for request in requests_for_plate(plate):
        for order in work_orders_for_request(request["tracking"]):
            if order.get("status") not in ("بسته شده", "لغو شده"):
                orders.append(order)
    return orders


def create_grouped_work_orders(request_id: str, groups: list[dict],
                               date: str | None = None,
                               created_by: str = "شما") -> list[dict]:
    """از گروه‌بندی مودال، به تعداد گروه‌ها حکم کار صادر کن (اتمیک).

    groups: [{"fault_ids": [...], "shop": نام تعمیرگاه (اختیاری),
              "garage_id": شماره تعمیرگاه (اختیاری)}]
    قانون‌ها (وحید ۲۰۲۶-۱۲-۱۴): درخواست باید «تایید شده» یا «در حال
    انجام» باشد؛ هر خرابی مال همین درخواست و «باز» باشد، در دقیقاً
    یک گروه بیاید و در حکم کار باز دیگری نباشد. با صدور اولین حکم،
    وضعیت درخواست «در حال انجام» می‌شود و تا اتمام همه حکم‌هایش
    (و رفع همه خرابی‌هایش) «اتمام شده» نمی‌شود.
    """
    request_id = (request_id or "").strip().upper()
    with db.lock:
        request = get_request(request_id)
        if request is None:
            raise ValueError(f"درخواست {request_id} وجود ندارد؛ حکم کار صادر نمی‌شود.")
        if request.get("status") not in ("تایید شده", "در حال انجام"):
            raise ValueError(
                f"درخواست {request_id} وضعیت «{request.get('status')}» دارد؛ "
                "فقط درخواست تاییدشده یا در حال انجام به حکم کار تبدیل می‌شود.")
        clean_groups: list[dict] = []
        seen: set[str] = set()
        for group in groups or []:
            fault_ids = list(dict.fromkeys(
                f.strip().upper() for f in (group.get("fault_ids") or [])
                if (f or "").strip()))
            if not fault_ids:
                raise ValueError("یک گروه بدون خرابی است؛ هر حکم کار دست‌کم یک خرابی می‌خواهد.")
            for fault_id in fault_ids:
                if fault_id in seen:
                    raise ValueError(f"خرابی {fault_id} در دو گروه آمده است؛ هر خرابی فقط در یک حکم کار باشد.")
                seen.add(fault_id)
            clean_groups.append({
                "fault_ids": fault_ids,
                "shop": (group.get("shop") or "").strip(),
                "garage_id": (group.get("garage_id") or "").strip().upper(),
            })
        if not clean_groups:
            raise ValueError("هیچ گروهی انتخاب نشده است؛ خرابی‌ها را گروه‌بندی کن.")
        request_fault_ids = set(fault_ids_for_request(request_id))
        unassigned_ids = {f["tracking"]
                          for f in unassigned_faults_for_request(request_id)}
        for fault_id in seen:
            if fault_id not in request_fault_ids:
                raise ValueError(f"خرابی {fault_id} متعلق به درخواست {request_id} نیست.")
            if fault_id not in unassigned_ids:
                raise ValueError(
                    f"خرابی {fault_id} باز و بدون حکم کار نیست "
                    "(یا رفع شده یا در حکم کار باز دیگری است).")
        for group in clean_groups:
            if group["garage_id"] and get_garage(group["garage_id"]) is None:
                raise ValueError(f"تعمیرگاه {group['garage_id']} وجود ندارد.")
        order_date = dates.or_today(date)
        records = []
        with db.connect() as conn:
            for group in clean_groups:
                tracking = next_tracking("WO")
                conn.execute(
                    "INSERT INTO work_orders"
                    " (tracking, request_id, shop, parts, status,"
                    "  garage_id, date, end_date, created_by, extra_data)"
                    " VALUES (?, ?, ?, '', 'ثبت شده', ?, ?, '', ?, '{}')",
                    (tracking, request_id, group["shop"],
                     group["garage_id"], order_date, created_by or "شما"),
                )
                for fault_id in group["fault_ids"]:
                    conn.execute(
                        "INSERT INTO work_order_faults"
                        " (work_order_id, fault_id) VALUES (?, ?)",
                        (tracking, fault_id),
                    )
                records.append({
                    "tracking": tracking, "request_id": request_id,
                    "plate": request.get("plate") or "",
                    "shop": group["shop"], "parts": "",
                    "status": "ثبت شده", "garage_id": group["garage_id"],
                    "date": order_date, "end_date": "",
                    "created_by": created_by or "شما", "extra": {},
                    "fault_ids": group["fault_ids"],
                })
            conn.execute(
                "UPDATE repair_requests SET status = 'در حال انجام'"
                " WHERE tracking = ?", (request_id,))
        return records


# --- یگان ---
def _next_unit_code() -> str:
    """کد بعدی یگان را بساز (U-001 ...) — وقتی کاربر کد نداده است."""
    with db.connect() as conn:
        rows = conn.execute("SELECT code FROM units").fetchall()
    biggest = 0
    for row in rows:
        code = str(row[0] or "")
        if code.startswith("U-"):
            try:
                biggest = max(biggest, int(code[2:]))
            except ValueError:
                continue
    return f"U-{biggest + 1:03d}"


def get_or_create_unit(name: str, code: str = "") -> dict:
    """یگان را با نام (یا کد) پیدا کن؛ اگر نبود بسازش.

    اول با نام جستجو می‌شود (بعد از نرمال‌سازی)؛ اگر نبود با کد؛
    اگر هیچ‌کدام نبود، ردیف جدید ساخته می‌شود. پس «یگان اصفهان» که
    با اسم آمد و بعد کد «01» هم آمد، دو یگان نمی‌شود — همان ردیف
    اول با کد به‌روز می‌شود.
    """
    clean_name = _normalize_name(name)
    clean_code = (code or "").strip()
    with db.lock:
        with db.connect() as conn:
            row = None
            if clean_name:
                row = conn.execute(
                    "SELECT * FROM units WHERE name = ?", (clean_name,)
                ).fetchone()
            if row is None and clean_code:
                row = conn.execute(
                    "SELECT * FROM units WHERE code = ?", (clean_code,)
                ).fetchone()
            if row is not None:
                record = _record(row)
                # اگر ردیف با اسم پیدا شد ولی کد ندارد (یا کد تازه آمد)،
                # کد را روی همان ردیف بگذار — یگان دومی ساخته نمی‌شود.
                if clean_code and record["code"] != clean_code:
                    # کدِ داده‌شده مال یگان دیگری است؟ آن را نمی‌گیریم؛
                    # همان ردیفِ نامی برنده است (اسم را کاربر بیشتر می‌گوید).
                    pass
                return record
            new_code = clean_code or _next_unit_code()
            conn.execute(
                "INSERT INTO units (code, name, extra_data) VALUES (?, ?, '{}')",
                (new_code, clean_name),
            )
            return {"code": new_code, "name": clean_name, "extra": {}}


def get_unit(code: str) -> dict | None:
    """یگان را با کد پیدا کن."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM units WHERE code = ?", ((code or "").strip(),)
        ).fetchone()
    return _record(row) if row is not None else None


def get_unit_by_name(name: str) -> dict | None:
    """یگان را با نام پیدا کن (بعد از نرمال‌سازی)."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM units WHERE name = ?", (_normalize_name(name),)
        ).fetchone()
    return _record(row) if row is not None else None


def list_units() -> list[dict]:
    """همه یگان‌ها را برگردان."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM units ORDER BY code").fetchall()
    return [_record(r) for r in rows]


# --- بانک خرابی ---
def add_fault_bank_entry(vehicle_name: str, subsystem: str, title: str,
                         vehicle_kind: str = "", description: str = "",
                         severity: str | None = None, impact=None,
                         extra: dict | None = None) -> tuple[dict, bool]:
    """یک خرابی را به بانک خرابی اضافه کن؛ اگر مشابهش بود همان را بده.

    خروجی (رکورد، ساخته_شد؟) است: اگر (نام خودرو، زیرمجموعه، عنوان)
    بعد از نرمال‌سازی تکراری بود، ردیف قبلی برمی‌گردد و ساخته_شد False
    است — مشابه‌ها تجمیع می‌شوند، تکراری تولید نمی‌شود. دسته و تاثیر
    فقط برای ردیف تازه ذخیره می‌شوند؛ ردیف قدیمی آن‌ها را نگه می‌دارد.
    """
    clean_title = _normalize_name(title)
    clean_name = _normalize_name(vehicle_name)
    clean_sub = _normalize_name(subsystem)
    if not clean_title:
        raise ValueError("عنوان خرابی بانک نمی‌تواند خالی باشد.")
    if impact is not None and _clean_impact(impact) is None:
        raise ValueError("impact بانک باید عدد صحیح بین ۰ تا ۱۰۰ باشد.")
    with db.lock:
        existing = find_fault_bank_entry(clean_name, clean_sub, clean_title)
        if existing is not None:
            return existing, False
        record = {
            "tracking": next_tracking("FB"),
            "vehicle_name": clean_name,
            "vehicle_kind": vehicle_kind,
            "subsystem": clean_sub,
            "title": clean_title,
            "description": description,
            "severity": _clean_severity(severity),
            "impact": _clean_impact(impact),
            "extra": _load_extra(_dump_extra(extra)),
        }
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO fault_bank"
                " (tracking, vehicle_name, vehicle_kind, subsystem, title,"
                "  description, severity, impact, extra_data) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (record["tracking"], record["vehicle_name"], record["vehicle_kind"],
                 record["subsystem"], record["title"], record["description"],
                 record["severity"], record["impact"], _dump_extra(extra)),
            )
        return record, True


def find_fault_bank_entry(vehicle_name: str, subsystem: str, title: str) -> dict | None:
    """یک ردیف بانک خرابی را با (خودرو، زیرمجموعه، عنوان) پیدا کن."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM fault_bank WHERE vehicle_name = ? AND subsystem = ?"
            " AND title = ?",
            (_normalize_name(vehicle_name), _normalize_name(subsystem),
             _normalize_name(title)),
        ).fetchone()
    return _record(row) if row is not None else None


def search_fault_bank(query: str, vehicle_name: str = "",
                      subsystem: str = "", limit: int = 10) -> list[dict]:
    """در بانک خرابی جستجو کن: تطابق زیررشته روی عنوان/توضیح.

    اول ردیف‌های همان خودرو (و اگر داده شد، همان زیرمجموعه) برمی‌گردند؛
    بعد بقیه. تطبیق بعد از نرمال‌سازی نام انجام می‌شود. خروجی سقف
    دارد (پیش‌فرض ۱۰) تا کل بانک توی چت و کانتکست مدل نریزد
    (راوند ۴۹: کوئری خالی ۴۰۴ ردیف برگردانده بود).
    """
    needle = _normalize_name(query)
    rows = list_fault_bank()
    scored = []
    for row in rows:
        haystack = _normalize_name(row["title"] + " " + (row.get("description") or ""))
        if needle and needle not in haystack:
            continue
        score = 0
        if vehicle_name and _normalize_name(row["vehicle_name"]) == _normalize_name(vehicle_name):
            score += 2
        if subsystem and _normalize_name(row["subsystem"]) == _normalize_name(subsystem):
            score += 1
        scored.append((score, row))
    scored.sort(key=lambda item: (-item[0], item[1]["tracking"]))
    return [row for _, row in scored[:limit]]


def get_fault_bank_entry(tracking: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM fault_bank WHERE tracking = ?", (tracking.strip().upper(),)
        ).fetchone()
    return _record(row) if row is not None else None


def list_fault_bank(vehicle_name: str = "", subsystem: str = "") -> list[dict]:
    """همه ردیف‌های بانک خرابی را برگردان (با فیلتر اختیاری خودرو/زیرمجموعه)."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM fault_bank ORDER BY rowid").fetchall()
    result = [_record(r) for r in rows]
    if vehicle_name:
        result = [r for r in result
                  if _normalize_name(r["vehicle_name"]) == _normalize_name(vehicle_name)]
    if subsystem:
        result = [r for r in result
                  if _normalize_name(r["subsystem"]) == _normalize_name(subsystem)]
    return result


# --- تعمیرگاه ---
def add_garage(name: str, city: str = "", province: str = "", unit: str = "",
               manager_name: str = "", manager_phone: str = "",
               extra: dict | None = None) -> dict:
    """یک تعمیرگاه ثبت کن؛ یگانش با نام داده می‌شود (اگر نبود ساخته می‌شود).

    اگر تعمیرگاهی با همین نام بود، همان برمی‌گردد (دومی ساخته نمی‌شود).
    """
    with db.lock:
        existing = get_garage_by_name(name)
        if existing is not None:
            return existing
        unit_code = ""
        if (unit or "").strip():
            unit_code = get_or_create_unit(unit)["code"]
        record = {
            "tracking": next_tracking("GRG"),
            "name": name,
            "city": city,
            "province": province,
            "unit_code": unit_code,
            "manager_name": manager_name,
            "manager_phone": manager_phone,
            "extra": _load_extra(_dump_extra(extra)),
        }
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO garages"
                " (tracking, name, city, province, unit_code, manager_name,"
                "  manager_phone, extra_data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (record["tracking"], record["name"], record["city"],
                 record["province"], record["unit_code"], record["manager_name"],
                 record["manager_phone"], _dump_extra(extra)),
            )
        return record


def get_garage(tracking: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM garages WHERE tracking = ?", (tracking.strip().upper(),)
        ).fetchone()
    return _record(row) if row is not None else None


def get_garage_by_name(name: str) -> dict | None:
    """تعمیرگاه را با نام پیدا کن (اولین تطابق دقیق بعد از نرمال‌سازی)."""
    clean = _normalize_name(name)
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM garages ORDER BY rowid").fetchall()
    for row in rows:
        record = _record(row)
        if _normalize_name(record["name"]) == clean:
            return record
    return None


def get_or_create_garage(name: str) -> dict:
    """تعمیرگاه را با نام پیدا کن؛ اگر نبود با حداقل اطلاعات بسازش."""
    existing = get_garage_by_name(name)
    if existing is not None:
        return existing
    return add_garage(name)


def list_garages() -> list[dict]:
    """همه تعمیرگاه‌ها را برگردان."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM garages ORDER BY rowid").fetchall()
    return [_record(r) for r in rows]


# --- پرسنل نت ---
def normalize_national_id(text: str) -> str | None:
    """کد ملی را یکدست کن: ارقام فارسی/عربی به لاتین، فاصله و خط‌تیره حذف.

    فقط کد ملی ۱۰ رقمی معتبر است (قانون وحید ۲۰۲۶-۱۲-۱۴: ثبت پرسنل
    از هرجا کد ملی اجباری دارد)؛ نامعتبر یعنی None.
    """
    digits = (text or "").strip().translate(
        str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    digits = digits.replace(" ", "").replace("-", "").replace("‌", "")
    return digits if len(digits) == 10 and digits.isdigit() else None


def add_personnel(first_name: str, last_name: str, national_id: str = "",
                  phone: str = "", unit: str = "", role: str = "",
                  specialty: str = "", hourly_rate: float = 0,
                  overtime_rate: float = 0, start_date: str | None = None,
                  extra: dict | None = None) -> dict:
    """یک پرسنل ثبت کن؛ اگر همان شخص بود، پرونده‌اش را به‌روز کن.

    آپسرت (راوند ۵۵): تطابق اول با کد ملی (اگر داده شد)، وگرنه با
    نام کامل دقیق (نرمال‌شده). قبلاً بدون کد ملی هر بار کد پرسنلی
    تازه ساخته می‌شد؛ نرخ ساعت روی پرونده تازه می‌نشست ولی حکم
    کارها به کدهای قبلی با نرخ صفر وصل بودند و هزینه دستمزد صفر
    می‌ماند (لاگ وحید ۲۰۲۶-۱۲-۱۴). حالا همان کد قبلی برمی‌گردد و
    فیلدهای داده‌شده به‌روز می‌شوند: نرخ‌ها وقتی بزرگ‌تر از صفرند،
    تلفن/نقش/تخصص/یگان/تاریخ شروع وقتی خالی نیستند و کد ملی وقتی
    داده شده و روی پرونده خالی است. رکورد برگشتی پرچم داخلی
    _updated دارد تا پیام «به‌روز شد» از «ثبت شد» جدا شود؛ این
    پرچم در دیتابیس نیست و در DTO خواندن‌ها نمی‌آید.
    هم‌نام با کد ملی متفاوت، شخص دیگری است و پرونده جدا می‌گیرد.
    یگان با نام داده می‌شود (اگر نبود ساخته می‌شود).
    """
    with db.lock:
        try:
            normal_rate = float(hourly_rate or 0)
            overtime_rate_value = float(overtime_rate or 0)
        except (TypeError, ValueError):
            raise ValueError("نرخ ساعت عادی و اضافه‌کاری باید عدد معتبر باشند.")
        if (not math.isfinite(normal_rate) or not math.isfinite(overtime_rate_value)
                or normal_rate < 0 or overtime_rate_value < 0):
            raise ValueError("نرخ ساعت عادی و اضافه‌کاری باید عدد متناهی و نامنفی باشند.")
        # کد ملی داده‌شده یکدست می‌شود؛ اجباری بودنش در لایه ورود
        # (ابزار چت/فرم API) اعمال می‌شود تا seed و تست‌های داخلی
        # که مستقیم صدا می‌زنند نشکنند.
        national = normalize_national_id(national_id) or (national_id or "").strip()
        existing = None
        if national:
            existing = get_personnel_by_national_id(national)
        if existing is None:
            full_name = _normalize_name(f"{first_name} {last_name}")
            for candidate in list_personnel():
                if _normalize_name(
                        f"{candidate['first_name']} {candidate['last_name']}") != full_name:
                    continue
                if national and candidate.get("national_id") \
                        and candidate["national_id"] != national:
                    continue  # هم‌نام با کد ملی دیگر = شخص دیگر
                existing = candidate
                break
        unit_code = ""
        if (unit or "").strip():
            unit_code = get_or_create_unit(unit)["code"]
        if existing is not None:
            updates: dict = {}
            if (first_name or "").strip():
                updates["first_name"] = first_name.strip()
            if (last_name or "").strip():
                updates["last_name"] = last_name.strip()
            if national and not existing.get("national_id"):
                updates["national_id"] = national
            if (phone or "").strip():
                updates["phone"] = phone.strip()
            if unit_code:
                updates["unit_code"] = unit_code
            if (role or "").strip():
                updates["role"] = role.strip()
            if (specialty or "").strip():
                updates["specialty"] = specialty.strip()
            if normal_rate > 0:
                updates["hourly_rate"] = normal_rate
            if overtime_rate_value > 0:
                updates["overtime_rate"] = overtime_rate_value
            normalized_start = dates.normalize_shamsi_date(start_date)
            if normalized_start:
                updates["start_date"] = normalized_start
            merged_extra = dict(existing.get("extra") or {})
            if extra:
                merged_extra.update(_load_extra(_dump_extra(extra)))
                updates["extra_data"] = _dump_extra(merged_extra)
            if updates:
                assignments = ", ".join(f"{column} = ?" for column in updates)
                with db.connect() as conn:
                    conn.execute(
                        f"UPDATE personnel SET {assignments} WHERE code = ?",
                        (*updates.values(), existing["code"]),
                    )
            record = get_personnel(existing["code"]) or existing
            record["_updated"] = True
            return record
        record = {
            "code": next_tracking("PER"),
            "national_id": national or None,
            "first_name": first_name,
            "last_name": last_name,
            "phone": phone,
            "unit_code": unit_code,
            "role": role,
            "specialty": specialty,
            "hourly_rate": normal_rate,
            "overtime_rate": overtime_rate_value,
            "start_date": dates.normalize_shamsi_date(start_date),
            "active": 1,
            "extra": _load_extra(_dump_extra(extra)),
            "_updated": False,
        }
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO personnel"
                " (code, national_id, first_name, last_name, phone, unit_code,"
                "  role, specialty, hourly_rate, overtime_rate, start_date,"
                "  active, extra_data) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (record["code"], record["national_id"], record["first_name"],
                 record["last_name"], record["phone"], record["unit_code"],
                 record["role"], record["specialty"], record["hourly_rate"],
                 record["overtime_rate"], record["start_date"], record["active"],
                 _dump_extra(extra)),
            )
        return record


def get_personnel(code: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM personnel WHERE code = ?", ((code or "").strip().upper(),)
        ).fetchone()
    return _record(row) if row is not None else None


def get_personnel_by_national_id(national_id: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM personnel WHERE national_id = ?", ((national_id or "").strip(),)
        ).fetchone()
    return _record(row) if row is not None else None


def list_personnel(unit_code: str = "") -> list[dict]:
    """همه پرسنل را برگردان (با فیلتر اختیاری یگان)."""
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM personnel ORDER BY rowid").fetchall()
    result = [_record(r) for r in rows]
    if unit_code:
        result = [r for r in result if r.get("unit_code") == unit_code.strip()]
    return result


def search_personnel(query: str) -> list[dict]:
    """پرسنل را با نام، کد پرسنلی، کد ملی یا تخصص جستجو کن."""
    needle = _normalize_name(query)
    result = []
    for person in list_personnel():
        haystack = _normalize_name(
            f"{person['first_name']} {person['last_name']} {person['code']} "
            f"{person.get('national_id') or ''} {person.get('specialty') or ''} "
            f"{person.get('role') or ''}")
        if not needle or needle in haystack:
            result.append(person)
    return result


# --- تعمیرکاران یک تعمیرگاه ---
def assign_mechanic_to_garage(garage_id: str, personnel_code: str) -> bool:
    """یک پرسنل را به تعمیرکاران یک تعمیرگاه اضافه کن."""
    with db.lock:
        with db.connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO garage_mechanics (garage_id, personnel_code)"
                " VALUES (?, ?)",
                (garage_id.strip().upper(), personnel_code.strip().upper()),
            )
        return True


def list_garage_mechanics(garage_id: str) -> list[dict]:
    """تعمیرکاران یک تعمیرگاه را با پرونده‌شان برگردان."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT p.* FROM garage_mechanics gm"
            " JOIN personnel p ON p.code = gm.personnel_code"
            " WHERE gm.garage_id = ? ORDER BY p.rowid",
            (garage_id.strip().upper(),),
        ).fetchall()
    return [_record(r) for r in rows]


def remove_mechanic_from_garage(garage_id: str, personnel_code: str) -> dict | None:
    """اتصال تعمیرکار به تعمیرگاه را بردار (راوند ۷۰).

    فقط ردیف garage_mechanics حذف می‌شود؛ پرونده پرسنل دست نمی‌خورد.
    ردیف حذف‌شده برگردانده می‌شود؛ اگر اتصالی نبود None.
    """
    garage_id = (garage_id or "").strip().upper()
    personnel_code = (personnel_code or "").strip().upper()
    with db.lock:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT garage_id, personnel_code FROM garage_mechanics"
                " WHERE garage_id = ? AND personnel_code = ?",
                (garage_id, personnel_code)).fetchone()
            if row is None:
                return None
            conn.execute(
                "DELETE FROM garage_mechanics"
                " WHERE garage_id = ? AND personnel_code = ?",
                (garage_id, personnel_code))
            return _record(row)


def open_work_orders_for_garage_mechanic(garage_id: str,
                                        personnel_code: str) -> list[dict]:
    """حکم‌های باز همان تعمیرگاه که این تعمیرکار ردیف دستمزد دارد.

    حکم بسته/لغوشده اتصال حساب نمی‌شود (راوند ۷۰: نگهبان حذف مکانیک
    از تعمیرگاه فقط با حکم باز جلویش را می‌گیرد).
    """
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT w.tracking, w.status FROM work_orders w"
            " JOIN work_order_mechanics m ON m.work_order_id = w.tracking"
            " WHERE w.garage_id = ? AND m.personnel_code = ?"
            " AND w.status NOT IN ('بسته شده', 'لغو شده')"
            " ORDER BY w.rowid",
            ((garage_id or "").strip().upper(),
             (personnel_code or "").strip().upper())).fetchall()
    return [_record(r) for r in rows]


def is_garage_mechanic(garage_id: str, personnel_code: str) -> bool:
    """آیا این پرسنل تعمیرکار آن تعمیرگاه است؟"""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM garage_mechanics WHERE garage_id = ? AND personnel_code = ?",
            ((garage_id or "").strip().upper(), (personnel_code or "").strip().upper()),
        ).fetchone()
    return row is not None
