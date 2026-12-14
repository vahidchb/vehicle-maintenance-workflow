"""راوند ۵۷ — حذف رکورد فقط وقتی به هیچ‌جا وصل نیست (وحید ۲۰۲۶-۱۲-۱۴).

قانون وحید: «حذف و اضافه به تمام فرم‌ها اضافه کن ولی به شرط اینکه به
جایی وصل نباشد و اگر کاربر نتوانست حذف کند به‌دلیل ارتباط بین جداول
یا فرم‌ها باید بهش مسیر رو نشون بدی که لیست کنی به کجاها وصله و دلیل
عدم حذفش واسه چیه».

پس حذف آبشاری نداریم: رکورد فقط وقتی پاک می‌شود که هیچ ردیفی در هیچ
جدولی به آن وصل نباشد. اگر وصل بود، حذف رد می‌شود و لیست اتصال‌ها
برمی‌گردد: برچسب فارسی، تعداد، چند نمونه شماره رهگیری، مسیر اتصال و
دلیل. بررسی و حذف در یک تراکنش و زیر قفل سراسری دیتابیس انجام می‌شود
تا بین چک‌کردن و پاک‌کردن، اتصال تازه‌ای ساخته نشود.

کلید موجودیت همان کلید ماژول گریدهاست (equipment, evaluations, ...)
تا فرانت‌اند همان چیزی را بفرستد که گرید با آن رکوردها را می‌خواند.
"""
from . import db

# کلید ماژول گرید ← (جدول، ستون شناسه، نام فارسی رکورد)
ENTITIES = {
    "equipment": ("equipment", "tracking", "تجهیز"),
    "inspections": ("inspections", "tracking", "بازدید"),
    "evaluations": ("evaluations", "tracking", "ارزیابی"),
    "faults": ("faults", "tracking", "خرابی"),
    "requests": ("repair_requests", "tracking", "درخواست تعمیراتی"),
    "work_orders": ("work_orders", "tracking", "حکم کار"),
    "fault_bank": ("fault_bank", "tracking", "ردیف بانک خرابی"),
    "units": ("units", "code", "یگان"),
    "garages": ("garages", "tracking", "تعمیرگاه"),
    "personnel": ("personnel", "code", "پرسنل"),
}

# هر اتصال: (برچسب فارسی، SQL شمارش، SQL نمونه‌ها، مسیر، دلیل)
# هر دو SQL یک پارامتر می‌گیرند: شناسه رکورد. نمونه‌ها حداکثر ۵ تا.
# نام جدول/ستون‌ها فقط از همین دیکشنری سفید می‌آیند، نه از ورودی کاربر.
def _check(label, table, column, sample_column, path, reason):
    return (
        label,
        f"SELECT COUNT(*) FROM {table} WHERE {column} = ?",
        f"SELECT {sample_column} FROM {table} WHERE {column} = ?"
        f" ORDER BY rowid LIMIT 5",
        path,
        reason,
    )


