"""راوند ۶۱ — ویرایش رکوردها از چت (وحید ۲۰۲۶-۱۲-۱۴).

قانون وحید: «به تمام ابزارهای ثبت، تول حذف و ویرایش هم اضافه کن».
حذف در deletion.py است (فقط رکورد بی‌اتصال، با لیست اتصال‌ها)؛
اینجا ویرایش هر موجودیت است: فقط فیلدهای داده‌شده عوض می‌شوند و
اعتبارسنجی همان قانون‌های ثبت است (پلاک رسمی و یکتا، کد ملی ۱۰
رقمی و یکتا، دسته/تاثیر خرابی در بازه، تاریخ شمسی نرمال، نام یکتای
یگان و تعمیرگاه). وضعیت درخواست و حکم کار اینجا عوض نمی‌شود —
گذار وضعیت کار ابزارهای workflow است (تایید/رد/لغو/بستن).

هر تابع {ok, tracking, message} برمی‌گرداند؛ message خلاصه رکورد
به‌روزشده با شماره رهگیری است تا مدل همان را به کاربر بگوید.
"""
import math

from . import dates, db, store


def _fail(message: str) -> dict:
    return {"ok": False, "tracking": None, "message": message}


def _update(table: str, id_col: str, record_id: str, updates: dict) -> None:
    """UPDATE یک ردیف با ستون‌های سفیدِ خودمان (نه ورودی خام کاربر)."""
    if not updates:
        return
    assignments = ", ".join(f"{column} = ?" for column in updates)
    with db.lock:
        with db.connect() as conn:
            conn.execute(
                f"UPDATE {table} SET {assignments} WHERE {id_col} = ?",
                (*updates.values(), record_id))


def _clean_date(value, label: str = "تاریخ") -> tuple[str | None, str | None]:
    """تاریخ شمسی داده‌شده را نرمال کن؛ خراب بود (None, پیام خطا)."""
    normalized = dates.normalize_shamsi_date(value)
    if not normalized:
        return None, f"{label} «{value}» تاریخ شمسی معتبر نیست (قالب «YYYY/MM/DD»)."
    return normalized, None


def _resolve_unit_code(unit: str) -> str:
    """نام یگان → کدش (اگر نبود ساخته می‌شود، مثل ثبت)."""
    return store.get_or_create_unit(unit)["code"]


# --- تجهیز ---
def edit_equipment(equipment_id: str, name=None, kind=None, unit=None,
                   plate=None) -> dict:
    """تجهیز را ویرایش کن: نام/نوع/یگان/پلاک؛ فقط فیلد داده‌شده.

    شناسه EQ-… یا پلاک فعلی است. تغییر پلاک با همان قانون
    update_equipment_plate است (قالب رسمی + یکتا) و اول انجام
    می‌شود تا اگر رد شد، بقیه فیلدها هم دست‌نخورده بمانند.
    """
    record = store.get_record("equipment", equipment_id or "")
    if record is None:
        record = store.get_vehicle(equipment_id or "")
    if record is None:
        return _fail(f"تجهیزی با شناسه «{equipment_id}» پیدا نشد.")
    updates: dict = {}
    if name is not None:
        if not str(name).strip():
            return _fail("نام تجهیز نمی‌تواند خالی باشد.")
        updates["name"] = str(name).strip()
    if kind is not None:
        updates["kind"] = str(kind).strip()
    if unit is not None:
        if not str(unit).strip():
            return _fail("نام یگان نمی‌تواند خالی باشد.")
        updates["unit_code"] = _resolve_unit_code(str(unit).strip())
    if plate is not None and str(plate).strip():
        result = store.update_equipment_plate(record["plate"], str(plate))
        if not result["ok"]:
            return _fail(result["message"])
    _update("equipment", "tracking", record["tracking"], updates)
    fresh = store.get_record("equipment", record["tracking"]) or record
    return {"ok": True, "tracking": fresh["tracking"],
            "message": (f"تجهیز {fresh['tracking']} ویرایش شد: {fresh['name']} | "
                        f"پلاک: {fresh['plate']}"
                        + (f" | نوع: {fresh['kind']}" if fresh.get("kind") else "")
                        + (f" | یگان: {fresh.get('unit_name') or fresh.get('unit_code')}"
                           if fresh.get("unit_code") else ""))}