_BLOCKERS = {
    "equipment": [
        _check("ارزیابی‌ها", "evaluations", "equipment_id", "tracking",
               "تجهیز ← ارزیابی‌ها",
               "ارزیابی‌های این تجهیز سابقه‌اش هستند؛ با حذف تجهیز یتیم می‌شوند."),
        _check("بازدیدهای قدیمی", "inspections", "equipment_id", "tracking",
               "تجهیز ← بازدیدهای قدیمی",
               "بازدید قدیمی به این تجهیز وصل است."),
        _check("کانتکس خودرو در چت", "vehicle_context", "equipment_id",
               "equipment_id", "تجهیز ← کانتکس چت",
               "کانتکس ذخیره‌شده این خودرو در چت وجود دارد."),
        _check("تاییدیه‌های در انتظار", "pending_confirmations",
               "equipment_id", "confirmation_id",
               "تجهیز ← تاییدیه در انتظار",
               "یک درخواست تعمیراتی در انتظار تایید برای این تجهیز هست."),
    ],
    "inspections": [
        _check("ارزیابی‌ها", "evaluations", "inspection_id", "tracking",
               "بازدید ← ارزیابی‌ها",
               "ارزیابی به این بازدید وصل است."),
    ],
    "evaluations": [
        _check("خرابی‌ها", "faults", "evaluation_id", "tracking",
               "ارزیابی ← خرابی‌ها",
               "خرابی‌های این ارزیابی روی آن ثبت شده‌اند."),
        _check("درخواست‌های تعمیراتی", "repair_requests", "evaluation_id",
               "tracking", "ارزیابی ← درخواست‌های تعمیراتی",
               "از این ارزیابی درخواست تعمیراتی ساخته شده است."),
        _check("تاییدیه‌های در انتظار", "pending_confirmations",
               "evaluation_id", "confirmation_id",
               "ارزیابی ← تاییدیه در انتظار",
               "یک درخواست تعمیراتی در انتظار تایید روی این ارزیابی هست."),
    ],
    "faults": [
        _check("درخواست‌های تعمیراتی", "request_faults", "fault_id",
               "request_id", "خرابی ← درخواست‌های تعمیراتی",
               "این خرابی داخل درخواست تعمیراتی است."),
        _check("درخواست‌های تعمیراتی (اتصال قدیمی)", "repair_requests",
               "fault_id", "tracking",
               "خرابی ← درخواست تعمیراتی (فیلد قدیمی)",
               "درخواست تعمیراتی قدیمی مستقیم به این خرابی وصل است."),
        _check("حکم‌های کار", "work_order_faults", "fault_id",
               "work_order_id", "خرابی ← حکم‌های کار",
               "این خرابی داخل حکم کار قرار گرفته است."),
        # تاییدیه در انتظار: fault_id تکی یا لیست JSON fault_ids
        ("تاییدیه‌های در انتظار",
         "SELECT COUNT(*) FROM pending_confirmations"
         " WHERE fault_id = ? OR fault_ids LIKE '%\"' || ? || '\"%'",
         "SELECT confirmation_id FROM pending_confirmations"
         " WHERE fault_id = ? OR fault_ids LIKE '%\"' || ? || '\"%'"
         " ORDER BY rowid LIMIT 5",
         "خرابی ← تاییدیه در انتظار",
         "این خرابی در یک درخواست در انتظار تایید هست."),
    ],
    "requests": [
        _check("حکم‌های کار", "work_orders", "request_id", "tracking",
               "درخواست تعمیراتی ← حکم‌های کار",
               "برای این درخواست حکم کار صادر شده است."),
        _check("خرابی‌های درخواست", "request_faults", "request_id",
               "fault_id", "درخواست تعمیراتی ← خرابی‌ها",
               "خرابی‌های این درخواست به آن وصل‌اند؛ حذف درخواست اتصالشان را قطع می‌کند."),
    ],
    "work_orders": [
        _check("تعمیرکاران حکم کار", "work_order_mechanics", "work_order_id",
               "personnel_code", "حکم کار ← تعمیرکاران و ساعت کارشان",
               "تعمیرکار با ساعت کار روی این حکم ثبت شده؛ حذف حکم ساعت و دستمزدش را گم می‌کند."),
        _check("قطعات حکم کار", "work_order_parts", "work_order_id",
               "part_name", "حکم کار ← قطعات",
               "قطعه روی این حکم ثبت شده؛ حذف حکم هزینه قطعاتش را گم می‌کند."),
        _check("خرابی‌های حکم کار", "work_order_faults", "work_order_id",
               "fault_id", "حکم کار ← خرابی‌ها",
               "خرابی‌های این حکم به آن وصل‌اند؛ حذف حکم پیگیری‌شان را قطع می‌کند."),
    ],
    "fault_bank": [
        _check("خرابی‌های ثبت‌شده از این ردیف", "faults", "bank_id",
               "tracking", "بانک خرابی ← خرابی‌ها",
               "خرابی ثبت‌شده به این ردیف بانک وصل است."),
    ],
    "units": [
        _check("تجهیزها", "equipment", "unit_code", "tracking",
               "یگان ← تجهیزها",
               "تجهیزهایی عضو این یگان هستند."),
        _check("پرسنل", "personnel", "unit_code", "code",
               "یگان ← پرسنل",
               "پرسنلی عضو این یگان است."),
        _check("تعمیرگاه‌ها", "garages", "unit_code", "tracking",
               "یگان ← تعمیرگاه‌ها",
               "تعمیرگاهی به این یگان وصل است."),
    ],
    "garages": [
        _check("حکم‌های کار", "work_orders", "garage_id", "tracking",
               "تعمیرگاه ← حکم‌های کار",
               "حکم کار برای این تعمیرگاه صادر شده است."),
        _check("تعمیرکاران تعمیرگاه", "garage_mechanics", "garage_id",
               "personnel_code", "تعمیرگاه ← تعمیرکارانش",
               "تعمیرکار به این تعمیرگاه وصل است."),
    ],
    "personnel": [
        _check("تعمیرگاه‌هایی که تعمیرکارشان است", "garage_mechanics",
               "personnel_code", "garage_id",
               "پرسنل ← تعمیرگاه‌ها (تعمیرکار)",
               "این پرسنل تعمیرکار تعمیرگاه است."),
        _check("حکم‌های کاری که رویشان ساعت دارد", "work_order_mechanics",
               "personnel_code", "work_order_id",
               "پرسنل ← حکم‌های کار (ساعت کار)",
               "روی حکم کار ساعت کار و دستمزد دارد؛ حذفش هزینه حکم را گم می‌کند."),
    ],
}