# --- ارزیابی ---
def edit_evaluation(evaluation_id: str, summary=None, note=None,
                    subsystem=None, date=None) -> dict:
    """ارزیابی را ویرایش کن: خلاصه/توضیح/زیرمجموعه/تاریخ."""
    record = store.get_evaluation(evaluation_id or "")
    if record is None:
        return _fail(f"ارزیابی با شماره {evaluation_id} پیدا نشد.")
    updates: dict = {}
    if summary is not None:
        if not str(summary).strip():
            return _fail("خلاصه ارزیابی نمی‌تواند خالی باشد.")
        updates["summary"] = str(summary).strip()
    if note is not None:
        updates["note"] = str(note)
    if subsystem is not None:
        updates["subsystem"] = str(subsystem).strip()
    if date is not None:
        normalized, error = _clean_date(date)
        if error:
            return _fail(error)
        updates["date"] = normalized
    _update("evaluations", "tracking", record["tracking"], updates)
    fresh = store.get_evaluation(record["tracking"]) or record
    return {"ok": True, "tracking": fresh["tracking"],
            "message": (f"ارزیابی {fresh['tracking']} ویرایش شد: {fresh['summary']} | "
                        f"پلاک: {fresh.get('plate') or '—'} | تاریخ: {fresh.get('date') or '—'}"
                        + (f" | زیرمجموعه: {fresh['subsystem']}"
                           if fresh.get("subsystem") else ""))}


# --- خرابی ---
def edit_fault(fault_id: str, description=None, subsystem=None,
               severity=None, impact=None) -> dict:
    """خرابی را ویرایش کن و آمادگی/وضعیت ارزیابی مادر را از اول حساب کن.

    حذف خرابی قانون خودش را دارد (deletion.py: فقط بی‌اتصال)؛ ویرایش
    شرح/دسته/تاثیر همیشه ممکن است و آمادگی را به‌روز می‌کند.
    """
    record = store.get_fault(fault_id or "")
    if record is None:
        return _fail(f"خرابی با شماره {fault_id} پیدا نشد.")
    updates: dict = {}
    if description is not None:
        if not str(description).strip():
            return _fail("شرح خرابی نمی‌تواند خالی باشد.")
        updates["description"] = str(description).strip()
    if subsystem is not None:
        updates["subsystem"] = str(subsystem).strip()
    if severity is not None:
        clean = store._clean_severity(severity)
        if clean is None:
            return _fail("دسته خرابی باید یکی از «عملیاتی»، «عملیاتی مشروط» "
                         "یا «غیر عملیاتی» باشد.")
        updates["severity"] = clean
    if impact is not None:
        clean_impact = store._clean_impact(impact)
        if clean_impact is None:
            return _fail("تاثیر خرابی باید عدد صحیح بین ۰ تا ۱۰۰ باشد.")
        updates["impact"] = clean_impact
    _update("faults", "tracking", record["tracking"], updates)
    refreshed = store.recompute_evaluation_readiness(record["evaluation_id"])
    fresh = store.get_fault(record["tracking"]) or record
    message = (f"خرابی {fresh['tracking']} ویرایش شد: {fresh['description']} | "
               f"دسته: {fresh['severity']} | تاثیر: {fresh['impact']}٪")
    if refreshed:
        message += (f"\nآمادگی ارزیابی {record['evaluation_id']}: "
                    f"{refreshed['readiness']}٪ · {refreshed['status']}")
    return {"ok": True, "tracking": fresh["tracking"], "message": message}


# --- درخواست تعمیراتی ---
def edit_repair_request(request_id: str, description=None, date=None) -> dict:
    """درخواست را ویرایش کن: شرح/تاریخ. وضعیت با ابزارهای workflow است."""
    record = store.get_request(request_id or "")
    if record is None:
        return _fail(f"درخواست تعمیراتی با شماره {request_id} پیدا نشد.")
    updates: dict = {}
    if description is not None:
        updates["description"] = str(description)
    if date is not None:
        normalized, error = _clean_date(date)
        if error:
            return _fail(error)
        updates["date"] = normalized
    _update("repair_requests", "tracking", record["tracking"], updates)
    fresh = store.get_request(record["tracking"]) or record
    return {"ok": True, "tracking": fresh["tracking"],
            "message": (f"درخواست تعمیراتی {fresh['tracking']} ویرایش شد: "
                        f"{fresh.get('description') or '—'} | "
                        f"وضعیت: {fresh['status']} | تاریخ: {fresh.get('date') or '—'}")}