# پلاک بایگانی‌شده ردیف‌های قدیمی (راوند ۵۱) هم اتصال حساب می‌شود:
# ردیفی که پلاکش در legacy_plate_orphans حفظ شده، حذفش آن پلاک را
# بی‌صاحب می‌کند. table_name همان نام جدول رکورد است.
_ORPHAN_TABLES = {
    "equipment", "inspections", "evaluations", "faults",
    "repair_requests", "work_orders",
}


def _blockers(conn, entity: str, record_id: str) -> list[dict]:
    """همه اتصال‌های رکورد را با تعداد و نمونه برگردان (فقط وصل‌ها)."""
    blockers = []
    for label, count_sql, sample_sql, path, reason in _BLOCKERS[entity]:
        params = (record_id,) * count_sql.count("?")
        count = conn.execute(count_sql, params).fetchone()[0]
        if not count:
            continue
        samples = [str(row[0]) for row in conn.execute(sample_sql, params)]
        blockers.append({
            "label_fa": label,
            "count": count,
            "samples": samples,
            "path_fa": path,
            "reason_fa": reason,
        })
    table = ENTITIES[entity][0]
    if table in _ORPHAN_TABLES:
        row = conn.execute(
            "SELECT plate FROM legacy_plate_orphans"
            " WHERE table_name = ? AND tracking = ?",
            (table, record_id)).fetchone()
        if row is not None:
            blockers.append({
                "label_fa": "پلاک بایگانی‌شده قدیمی",
                "count": 1,
                "samples": [str(row[0])],
                "path_fa": f"{ENTITIES[entity][2]} ← پلاک بایگانی‌شده",
                "reason_fa": "پلاک قدیمی این رکورد در بایگانی مهاجرت حفظ شده است.",
            })
    return blockers


def record_blockers(entity: str, tracking_id: str) -> list[dict] | None:
    """اتصال‌های رکورد را بدون حذف برگردان؛ رکورد نبود None.

    کلید نامعتبر موجودیت KeyError می‌دهد (مثل get_record).
    """
    table, id_col, _label = ENTITIES[entity]
    tid = (tracking_id or "").strip()
    if not tid:
        return None
    with db.connect() as conn:
        row = conn.execute(
            f"SELECT {id_col} FROM {table} WHERE UPPER({id_col}) = UPPER(?)",
            (tid,)).fetchone()
        if row is None:
            return None
        return _blockers(conn, entity, row[0])


def delete_record(entity: str, tracking_id: str) -> dict:
    """رکورد را فقط اگر به هیچ‌جا وصل نیست حذف کن.

    برمی‌گرداند: {ok, deleted, not_found, entity, tracking, blockers,
    message_fa}. بررسی اتصال‌ها و حذف در یک تراکنش زیر قفل سراسری
    است؛ حذف آبشاری نداریم و رکورد وصل دست‌نخورده می‌ماند.
    """
    table, id_col, label = ENTITIES[entity]  # KeyError برای کلید نامعتبر
    tid = (tracking_id or "").strip()
    with db.lock:
        with db.connect() as conn:
            row = conn.execute(
                f"SELECT {id_col} FROM {table}"
                f" WHERE UPPER({id_col}) = UPPER(?)",
                (tid,)).fetchone()
            if row is None:
                return {
                    "ok": False, "deleted": False, "not_found": True,
                    "entity": entity, "tracking": tid, "blockers": [],
                    "message_fa": f"{label} با شماره {tid} پیدا نشد.",
                }
            record_id = row[0]
            blockers = _blockers(conn, entity, record_id)
            if blockers:
                return {
                    "ok": False, "deleted": False, "not_found": False,
                    "entity": entity, "tracking": record_id,
                    "blockers": blockers,
                    "message_fa": (
                        f"{label} {record_id} قابل حذف نیست؛"
                        f" به {len(blockers)} جا وصل است."),
                }
            conn.execute(
                f"DELETE FROM {table} WHERE {id_col} = ?", (record_id,))
            return {
                "ok": True, "deleted": True, "not_found": False,
                "entity": entity, "tracking": record_id, "blockers": [],
                "message_fa": f"{label} {record_id} حذف شد.",
            }