# --- حکم کار ---
def edit_work_order(work_order_id: str, shop=None, garage=None, date=None,
                    end_date=None, parts=None) -> dict:
    """حکم کار را ویرایش کن: تعمیرگاه/نام تعمیرگاه/تاریخ صدور/پایان.

    garage شماره رهگیری (GRG-…) یا نام تعمیرگاه است؛ نامِ نبوده مثل
    ثبت ساخته می‌شود و shop هم نام همان تعمیرگاه می‌شود. وضعیت حکم
    (بستن/لغو) کار ابزارهای workflow است، نه ویرایش.
    """
    record = store.get_work_order(work_order_id or "")
    if record is None:
        return _fail(f"حکم کاری با شماره {work_order_id} پیدا نشد.")
    updates: dict = {}
    if garage is not None and str(garage).strip():
        text = str(garage).strip()
        found = store.get_garage(text) if text.upper().startswith("GRG-") \
            else store.get_or_create_garage(text)
        if found is None:
            return _fail(f"تعمیرگاهی با شماره {text} پیدا نشد.")
        updates["garage_id"] = found["tracking"]
        updates["shop"] = found["name"]
    if shop is not None:
        updates["shop"] = str(shop).strip()
    if date is not None:
        normalized, error = _clean_date(date, "تاریخ صدور")
        if error:
            return _fail(error)
        updates["date"] = normalized
    if end_date is not None:
        if str(end_date).strip():
            normalized, error = _clean_date(end_date, "تاریخ پایان")
            if error:
                return _fail(error)
            updates["end_date"] = normalized
        else:
            updates["end_date"] = ""
    if parts is not None:
        updates["parts"] = str(parts)
    _update("work_orders", "tracking", record["tracking"], updates)
    fresh = store.get_work_order(record["tracking"]) or record
    return {"ok": True, "tracking": fresh["tracking"],
            "message": (f"حکم کار {fresh['tracking']} ویرایش شد: "
                        f"تعمیرگاه: {fresh.get('shop') or '—'} | "
                        f"وضعیت: {fresh['status']} | تاریخ: {fresh.get('date') or '—'}")}


# --- تعمیرگاه ---
def edit_garage(garage_id: str, name=None, city=None, province=None,
                unit=None, manager_name=None, manager_phone=None) -> dict:
    """تعمیرگاه را ویرایش کن؛ نام بعد از نرمال‌سازی یکتا می‌ماند."""
    record = store.get_garage(garage_id or "")
    if record is None and (garage_id or "").strip():
        record = store.get_garage_by_name(garage_id)
    if record is None:
        return _fail(f"تعمیرگاهی با شناسه «{garage_id}» پیدا نشد.")
    updates: dict = {}
    if name is not None:
        clean = str(name).strip()
        if not clean:
            return _fail("نام تعمیرگاه نمی‌تواند خالی باشد.")
        other = store.get_garage_by_name(clean)
        if other is not None and other["tracking"] != record["tracking"]:
            return _fail(f"تعمیرگاه دیگری با نام «{clean}» هست ({other['tracking']}).")
        updates["name"] = clean
    if city is not None:
        updates["city"] = str(city).strip()
    if province is not None:
        updates["province"] = str(province).strip()
    if unit is not None:
        updates["unit_code"] = _resolve_unit_code(str(unit).strip()) \
            if str(unit).strip() else ""
    if manager_name is not None:
        updates["manager_name"] = str(manager_name).strip()
    if manager_phone is not None:
        updates["manager_phone"] = str(manager_phone).strip()
    _update("garages", "tracking", record["tracking"], updates)
    fresh = store.get_garage(record["tracking"]) or record
    return {"ok": True, "tracking": fresh["tracking"],
            "message": (f"تعمیرگاه {fresh['tracking']} ویرایش شد: {fresh['name']}"
                        + (f" | شهر: {fresh['city']}" if fresh.get("city") else "")
                        + (f" | مدیر: {fresh['manager_name']}"
                           if fresh.get("manager_name") else ""))}


# --- پرسنل ---
def edit_personnel(personnel_code: str, first_name=None, last_name=None,
                   national_id=None, phone=None, unit=None, role=None,
                   specialty=None, hourly_rate=None, overtime_rate=None,
                   start_date=None, active=None) -> dict:
    """پرسنل را ویرایش کن؛ کد ملی اگر داده شد ۱۰ رقمی و یکتاست.

    برخلاف آپسرت ثبت، اینجا نرخ صفر هم یعنی صفر (فیلد داده شده) و
    active هم قابل تغییر است (غیرفعال‌کردن به‌جای حذفِ وصل).
    """
    record = store.get_personnel(personnel_code or "")
    if record is None:
        return _fail(f"پرسنلی با کد {personnel_code} پیدا نشد.")
    updates: dict = {}
    if first_name is not None:
        if not str(first_name).strip():
            return _fail("نام پرسنل نمی‌تواند خالی باشد.")
        updates["first_name"] = str(first_name).strip()
    if last_name is not None:
        if not str(last_name).strip():
            return _fail("نام خانوادگی پرسنل نمی‌تواند خالی باشد.")
        updates["last_name"] = str(last_name).strip()
    if national_id is not None:
        national = store.normalize_national_id(str(national_id))
        if national is None:
            return _fail("کد ملی باید ۱۰ رقم باشد.")
        other = store.get_personnel_by_national_id(national)
        if other is not None and other["code"] != record["code"]:
            return _fail(f"کد ملی {national} مال پرسنل دیگری است ({other['code']}).")
        updates["national_id"] = national
    if phone is not None:
        updates["phone"] = str(phone).strip()
    if unit is not None:
        updates["unit_code"] = _resolve_unit_code(str(unit).strip()) \
            if str(unit).strip() else ""
    if role is not None:
        updates["role"] = str(role).strip()
    if specialty is not None:
        updates["specialty"] = str(specialty).strip()
    for field, value, label in (
            ("hourly_rate", hourly_rate, "نرخ ساعت عادی"),
            ("overtime_rate", overtime_rate, "نرخ اضافه‌کاری")):
        if value is not None:
            try:
                rate = float(value)
            except (TypeError, ValueError):
                return _fail(f"{label} باید عدد معتبر باشد.")
            if not math.isfinite(rate) or rate < 0:
                return _fail(f"{label} باید عدد متناهی و نامنفی باشد.")
            updates[field] = rate
    if start_date is not None:
        normalized, error = _clean_date(start_date, "تاریخ شروع به کار")
        if error:
            return _fail(error)
        updates["start_date"] = normalized
    if active is not None:
        updates["active"] = 1 if active in (True, 1, "1", "true", "فعال") else 0
    _update("personnel", "code", record["code"], updates)
    fresh = store.get_personnel(record["code"]) or record
    return {"ok": True, "tracking": fresh["code"],
            "message": (f"پرسنل {fresh['code']} ویرایش شد: "
                        f"{fresh['first_name']} {fresh['last_name']}"
                        + (f" | تخصص: {fresh['specialty']}"
                           if fresh.get("specialty") else "")
                        + f" | نرخ عادی: {fresh.get('hourly_rate') or 0:,.0f}"
                        + f" | نرخ اضافه‌کاری: {fresh.get('overtime_rate') or 0:,.0f}"
                        + ("" if fresh.get("active") else " | غیرفعال"))}


# --- یگان ---
def edit_unit(unit_code: str, name=None, code=None) -> dict:
    """یگان را ویرایش کن: نام (یکتا) و/یا کد (یکتا، با cascade ارجاع‌ها).

    کد یگان کلید اصلی است و تجهیز/پرسنل/تعمیرگاه با unit_code به آن
    وصل‌اند؛ تغییر کد همه ارجاع‌ها را در همان تراکنش به‌روز می‌کند
    تا اتصالی قطع نشود.
    """
    record = store.get_unit(unit_code or "")
    if record is None and (unit_code or "").strip():
        record = store.get_unit_by_name(unit_code)
    if record is None:
        return _fail(f"یگانی با شناسه «{unit_code}» پیدا نشد.")
    updates: dict = {}
    if name is not None:
        clean = store._normalize_name(str(name))
        if not clean:
            return _fail("نام یگان نمی‌تواند خالی باشد.")
        other = store.get_unit_by_name(clean)
        if other is not None and other["code"] != record["code"]:
            return _fail(f"یگان دیگری با نام «{clean}» هست ({other['code']}).")
        updates["name"] = clean
    new_code = None
    if code is not None:
        new_code = str(code).strip()
        if not new_code:
            return _fail("کد یگان نمی‌تواند خالی باشد.")
        other = store.get_unit(new_code)
        if other is not None and other["code"] != record["code"]:
            return _fail(f"کد یگان «{new_code}» مال یگان دیگری است ({other['name']}).")
    with db.lock:
        with db.connect() as conn:
            if updates:
                assignments = ", ".join(f"{c} = ?" for c in updates)
                conn.execute(
                    f"UPDATE units SET {assignments} WHERE code = ?",
                    (*updates.values(), record["code"]))
            if new_code and new_code != record["code"]:
                conn.execute("UPDATE units SET code = ? WHERE code = ?",
                             (new_code, record["code"]))
                for table in ("equipment", "personnel", "garages"):
                    conn.execute(
                        f"UPDATE {table} SET unit_code = ? WHERE unit_code = ?",
                        (new_code, record["code"]))
    fresh = store.get_unit(new_code or record["code"]) or record
    return {"ok": True, "tracking": fresh["code"],
            "message": f"یگان {fresh['code']} ویرایش شد: {fresh['name']} | کد: {fresh['code']}"}
