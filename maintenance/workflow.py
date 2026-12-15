"""Workflow صریح نگهداری و تعمیرات — قلب این پروژه.

فرق این فایل با tool calling ساده چیست؟
در tool calling، مدل خودش تصمیم می‌گیرد چه ابزاری صدا بزند.
اینجا ترتیب قدم‌ها را «ما» تعیین کرده‌ایم و هر قدم، قدم قبلی را
چک می‌کند. اگر قدم قبلی انجام نشده باشد، قدم بعدی اجرا نمی‌شود
و پیام می‌گوید کدام مرحله جا مانده است.

مراحل (راوند ۱۶ — بازدید جدا حذف شد، چون بازدید همان ارزیابی است):
1. ثبت تجهیز (EQ) → 2. ثبت ارزیابی (EV؛ زیرمجموعه + تاریخ شمسی
   + خرابی‌ها) → 3. ثبت خرابی (FLT؛ اول مشابهش در بانک خرابی
   جستجو می‌شود، اگر نبود در بانک ثبت می‌شود)
→ 4. درخواست تعمیراتی (REQ؛ چندخرابی، قبل از ثبت کاربر اول
   گزارش ارزیابی و بعد تجهیز و خرابی‌ها را در پنجره تایید می‌بیند)
→ 5. تایید درخواست → 6. حکم کار (WO؛ تعمیرگاه + تعمیرکاران و
   ساعت‌هاشان + قطعات دستی + هزینه)
→ 7. بستن حکم کار: خرابی‌های حکم کار «رفع شده» می‌شوند و یک
   «ارزیابی سیستمی» جدید با خرابی‌های باقی‌مانده ساخته می‌شود؛
   روال از قدم 2 دوباره شروع می‌شود. هیچ خرابی‌ای پاک نمی‌شود.

بدون هیچ فریم‌ورکی؛ فقط تابع‌های ساده پایتون.
"""
from . import dates, store

# مراحل workflow، به ترتیب. هر مرحله: کلید، نام فارسی، توضیح
WORKFLOW_STAGES = [
    {"key": "equipment", "name": "ثبت تجهیز", "prefix": "EQ",
     "description": "خودرو با شماره پلاک وارد سیستم می‌شود."},
    {"key": "evaluation", "name": "ثبت ارزیابی", "prefix": "EV",
     "description": "ارزیابی خودرو (همان بازدید) با زیرمجموعه، تاریخ شمسی و خرابی‌ها؛ می‌تواند بدون خرابی باشد."},
    {"key": "fault", "name": "ثبت خرابی", "prefix": "FLT",
     "description": "خرابی مشاهده‌شده، وصل به یک ارزیابی؛ اول مشابهش در بانک خرابی جستجو می‌شود."},
    {"key": "repair_request", "name": "ثبت درخواست تعمیراتی", "prefix": "REQ",
     "description": "درخواست تعمیراتی با چند خرابی؛ قبل از ثبت، کاربر در پنجره تایید اول گزارش ارزیابی و بعد تجهیز و خرابی‌ها را می‌بیند و تایید می‌کند."},
    {"key": "approval", "name": "تایید درخواست", "prefix": "REQ",
     "description": "کاربر درخواست تعمیراتی را تایید می‌کند."},
    {"key": "work_order", "name": "ثبت حکم کار", "prefix": "WO",
     "description": "حکم کار با تعمیرگاه، تعمیرکاران و ساعت‌هاشان، قطعات دستی و هزینه؛ بعد بسته می‌شود و ارزیابی سیستمی جدید ساخته می‌شود."},
]

# نتیجه هر قدم: موفق بود؟ شماره رهگیری؟ پیام فارسی؟
# {"ok": True/False, "tracking": "...", "message": "..."}


def current_stage(plate: str) -> dict:
    """بگو یک خودرو الان در کدام مرحله workflow است و قدم بعدی چیست.

    همه خواندن‌ها برای همین یک پلاک‌اند (ایندکس پلاک)؛ قبلاً سه جدول
    کامل خوانده می‌شدند (راوند ۲۹).
    """
    plate = plate.strip()
    vehicle = store.get_vehicle(plate)
    if vehicle is None:
        return {"stage_key": "equipment", "stage_name": "ثبت تجهیز",
                "next_step": "اول تجهیز (خودرو) را با شماره پلاک ثبت کن."}

    plate_evaluations = store.evaluations_for_plate(plate)
    if not plate_evaluations:
        return {"stage_key": "evaluation", "stage_name": "ثبت ارزیابی",
                "next_step": "برای این خودرو یک ارزیابی ثبت کن (زیرمجموعه + خلاصه + خرابی‌ها)."}

    latest_evaluation = plate_evaluations[-1]
    # خرابی‌های باز آخرین ارزیابی که هنوز در هیچ درخواست (ثبت‌شده یا
    # در انتظار تایید) نیستند، قدم بعدی‌اند. خرابی‌های درخواست‌های
    # ردشده هم «رسیدگی‌شده» حساب می‌شوند — بعد از رد، راه درست ارزیابی
    # تازه است، نه درخواست دوباره همان خرابی‌ها روی ارزیابی قدیمی.
    requested_ids: set[str] = set()
    rejected_ids: set[str] = set()
    for request in store.requests_for_plate(plate):
        ids = store.fault_ids_for_request(request["tracking"])
        if request.get("status") == "رد شده":
            rejected_ids.update(ids)
        else:
            requested_ids.update(ids)
    for pending in store.list_pending_confirmations():
        if pending["plate"] == plate:
            requested_ids.update(pending.get("fault_ids") or [])
            if pending.get("fault_id"):
                requested_ids.add(pending["fault_id"])
    open_faults = store.open_faults_for_evaluation(latest_evaluation["tracking"])
    unrequested = [f for f in open_faults
                   if f["tracking"] not in requested_ids
                   and f["tracking"] not in rejected_ids]
    if unrequested:
        ids = "، ".join(f["tracking"] for f in unrequested)
        return {"stage_key": "fault", "stage_name": "ثبت خرابی",
                "next_step": f"برای خرابی‌های {ids} یک درخواست تعمیراتی ثبت کن."}

    # فقط درخواست‌های همین ارزیابی (چرخه فعلی) مرحله را تعیین می‌کنند؛
    # ارزیابی تازه‌تر از آخرین درخواست یعنی چرخه تازه شروع شده و
    # درخواست/حکم کار چرخه قبلی نباید ثبت خرابی را قفل کند (راوند ۴۹).
    plate_requests = [r for r in store.requests_for_plate(plate)
                      if r.get("status") != "رد شده"
                      and r.get("evaluation_id") == latest_evaluation["tracking"]]
    if plate_requests:
        latest_request = plate_requests[-1]
        if latest_request["status"] == "در انتظار تایید":
            return {"stage_key": "repair_request", "stage_name": "ثبت درخواست تعمیراتی",
                    "next_step": f"درخواست {latest_request['tracking']} در انتظار تایید است؛ "
                                 "آن را تایید یا رد کن."}
        # حکم کارهای لغوشده حساب نمی‌شوند — انگار حکمی صادر نشده است.
        plate_orders = [w for w in store.work_orders_for_request(latest_request["tracking"])
                        if w.get("status") != "لغو شده"]
        if latest_request["status"] == "تایید شده" and not plate_orders:
            return {"stage_key": "approval", "stage_name": "تایید درخواست",
                    "next_step": f"درخواست {latest_request['tracking']} تایید شده؛ "
                                 "حالا حکم کار صادر کن (مودال گروه‌بندی خرابی‌ها باز می‌شود) "
                                 "یا درخواست را رد کن."}
        if latest_request["status"] in ("تایید شده", "در حال انجام"):
            # راوند ۵۴: درخواست چندحکمی تا اتمام همه حکم‌هایش در
            # مرحله حکم کار می‌ماند؛ خرابی بدون حکم (مثلا بعد از لغو)
            # هم با گروه‌بندی دوباره حکم می‌گیرد.
            open_orders = [w for w in plate_orders
                           if w.get("status") != "بسته شده"]
            unassigned = store.unassigned_faults_for_request(
                latest_request["tracking"])
            if open_orders or unassigned:
                parts = []
                if open_orders:
                    ids = "، ".join(w["tracking"] for w in open_orders)
                    parts.append(f"حکم کارهای باز: {ids}؛ تعمیرکار و قطعه "
                                 "اضافه کن، ببندشان یا لغوشان کن")
                if unassigned:
                    ids = "، ".join(f["tracking"] for f in unassigned)
                    parts.append(f"خرابی‌های بدون حکم کار: {ids}؛ برایشان "
                                 "حکم کار صادر کن (مودال گروه‌بندی)")
                return {"stage_key": "work_order", "stage_name": "ثبت حکم کار",
                        "next_step": f"درخواست {latest_request['tracking']} "
                                     f"{latest_request['status']} است؛ "
                                     + "؛ ".join(parts) + "."}
        # «اتمام شده» یعنی چرخه تمام است؛ به ارزیابی برمی‌گردیم.

    return {"stage_key": "evaluation", "stage_name": "ثبت ارزیابی",
            "next_step": "ارزیابی ثبت شده. اگر خرابی هست، ثبت خرابی کن؛ "
                         "وگرنه روال همین‌جا کامل است."}


# نام فارسی مرحله‌های چرخه برای نمایش وضعیت + ویزارد فرانت‌اند
CYCLE_STAGE_NAMES = ["ثبت تجهیز", "ثبت ارزیابی", "ثبت خرابی",
                     "درخواست تعمیراتی", "حکم کار"]


def last_completed_stage(plate: str) -> int:
    """آخرین مرحله کامل‌شده چرخه فعلی خودرو (۰ تا ۴)؛ ۱- یعنی تجهیز نیست.

    چرخه فعلی یعنی از آخرین ارزیابی به بعد: ارزیابی تازه‌تر از درخواست
    قبلی یعنی چرخه تازه و مرحله به ارزیابی برمی‌گردد (راوند ۴۹).
    """
    vehicle = store.get_vehicle(plate)
    if vehicle is None:
        return -1
    evaluations = store.evaluations_for_plate(plate)
    if not evaluations:
        return 0
    latest = evaluations[-1]
    # راوند ۵۴: درخواست «در حال انجام» با حکم کار باز، حتی بعد از
    # ارزیابی سیستمی اتمام یک حکم، هنوز مرحله حکم کار چرخه است.
    if has_open_work_order(plate) or any(
            r.get("status") == "در حال انجام"
            for r in store.requests_for_plate(plate)):
        return 4
    requests = [r for r in store.requests_for_plate(plate)
                if r.get("status") != "رد شده"
                and r.get("evaluation_id") == latest["tracking"]]
    if requests:
        orders = [w for w in store.work_orders_for_request(requests[-1]["tracking"])
                  if w.get("status") != "لغو شده"]
        return 4 if orders else 3
    if store.open_faults_for_evaluation(latest["tracking"]):
        return 2
    return 1


def has_open_work_order(plate: str) -> bool:
    """آیا این پلاک حکم کار باز (نه بسته، نه لغوشده) دارد؟

    برای اینکه با شروع چرخه تازه (ارزیابی جدید) بستن حکم کار قبلی
    از دسترس خارج نشود؛ ابزارهای حکم کار کنار ابزار مرحله می‌آیند.
    """
    for request in store.requests_for_plate(plate.strip()):
        for order in store.work_orders_for_request(request["tracking"]):
            if order.get("status") not in ("بسته شده", "لغو شده"):
                return True
    return False


def register_equipment_step(plate: str, name: str, kind: str = "",
                            unit: str = "", extra: dict | None = None) -> dict:
    """قدم 1: تجهیز را با پلاک ثبت کن — نام، پلاک و یگان اجباری‌اند.

    اگر خودرو قبلاً ثبت شده باشد، ثبت تازه‌ای نمی‌شود؛ اگر یگانی داده
    شده و با یگان فعلی فرق می‌کند، یگانش به‌روز می‌شود (شماره رهگیری
    همان قبلی می‌ماند). خودروی تازه بدون یگان ثبت نمی‌شود — مدل باید
    اول یگان را از کاربر بپرسد.
    """
    existing = store.get_vehicle(plate)
    if existing is not None:
        note = ""
        if (unit or "").strip():
            new_code = store.get_or_create_unit(unit)["code"]
            if (existing.get("unit_code") or "") != new_code:
                old_name = existing.get("unit_name") or "ثبت نشده"
                store.set_vehicle_unit(plate, unit)
                note = (f" یگانش از «{old_name}» به "
                        f"«{unit.strip()}» عوض شد.")
        return {"ok": True, "tracking": existing["tracking"],
                "message": f"این خودرو قبلاً ثبت شده است. شماره رهگیری: {existing['tracking']}{note}\n"
                           "مرحله بعدی: ثبت ارزیابی"}
    if not (unit or "").strip():
        return {"ok": False, "tracking": None,
                "message": "برای ثبت تجهیز، یگان خودرو را هم مشخص کن؛ "
                           "بدون یگان نمی‌شود ثبت کرد. یگان این خودرو چیست؟"}
    record = store.add_vehicle(plate, name, kind, unit=unit, extra=extra)
    return {"ok": True, "tracking": record["tracking"],
            "message": f"تجهیز ثبت شد. شماره رهگیری: {record['tracking']} | یگان: {record['unit_name']}\n"
                       "مرحله بعدی: ثبت ارزیابی"}


def set_equipment_unit_step(plate: str, unit: str) -> dict:
    """یگان یک تجهیز ثبت‌شده را عوض کن (شماره رهگیری عوض نمی‌شود)."""
    plate = (plate or "").strip()
    if not (unit or "").strip():
        return {"ok": False, "tracking": None,
                "message": "یگان جدید را مشخص کن؛ مثلاً «یگان تهران»."}
    vehicle = store.get_vehicle(plate)
    if vehicle is None:
        return {"ok": False, "tracking": None,
                "message": f"خودرویی با پلاک «{plate}» ثبت نشده است؛ "
                           "اول تجهیز را ثبت کن."}
    old_name = vehicle.get("unit_name") or "ثبت نشده"
    updated = store.set_vehicle_unit(plate, unit)
    return {"ok": True, "tracking": updated["tracking"],
            "message": f"یگان {vehicle['name']} (پلاک {plate}) از «{old_name}» "
                       f"به «{updated['unit_name']}» عوض شد. "
                       f"شماره رهگیری همان {updated['tracking']} است."}


def register_evaluation_step(plate: str, subsystem: str = "", summary: str = "",
                             note: str = "", date: str | None = None,
                             created_by: str = "شما",
                             extra: dict | None = None) -> dict:
    """قدم 2: ارزیابی ثبت کن؛ اول باید تجهیز ثبت شده باشد.

    ارزیابی همان بازدید است؛ زیرمجموعه (موتور، چرخ و...) و تاریخ
    شمسی‌اش را خودش دارد. زیرمجموعه اختیاری است (راوند ۴۷) — اگر
    کاربر نگفت خالی می‌ماند و خرابی بعداً هم بدون زیرمجموعه ثبت
    می‌شود. اگر تاریخ داده نشد، امروز سیستم می‌خورد.
    ثبت‌کننده پیش‌فرض «شما» است تا وقتی لاگین بیاید.
    """
    # خلاصه و توضیح اختیاری‌اند (وحید ۲۰۲۶-۱۲-۱۴): «ارزیابی ثبت کن»
    # کافی است؛ تاریخ هم اگر داده نشد امروز می‌خورد.
    summary = (summary or "").strip() or "ارزیابی"
    if store.get_vehicle(plate) is None:
        return {"ok": False, "tracking": None,
                "message": "نمی‌توانم ارزیابی ثبت کنم؛ مرحله «ثبت تجهیز» هنوز انجام نشده است. "
                           "اول خودرو را با شماره پلاک ثبت کن."}
    record = store.add_evaluation(plate, subsystem, summary, note=note,
                                  date=date, created_by=created_by, extra=extra)
    return {"ok": True, "tracking": record["tracking"],
            "message": f"ارزیابی ثبت شد. شماره رهگیری: {record['tracking']} | "
                       f"زیرمجموعه: {subsystem or '—'} | تاریخ: {record['date']}\n"
                       "مرحله بعدی: اگر خرابی هست، ثبت خرابی کن؛ وگرنه روال همین‌جا کامل است."}


def _stem(word: str) -> str:
    """پسوند مالکیت/جمع یک کلمه را بگیر («سیلندرش» → «سیلندر»)."""
    for suffix in ("اش", "شان", "های", "ها", "ات", "ش", "ه", "ی"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


# کلمه‌های عمومی که در همه عنوان‌های خرابی هست و برای تطبیق بی‌ارزش‌اند
_GENERIC_WORDS = {"خرابی", "خراب", "مشکل", "عیب", "ایراد"}


def _content_words(text: str) -> set[str]:
    """کلمه‌های محتوایی یک متن: نرمال‌شده، ریشه‌ای و بدون کلمه‌های عمومی."""
    words = set()
    for word in store._normalize_name(text).split():
        stemmed = _stem(word)
        if len(stemmed) > 1 and stemmed not in _GENERIC_WORDS:
            words.add(stemmed)
    return words


def _find_bank_match(description: str, vehicle_name: str, subsystem: str) -> dict | None:
    """مشابه یک خرابی را در بانک خرابی پیدا کن؛ اگر نبود None.

    تطبیق روی «کلمه‌های محتوایی» است (نه کلمه عمومی «خرابی» که در
    همه عنوان‌ها هست): اگر همه کلمه‌های محتوایی عنوان بانک در شرح
    کاربر باشند، یا برعکس، مشابه است. اول ردیف‌های همان خودرو و
    زیرمجموعه چک می‌شوند، بعد همان خودرو، بعد همه.
    """
    needle = store._normalize_name(description)
    if not needle:
        return None
    needle_words = _content_words(description)
    entries = store.list_fault_bank()

    def _matches(entry: dict) -> bool:
        title = store._normalize_name(entry["title"])
        if not title:
            return False
        if title in needle or needle in title:
            return True
        title_words = _content_words(entry["title"])
        if not title_words or not needle_words:
            return False
        return title_words <= needle_words or needle_words <= title_words

    def _rank(entry: dict) -> int:
        rank = 0
        if vehicle_name and store._normalize_name(entry["vehicle_name"]) == store._normalize_name(vehicle_name):
            rank += 2
        if subsystem and store._normalize_name(entry["subsystem"]) == store._normalize_name(subsystem):
            rank += 1
        return rank

    candidates = [e for e in entries if _matches(e)]
    if not candidates:
        return None
    candidates.sort(key=lambda e: (-_rank(e), e["tracking"]))
    return candidates[0]


def register_fault_step(evaluation_id: str, description: str, subsystem: str = "",
                        severity: str | None = None, impact=None,
                        bank_id: str = "", extra: dict | None = None) -> dict:
    """قدم 3: خرابی ثبت کن؛ اول باید ارزیابی ثبت شده باشد.

    اول مشابه شرح کاربر در بانک خرابی جستجو می‌شود و اگر بود، از
    لیست بانک انتخاب می‌شود (عنوان بانک می‌شود شرح خرابی). اگر نبود،
    خرابی به‌عنوان ردیف جدید بانک برای همان خودرو ثبت می‌شود.
    شرح کوتاه کاربر کافی است؛ علت یا جزئیات لازم نیست.

    severity: دسته خرابی («عملیاتی» / «عملیاتی مشروط» / «غیر عملیاتی») —
    قضاوت مدل از روی شرح کاربر؛ دسته را از کاربر نپرس. impact: تاثیر
    خرابی روی آمادگی (۰ تا ۱۰۰) — قضاوت مدل از روی اینکه خرابی روی کدام
    جزء است؛ تاثیر را هم از کاربر نپرس. اگر خرابی در بانک بود، دسته و
    تاثیر بانک می‌برند. بعد از ثبت، آمادگی و وضعیت ارزیابی خودکار
    به‌روز می‌شوند و در پیام برمی‌گردند.
    """
    evaluation = store.get_evaluation(evaluation_id)
    if evaluation is None:
        return {"ok": False, "tracking": None,
                "message": "نمی‌توانم خرابی ثبت کنم؛ مرحله «ثبت ارزیابی» هنوز انجام نشده است. "
                           f"ارزیابی‌ای با شماره {evaluation_id} پیدا نشد."}
    # نگهبان: خرابی فقط روی «آخرین» ارزیابی خودرو ثبت می‌شود. ارزیابی
    # قدیمی عکس لحظه خودش است و آمادگی فعلی (کارت/گزارش) از آخرین
    # ارزیابی خوانده می‌شود — خرابی روی ارزیابی قدیمی، آمادگی خودرو را
    # تکان نمی‌دهد (باگ برف‌پاک‌کن: پیام «۹۵٪» می‌گفت ولی کارت ۱۰۰٪ ماند).
    latest = store.latest_evaluation_for_plate(evaluation["plate"])
    if latest is not None and latest["tracking"] != evaluation["tracking"]:
        return {"ok": False, "tracking": None,
                "message": f"این ارزیابی ({evaluation['tracking']}) قدیمی است؛ "
                           f"آخرین ارزیابی این خودرو {latest['tracking']} است — "
                           "خرابی را روی همان ثبت کن."}
    subsystem = subsystem or evaluation.get("subsystem") or ""
    vehicle = store.get_vehicle(evaluation["plate"])
    vehicle_name = vehicle["name"] if vehicle else ""
    vehicle_kind = vehicle["kind"] if vehicle else ""
    selected = store.get_fault_bank_entry(bank_id) if (bank_id or "").strip() else None
    if bank_id and selected is None:
        return {"ok": False, "tracking": None,
                "message": f"ردیف بانک خرابی {bank_id} پیدا نشد؛ ابتدا بانک را جستجو کن."}
    match = selected or _find_bank_match(description, vehicle_name, subsystem)
    if match is not None:
        bank_id = match["tracking"]
        final_description = match["title"]
        bank_note = f"ردیف بانک خرابی انتخاب شد: «{match['title']}» ({bank_id})."
    else:
        bank_entry, _created = store.add_fault_bank_entry(
            vehicle_name, subsystem, description, vehicle_kind=vehicle_kind,
            severity=severity, impact=impact)
        bank_id = bank_entry["tracking"]
        final_description = description
        bank_note = f"در بانک خرابی نبود؛ به‌عنوان خرابی جدید برای {vehicle_name or 'این خودرو'} ثبت شد ({bank_id})."
    record = store.add_fault(evaluation_id, final_description, subsystem,
                             bank_id=bank_id, severity=severity, impact=impact,
                             extra=extra)
    return {"ok": True, "tracking": record["tracking"],
            "message": f"خرابی ثبت شد. شماره رهگیری: {record['tracking']} | {final_description}\n"
                       f"{bank_note}\n"
                       f"دسته خرابی: {record['severity']} (تاثیر {record['impact']}٪) | "
                       f"آمادگی فعلی ارزیابی: {record['evaluation_readiness']}٪ · وضعیت: {record['evaluation_status']}\n"
                       "مرحله بعدی: ثبت درخواست تعمیراتی"}


def _requested_fault_ids_for_evaluation(evaluation_id: str) -> set[str]:
    """خرابی‌های یک ارزیابی که قبلاً درخواست (ثبت‌شده یا در انتظار) دارند.

    خرابی‌های درخواست‌های «رد شده» هم حساب می‌شوند — انتخاب خودکار
    (بدون fault_ids) خرابی ردشده را دوباره به درخواست تازه وصل نمی‌کند؛
    راه درست بعد از رد، ارزیابی تازه است. اگر صریحاً همان خرابی را
    خواستی، با دادن fault_ids می‌شود.
    """
    ids: set[str] = set()
    for request in store.requests_for_evaluation(evaluation_id.strip().upper()):
        ids.update(store.fault_ids_for_request(request["tracking"]))
    for pending in store.list_pending_confirmations():
        if pending["evaluation_id"] == evaluation_id.strip().upper():
            ids.update(pending.get("fault_ids") or [])
            if pending.get("fault_id"):
                ids.add(pending["fault_id"])
    return ids


def register_repair_request_step(evaluation_id: str, fault_ids=None,
                                 description: str = "", date: str | None = None,
                                 created_by: str = "شما",
                                 extra: dict | None = None) -> dict:
    """قدم 4: درخواست تعمیراتی آماده کن؛ اول باید ارزیابی ثبت شده باشد.

    fault_ids می‌تواند یک رشته («FLT-001») یا لیست باشد؛ اگر داده
    نشد، همه خرابی‌های باز ارزیابی که هنوز درخواستی ندارند وصل می‌شوند.
    درخواست اینجا «ثبت» نمی‌شود؛ فقط یک تاییدیه در انتظار ساخته می‌شود.
    کاربر باید اول گزارش ارزیابی و بعد تجهیز و خرابی‌ها را در پنجره تایید
    ببیند و تایید یا رد کند. تا وقتی تایید نشده، مرحله workflow جلو نمی‌رود.
    """
    evaluation = store.get_evaluation(evaluation_id)
    if evaluation is None:
        return {"ok": False, "tracking": None,
                "message": "نمی‌توانم درخواست ثبت کنم؛ مرحله «ثبت ارزیابی» هنوز انجام نشده است. "
                           f"ارزیابی‌ای با شماره {evaluation_id} پیدا نشد."}
    if fault_ids is None:
        requested = _requested_fault_ids_for_evaluation(evaluation_id)
        faults = [f for f in store.open_faults_for_evaluation(evaluation_id)
                  if f["tracking"] not in requested]
    else:
        if isinstance(fault_ids, str):
            fault_ids = [fault_ids]
        faults = []
        for fault_id in fault_ids:
            fault = store.get_fault(fault_id)
            if fault is None or fault["evaluation_id"] != evaluation_id.strip().upper():
                return {"ok": False, "tracking": None,
                        "message": f"خرابی‌ای با شماره {fault_id} برای این ارزیابی پیدا نشد."}
            faults.append(fault)
    if not faults:
        return {"ok": False, "tracking": None,
                "message": "این ارزیابی خرابی بازی برای درخواست ندارد؛ "
                           "اول یک خرابی ثبت کن یا درخواست قبلی را تایید کن."}
    clean_ids = [f["tracking"] for f in faults]

    # اگر برای همین مجموعه خرابی تاییدیه در انتظار هست، همان را برگردان
    for pending in store.list_pending_confirmations():
        if pending["evaluation_id"] == evaluation_id.strip().upper():
            existing_ids = set(pending.get("fault_ids") or [])
            if pending.get("fault_id"):
                existing_ids.add(pending["fault_id"])
            if existing_ids == set(clean_ids):
                return {"ok": True, "needs_confirmation": True,
                        "confirmation_id": pending["confirmation_id"],
                        "summary": dict(pending),
                        "message": "تاییدیه درخواست تعمیراتی برای همین خرابی‌ها قبلاً ساخته شده است؛ "
                                   "پنجره تایید برای کاربر باز می‌شود."}

    vehicle = store.get_vehicle(evaluation["plate"])
    equipment_name = vehicle["name"] if vehicle else ""
    # گزارش ارزیابی که درخواست از آن می‌آید؛ در پنجره تایید نشان داده می‌شود.
    evaluation_report = {
        "tracking": evaluation["tracking"],
        "subsystem": evaluation.get("subsystem") or "",
        "note": evaluation.get("note") or "",
        "date": evaluation.get("date") or "",
        "summary": evaluation["summary"],
    }
    merged_extra = dict(extra or {})
    merged_extra["date"] = dates.or_today(date)
    merged_extra["created_by"] = created_by or "شما"
    pending = store.add_pending_confirmation(
        plate=evaluation["plate"],
        equipment_name=equipment_name,
        evaluation_id=evaluation_id,
        fault_id=clean_ids[0],
        fault_description=faults[0]["description"],
        description=description,
        inspection=evaluation_report,
        fault_ids=clean_ids,
        extra=merged_extra,
    )
    fault_lines = "\n".join(
        f"- {f['tracking']}: {f['description']}" for f in faults)
    return {"ok": True, "needs_confirmation": True,
            "confirmation_id": pending["confirmation_id"],
            "summary": dict(pending),
            "message": "درخواست تعمیراتی آماده شد ولی هنوز ثبت نشده است؛ "
                       "پنجره تایید برای کاربر باز می‌شود تا اول گزارش ارزیابی و بعد تجهیز و خرابی‌ها را تایید یا رد کند.\n"
                       f"ارزیابی: {evaluation['tracking']} ({evaluation.get('subsystem') or '—'}) — {evaluation['summary']}\n"
                       f"تجهیز: {equipment_name} (پلاک {evaluation['plate']})\n"
                       f"خرابی‌ها ({len(faults)}):\n{fault_lines}"}


def confirm_repair_request_step(confirmation_id: str, confirmed: bool) -> dict:
    """تایید/رد تاییدیه؛ ثبت درخواست و حذف تاییدیه در یک تراکنش انجام می‌شود."""
    try:
        result = store.confirm_pending_confirmation(confirmation_id, confirmed)
    except ValueError as exc:
        return {"ok": False, "tracking": None, "message": str(exc)}
    if result is None:
        return {"ok": False, "tracking": None,
                "message": f"تاییدیه‌ای با شماره {confirmation_id} پیدا نشد؛ شاید قبلاً تایید یا رد شده است."}
    if not confirmed:
        return {"ok": True, "tracking": None,
                "message": "درخواست تعمیراتی لغو شد و ثبت نشد."}
    record = result["request"]
    fault_ids = result["pending"].get("fault_ids") or ([record["fault_id"]] if record["fault_id"] else [])
    return {"ok": True, "tracking": record["tracking"],
            "message": f"درخواست تعمیراتی ثبت و تایید شد. شماره رهگیری: {record['tracking']} | "
                       f"خرابی‌ها: {len(fault_ids)} | تاریخ: {record['date']} | ثبت‌کننده: {record['created_by']} | وضعیت: تایید شده\n"
                       "مرحله بعدی: ثبت حکم کار"}


def approve_request_step(request_id: str) -> dict:
    """قدم 5: درخواست تعمیراتی را تایید کن."""
    request = store.get_request(request_id)
    if request is None:
        return {"ok": False, "tracking": None,
                "message": f"درخواستی با شماره {request_id} پیدا نشد؛ "
                           "اول مرحله «ثبت درخواست تعمیراتی» را انجام بده."}
    if request["status"] == "تایید شده":
        return {"ok": False, "tracking": request["tracking"],
                "message": f"درخواست {request['tracking']} قبلاً تایید شده است.\n"
                           "مرحله بعدی: ثبت حکم کار"}
    if request["status"] in ("در حال انجام", "اتمام شده"):
        return {"ok": False, "tracking": request["tracking"],
                "message": f"درخواست {request['tracking']} «{request['status']}» است؛ "
                           "تایید دوباره لازم ندارد."}
    if request["status"] == "رد شده":
        return {"ok": False, "tracking": request["tracking"],
                "message": f"درخواست {request['tracking']} رد شده است؛ "
                           "درخواست ردشده را نمی‌شود تایید کرد. "
                           "اگر خرابی‌ها هنوز بازند، ارزیابی تازه ثبت کن."}
    store.approve_request(request_id)
    return {"ok": True, "tracking": request["tracking"],
            "message": f"درخواست {request['tracking']} تایید شد.\n"
                       "مرحله بعدی: ثبت حکم کار (تعمیرگاه)"}


def _open_work_order_for_request(request_id: str) -> dict | None:
    """حکم کار باز یک درخواست را بده (نه بسته‌شده، نه لغوشده)؛ اگر نبود None."""
    for order in store.work_orders_for_request(request_id.strip().upper()):
        if order.get("status") not in ("بسته شده", "لغو شده"):
            return order
    return None


def reject_request_step(request_id: str, reason: str = "") -> dict:
    """قدم 5 (جایگزین تایید): درخواست تعمیراتی را رد کن.

    فقط وقتی می‌شود رد کرد که حکم کار بازی نداشته باشد؛ اگر حکم کار
    باز دارد، اول باید آن حکم کار لغو شود. درخواست تاییدشده بدون حکم
    کار هم رد می‌شود. بعد از رد، خرابی‌هایش «باز» می‌مانند و مرحله
    خودرو به «ثبت ارزیابی» برمی‌گردد تا بشود ارزیابی تازه ثبت کرد.
    """
    request = store.get_request(request_id)
    if request is None:
        return {"ok": False, "tracking": None,
                "message": f"درخواستی با شماره {request_id} پیدا نشد؛ "
                           "اول مرحله «ثبت درخواست تعمیراتی» را انجام بده."}
    if request["status"] == "رد شده":
        return {"ok": False, "tracking": request["tracking"],
                "message": f"درخواست {request['tracking']} قبلاً رد شده است."}
    if request["status"] == "اتمام شده":
        return {"ok": False, "tracking": request["tracking"],
                "message": f"درخواست {request['tracking']} اتمام شده است؛ "
                           "درخواست تمام‌شده را نمی‌شود رد کرد."}
    open_order = _open_work_order_for_request(request["tracking"])
    if open_order is not None:
        return {"ok": False, "tracking": request["tracking"],
                "message": f"نمی‌توانم درخواست {request['tracking']} را رد کنم؛ "
                           f"حکم کار {open_order['tracking']} هنوز باز است. "
                           "اول حکم کار را لغو کن، بعد درخواست را رد کن."}
    store.reject_request(request["tracking"], reason)
    return {"ok": True, "tracking": request["tracking"],
            "message": f"درخواست {request['tracking']} رد شد.\n"
                       "خرابی‌هایش هنوز بازند؛ برای ادامه، ارزیابی تازه ثبت کن "
                       "و خرابی‌ها را آنجا دوباره ثبت کن."}


def register_work_order_step(request_id: str, garage: str = "",
                             date: str | None = None, created_by: str = "شما",
                             extra: dict | None = None) -> dict:
    """قدم 6 (صدور مستقیم، فرم‌ها): یک حکم کار برای همه خرابی‌های بدون حکم.

    garage نام تعمیرگاه است؛ اگر تعمیرگاه نبود، با حداقل اطلاعات
    ساخته می‌شود (مشخصاتش را بعداً کامل کن). صدور از چت از مودال
    گروه‌بندی می‌گذرد (prepare_work_order_grouping_step) تا کاربر
    خودش انتخاب کند هر دسته خرابی در کدام حکم کار مشترک باشد
    (راوند ۵۴)؛ این مسیر مستقیم برای فرم‌ها و seed می‌ماند.
    """
    request = store.get_request(request_id)
    if request is None:
        return {"ok": False, "tracking": None,
                "message": f"درخواستی با شماره {request_id} پیدا نشد؛ "
                           "اول مرحله «ثبت درخواست تعمیراتی» را انجام بده."}
    if request["status"] not in ("تایید شده", "در حال انجام"):
        return {"ok": False, "tracking": None,
                "message": f"نمی‌توانم حکم کار ثبت کنم؛ درخواست {request['tracking']} "
                           f"وضعیت «{request['status']}» دارد و هنوز تایید نشده است. "
                           "اول مرحله «تایید درخواست» را انجام بده."}
    if not (garage or "").strip():
        return {"ok": False, "tracking": None,
                "message": "نام تعمیرگاه را بگو؛ حکم کار بدون تعمیرگاه ثبت نمی‌شود."}
    existing_garage = store.get_garage_by_name(garage)
    garage_record = existing_garage or store.get_or_create_garage(garage)
    try:
        record = store.add_work_order(request_id, shop=garage_record["name"],
                                      garage_id=garage_record["tracking"],
                                      date=date, created_by=created_by, extra=extra)
    except ValueError as exc:
        return {"ok": False, "tracking": None, "message": str(exc)}
    new_note = "" if existing_garage is not None else (
        f"تعمیرگاه «{garage_record['name']}» تازه ثبت شد؛ مشخصاتش (شهر، مدیر، تلفن) را بعداً کامل کن.\n")
    return {"ok": True, "tracking": record["tracking"],
            "message": f"حکم کار ثبت شد. شماره رهگیری: {record['tracking']} | "
                       f"تعمیرگاه: {garage_record['name']} | تاریخ: {record['date']} | "
                       f"خرابی‌ها: {len(record.get('fault_ids') or [])}\n"
                       f"{new_note}"
                       f"درخواست {request['tracking']} «در حال انجام» شد.\n"
                       "مرحله بعدی: تعمیرکار و قطعات را اضافه کن، بعد حکم کار را ببند."}


def prepare_work_order_grouping_step(request_id: str,
                                     garage: str = "") -> dict:
    """قدم 6 (چت): مودال گروه‌بندی خرابی‌ها را آماده کن، حکم صادر نکن.

    قانون وحید (راوند ۵۴): وقتی کاربر تولید حکم کار خواست، مودال باز
    می‌شود و خودش انتخاب می‌کند هر دسته خرابی در کدام حکم کار مشترک
    قرار بگیرد؛ صدور واقعی با create_grouped_work_orders_step و
    انتخاب کاربر در مودال است. garage اگر کاربر در چت گفته باشد،
    پیش‌فرض تعمیرگاه گروه اول مودال می‌شود (اختیاری است).
    """
    request = store.get_request(request_id)
    if request is None:
        return {"ok": False, "tracking": None,
                "message": f"درخواستی با شماره {request_id} پیدا نشد؛ "
                           "اول مرحله «ثبت درخواست تعمیراتی» را انجام بده."}
    if request["status"] not in ("تایید شده", "در حال انجام"):
        return {"ok": False, "tracking": None,
                "message": f"نمی‌توانم حکم کار صادر کنم؛ درخواست {request['tracking']} "
                           f"وضعیت «{request['status']}» دارد. "
                           "فقط درخواست تاییدشده یا در حال انجام به حکم کار تبدیل می‌شود."}
    faults = store.unassigned_faults_for_request(request["tracking"])
    if not faults:
        open_orders = [w for w in store.work_orders_for_request(request["tracking"])
                       if w.get("status") not in ("بسته شده", "لغو شده")]
        if open_orders:
            ids = "، ".join(w["tracking"] for w in open_orders)
            return {"ok": False, "tracking": request["tracking"],
                    "message": f"همه خرابی‌های درخواست {request['tracking']} در حکم کارهای "
                               f"باز هستند ({ids})؛ خرابی بدون حکم کاری برای صدور نمانده است."}
        return {"ok": False, "tracking": request["tracking"],
                "message": f"درخواست {request['tracking']} خرابی بازی ندارد؛ "
                           "حکم کاری برای صدور نیست."}
    payload = {
        "request_id": request["tracking"],
        "plate": request.get("plate") or "",
        "request_status": request["status"],
        "default_shop": (garage or "").strip(),
        "faults": [{"tracking": f["tracking"],
                    "description": f["description"],
                    "severity": f.get("severity") or "",
                    "impact": f.get("impact"),
                    "subsystem": f.get("subsystem") or ""}
                   for f in faults],
    }
    fault_lines = "\n".join(
        f"- {f['tracking']} — {f['description']}" for f in payload["faults"])
    return {"ok": True, "tracking": request["tracking"],
            "needs_grouping": True,
            "pending_work_order_grouping": payload,
            "message": "مودال گروه‌بندی خرابی‌ها باز می‌شود؛ انتخاب کن هر دسته "
                       "خرابی در کدام حکم کار مشترک قرار بگیرد، بعد «تبدیل به "
                       "حکم کار» را بزن تا به تعداد گروه‌ها حکم کار صادر شود.\n"
                       f"درخواست: {request['tracking']} (پلاک {payload['plate']})\n"
                       f"خرابی‌های بدون حکم کار ({len(faults)}):\n{fault_lines}"}


def create_grouped_work_orders_step(request_id: str, groups: list[dict],
                                    date: str | None = None,
                                    created_by: str = "شما") -> dict:
    """انتخاب مودال گروه‌بندی را به حکم کارها تبدیل کن (راوند ۵۴).

    هر گروه یک حکم کار می‌شود؛ تعمیرگاه هر گروه اختیاری است و اگر
    نامش داده شد و نبود، با حداقل اطلاعات ساخته می‌شود (مثل صدور
    مستقیم). درخواست «در حال انجام» می‌شود تا اتمام همه حکم‌هایش.
    """
    request = store.get_request(request_id)
    if request is None:
        return {"ok": False, "tracking": None, "trackings": [],
                "message": f"درخواستی با شماره {request_id} پیدا نشد."}
    # اول اعتبارسنجی سبک تا تعمیرگاه بی‌خود ساخته نشود؛ اعتبارسنجی
    # کامل و اتمیک در store.create_grouped_work_orders است.
    unassigned_ids = {f["tracking"] for f in
                      store.unassigned_faults_for_request(request["tracking"])}
    seen: set[str] = set()
    for group in groups or []:
        for fault_id in group.get("fault_ids") or []:
            fault_id = (fault_id or "").strip().upper()
            if fault_id in seen:
                return {"ok": False, "tracking": None, "trackings": [],
                        "message": f"خرابی {fault_id} در دو گروه آمده است؛ "
                                   "هر خرابی فقط در یک حکم کار باشد."}
            seen.add(fault_id)
            if fault_id not in unassigned_ids:
                return {"ok": False, "tracking": None, "trackings": [],
                        "message": f"خرابی {fault_id} باز و بدون حکم کار نیست "
                                   "(یا رفع شده یا در حکم کار باز دیگری است)."}
    resolved_groups = []
    new_garages = []
    for group in groups or []:
        shop = (group.get("shop") or "").strip()
        garage_id = (group.get("garage_id") or "").strip()
        if shop and not garage_id:
            existing = store.get_garage_by_name(shop)
            garage_record = existing or store.get_or_create_garage(shop)
            garage_id = garage_record["tracking"]
            shop = garage_record["name"]
            if existing is None:
                new_garages.append(shop)
        resolved_groups.append({"fault_ids": group.get("fault_ids") or [],
                                "shop": shop, "garage_id": garage_id})
    try:
        records = store.create_grouped_work_orders(
            request["tracking"], resolved_groups, date=date,
            created_by=created_by)
    except ValueError as exc:
        return {"ok": False, "tracking": None, "trackings": [],
                "message": str(exc)}
    lines = []
    for record in records:
        fault_ids = "، ".join(record["fault_ids"])
        shop_text = f" | تعمیرگاه: {record['shop']}" if record["shop"] else ""
        lines.append(f"حکم کار ثبت شد. شماره رهگیری: {record['tracking']}{shop_text} | "
                     f"تاریخ: {record['date']} | خرابی‌ها: {fault_ids}")
    if new_garages:
        lines.append("تعمیرگاه تازه ثبت شد: " + "، ".join(new_garages)
                     + "؛ مشخصاتشان را بعداً کامل کن.")
    lines.append(f"درخواست {request['tracking']} «در حال انجام» شد؛ "
                 "تا اتمام همه حکم کارهایش بسته نمی‌شود.")
    lines.append("مرحله بعدی: تعمیرکار و قطعات هر حکم کار را اضافه کن، "
                 "بعد حکم کارها را ببند.")
    return {"ok": True, "tracking": records[0]["tracking"],
            "trackings": [r["tracking"] for r in records],
            "message": "\n".join(lines)}


def cancel_work_order_step(work_order_id: str, reason: str = "") -> dict:
    """قدم 6 (جایگزین بستن): حکم کار باز را لغو کن.

    حکم کار بسته‌شده را نمی‌شود لغو کرد (خرابی‌هایش رفع شده‌اند و
    ارزیابی سیستمی ساخته شده است). بعد از لغو، خرابی‌هایش بدون حکم
    می‌شوند (راوند ۵۴) و درخواست تا صدور و اتمام حکم تازه برای
    آن‌ها «در حال انجام» می‌ماند و اتمام نمی‌شود؛ یا درخواست رد
    می‌شود (اگر حکم کار باز دیگری نداشته باشد).
    """
    order = store.get_work_order(work_order_id)
    if order is None:
        return {"ok": False, "tracking": None,
                "message": f"حکم کاری با شماره {work_order_id} پیدا نشد."}
    if order.get("status") == "بسته شده":
        return {"ok": False, "tracking": order["tracking"],
                "message": f"حکم کار {order['tracking']} بسته شده است؛ "
                           "حکم کار بسته‌شده را نمی‌شود لغو کرد."}
    if order.get("status") == "لغو شده":
        return {"ok": False, "tracking": order["tracking"],
                "message": f"حکم کار {order['tracking']} قبلاً لغو شده است."}
    fault_ids = store.fault_ids_for_work_order(order["tracking"])
    store.cancel_work_order(order["tracking"], reason)
    request_id = order["request_id"]
    request = store.get_request(request_id)
    status_text = request["status"] if request else "در حال انجام"
    fault_text = ("خرابی‌هایش (" + "، ".join(fault_ids) + ") بدون حکم کار شدند؛ "
                  if fault_ids else "")
    return {"ok": True, "tracking": order["tracking"],
            "message": f"حکم کار {order['tracking']} لغو شد.\n"
                       f"{fault_text}درخواست {request_id} «{status_text}» می‌ماند و "
                       "تا صدور و اتمام حکم کار تازه برای آن خرابی‌ها اتمام نمی‌شود؛ "
                       "می‌شود حکم کار تازه صادر کرد (مودال گروه‌بندی) یا درخواست را رد کرد."}


def _resolve_personnel(personnel: str) -> dict | None:
    """پرسنل را با کد پرسنلی (PER-001) یا نام پیدا کن.

    اگر نام چند نفر را داد، None برمی‌گردد (باید کد پرسنلی بدهی).
    """
    text = (personnel or "").strip()
    if not text:
        return None
    if text.upper().startswith("PER-"):
        return store.get_personnel(text)
    matches = store.search_personnel(text)
    if len(matches) == 1:
        return matches[0]
    return None


def _resolve_garage(garage: str) -> dict | None:
    """تعمیرگاه را با شماره رهگیری (GRG-001) یا نام پیدا کن."""
    text = (garage or "").strip()
    if not text:
        return None
    if text.upper().startswith("GRG-"):
        return store.get_garage(text)
    return store.get_garage_by_name(text)


def assign_mechanic_to_garage_step(garage: str, personnel: str) -> dict:
    """یک پرسنل را به تعمیرکاران یک تعمیرگاه اضافه کن."""
    garage_record = _resolve_garage(garage)
    if garage_record is None:
        return {"ok": False, "tracking": None,
                "message": f"تعمیرگاهی با نام «{garage}» پیدا نشد؛ اول تعمیرگاه را ثبت کن."}
    person = _resolve_personnel(personnel)
    if person is None:
        return {"ok": False, "tracking": None,
                "message": f"پرسنلی با نام/کد «{personnel}» پیدا نشد (اگر چند نفر با این نام هست، کد پرسنلی را بده)."}
    store.assign_mechanic_to_garage(garage_record["tracking"], person["code"])
    return {"ok": True, "tracking": garage_record["tracking"],
            "message": f"«{person['first_name']} {person['last_name']}» ({person['code']}) "
                       f"به تعمیرکاران تعمیرگاه «{garage_record['name']}» اضافه شد."}


def remove_mechanic_from_garage_step(garage: str, personnel: str) -> dict:
    """تعمیرکار را از تعمیرکاران یک تعمیرگاه بردار (راوند ۷۰).

    فقط اتصال به تعمیرگاه حذف می‌شود؛ پرونده پرسنل سر جایش می‌ماند.
    اگر روی حکم باز همان تعمیرگاه ردیف دستمزد داشته باشد، حذف نمی‌شود
    و شماره حکم‌ها گفته می‌شود (قانون رکورد وصل). نام تکراری بین
    تعمیرکاران همان تعمیرگاه یعنی کد پرسنلی باید داده شود.
    """
    garage_record = _resolve_garage(garage)
    if garage_record is None:
        return {"ok": False, "tracking": None,
                "message": f"تعمیرگاهی با نام «{garage}» پیدا نشد."}
    mechanics = store.list_garage_mechanics(garage_record["tracking"])
    text = (personnel or "").strip()
    if text.upper().startswith("PER-"):
        matches = [m for m in mechanics
                   if m["code"].upper() == text.upper()]
    else:
        matches = [m for m in mechanics
                   if text and text in f"{m['first_name']} {m['last_name']}"]
    if not matches:
        return {"ok": False, "tracking": None,
                "message": f"«{personnel}» تعمیرکار تعمیرگاه "
                           f"«{garage_record['name']}» نیست."}
    if len(matches) > 1:
        listing = "، ".join(
            f"{m['code']} (نرخ عادی {m.get('hourly_rate') or 0:,.0f})"
            for m in matches)
        return {"ok": False, "tracking": None,
                "message": f"چند تعمیرکار با این نام در تعمیرگاه هست: {listing}؛ "
                           "کد پرسنلی کسی را که باید برداشته شود بگو."}
    person = matches[0]
    open_orders = store.open_work_orders_for_garage_mechanic(
        garage_record["tracking"], person["code"])
    if open_orders:
        numbers = "، ".join(o["tracking"] for o in open_orders)
        return {"ok": False, "tracking": None,
                "message": f"«{person['first_name']} {person['last_name']}» "
                           f"({person['code']}) روی حکم کار باز تعمیرگاه "
                           f"«{garage_record['name']}» ردیف دستمزد دارد: {numbers}؛ "
                           "اول آن حکم‌ها را ببند یا ردیفش را از حکم بردار، "
                           "بعد از تعمیرگاه برداشته می‌شود."}
    removed = store.remove_mechanic_from_garage(
        garage_record["tracking"], person["code"])
    if removed is None:
        return {"ok": False, "tracking": None,
                "message": f"«{personnel}» تعمیرکار تعمیرگاه "
                           f"«{garage_record['name']}» نیست."}
    return {"ok": True, "tracking": garage_record["tracking"],
            "message": f"«{person['first_name']} {person['last_name']}» "
                       f"({person['code']}) از تعمیرکاران تعمیرگاه "
                       f"«{garage_record['name']}» برداشته شد؛ "
                       "پرونده پرسنلش سر جایش ماند."}


def add_mechanic_to_work_order_step(work_order_id: str, personnel: str,
                                    hours_normal: float = 0,
                                    hours_overtime: float = 0) -> dict:
    """تعمیرکار را با ساعت عادی و اضافه‌کاری‌اش به حکم کار اضافه کن.

    فقط تعمیرکاران همان تعمیرگاه مجازند؛ اگر پرسنل تعمیرکار آن
    تعمیرگاه نباشد، خطا می‌دهد و راه‌حل را می‌گوید.
    """
    order = store.get_work_order(work_order_id)
    if order is None:
        return {"ok": False, "tracking": None,
                "message": f"حکم کاری با شماره {work_order_id} پیدا نشد."}
    if order.get("status") in ("بسته شده", "لغو شده"):
        return {"ok": False, "tracking": None,
                "message": f"حکم کار {order['tracking']} {order.get('status')} است؛ "
                           "دیگر نمی‌شود تعمیرکار اضافه کرد."}
    person = _resolve_personnel(personnel)
    if person is None:
        return {"ok": False, "tracking": None,
                "message": f"پرسنلی با نام/کد «{personnel}» پیدا نشد (اگر چند نفر با این نام هست، کد پرسنلی را بده)."}
    garage_id = order.get("garage_id") or ""
    # زنجیره همیشه اجباری است (وحید ۲۰۲۶-۱۲-۱۴): حکم بدون تعمیرگاه
    # تعمیرکار نمی‌گیرد.
    if not garage_id:
        return {"ok": False, "tracking": None,
                "message": f"حکم کار {order['tracking']} تعمیرگاه ندارد؛ اول تعمیرگاه "
                           "حکم کار را مشخص کن، بعد تعمیرکار همان تعمیرگاه را اضافه کن."}
    garage = store.get_garage(garage_id) if garage_id else None
    if garage is not None and not store.is_garage_mechanic(garage["tracking"], person["code"]):
        return {"ok": False, "tracking": None,
                "message": f"«{person['first_name']} {person['last_name']}» تعمیرکار تعمیرگاه "
                           f"«{garage['name']}» نیست؛ اول او را به تعمیرکاران آن تعمیرگاه اضافه کن."}
    store.add_work_order_mechanic(order["tracking"], person["code"],
                                  hours_normal, hours_overtime)
    cost = store.work_order_cost(order["tracking"])
    return {"ok": True, "tracking": order["tracking"],
            "message": f"تعمیرکار اضافه شد: {person['first_name']} {person['last_name']} "
                       f"({person['code']}) — {hours_normal} ساعت عادی + {hours_overtime} ساعت اضافه‌کاری.\n"
                       f"هزینه حکم کار تا اینجا: {cost['total']:,.0f} (قطعات {cost['parts_total']:,.0f} + دستمزد {cost['labor_total']:,.0f})"}


# ارقام فارسی/عربی → لاتین، برای عددهایی که مدل/کاربر رشته‌ای می‌فرستد.
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _parse_row_number(value, label: str) -> float:
    """عدد ردیف حکم کار را بخوان؛ ارقام فارسی و جداکننده هزارگان قبول است."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{label} باید عدد معتبر باشد.")
    if isinstance(value, str):
        text = (value.strip().translate(_FA_DIGITS)
                .replace(",", "").replace("٬", "").replace("٫", ".")
                .replace(" ", ""))
        try:
            return float(text)
        except ValueError:
            raise ValueError(f"{label} باید عدد معتبر باشد.") from None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} باید عدد معتبر باشد.") from None


def _mechanic_rows(work_order_id: str, personnel: str) -> list[dict]:
    """ردیف‌های دستمزد حکم کار که با کد پرسنلی یا نام جورند."""
    mechanics = store.list_work_order_mechanics(work_order_id)
    text = (personnel or "").strip()
    if text.upper().startswith("PER-"):
        return [m for m in mechanics
                if m["personnel_code"].upper() == text.upper()]
    return [m for m in mechanics
            if text and text in f"{m.get('first_name') or ''} {m.get('last_name') or ''}"]


def _part_rows(work_order_id: str, part: str) -> list[dict]:
    """ردیف‌های قطعه حکم کار که با شناسه PART-<id> یا نام جورند."""
    parts = store.list_work_order_parts(work_order_id)
    text = (part or "").strip()
    if text.upper().startswith("PART-") and text[5:].isdigit():
        return [p for p in parts if p["id"] == int(text[5:])]
    return [p for p in parts if text and p["part_name"] == text]


def _open_work_order_or_error(work_order_id: str, row_label: str):
    """حکم کار باز را برگردان؛ نبود/بسته/لغوشده یعنی (None, نتیجه خطا)."""
    order = store.get_work_order(work_order_id)
    if order is None:
        return None, {"ok": False, "tracking": None,
                      "message": f"حکم کاری با شماره {work_order_id} پیدا نشد."}
    if order.get("status") in ("بسته شده", "لغو شده"):
        return None, {"ok": False, "tracking": None,
                      "message": f"حکم کار {order['tracking']} {order.get('status')} است؛ "
                                 f"{row_label} ویرایش نمی‌شود."}
    return order, None


def _cost_line(work_order_id: str) -> str:
    cost = store.work_order_cost(work_order_id)
    return (f"هزینه حکم کار تا اینجا: {cost['total']:,.0f} "
            f"(قطعات {cost['parts_total']:,.0f} + دستمزد {cost['labor_total']:,.0f})")


def edit_mechanic_hours_step(work_order_id: str, personnel: str,
                             normal_hours=None, overtime_hours=None) -> dict:
    """ساعت‌های ردیف دستمزد را ویرایش کن (راوند ۶۴، وحید).

    فقط ساعتی که گفته شده عوض می‌شود؛ نام تکراری بین ردیف‌های حکم
    یعنی کد پرسنلی خواسته می‌شود (مثل حذف ردیف). هزینه ردیف از
    نرخ‌های پرونده پرسنل دوباره حساب می‌شود.
    """
    order, error = _open_work_order_or_error(work_order_id, "ردیف دستمزدش")
    if error is not None:
        return error
    if normal_hours is None and overtime_hours is None:
        return {"ok": False, "tracking": None,
                "message": "ساعت تازه را بگو: ساعت عادی، اضافه‌کاری، یا هر دو."}
    try:
        normal = (None if normal_hours is None
                  else _parse_row_number(normal_hours, "ساعت عادی"))
        overtime = (None if overtime_hours is None
                    else _parse_row_number(overtime_hours, "ساعت اضافه‌کاری"))
    except ValueError as exc:
        return {"ok": False, "tracking": None, "message": str(exc)}
    rows = _mechanic_rows(order["tracking"], personnel)
    if not rows:
        return {"ok": False, "tracking": None,
                "message": f"«{personnel}» در تعمیرکاران حکم کار {order['tracking']} نیست."}
    if len(rows) > 1:
        listing = "، ".join(
            f"{m['personnel_code']} (نرخ عادی {m.get('hourly_rate') or 0:,.0f}، "
            f"نرخ اضافه‌کاری {m.get('overtime_rate') or 0:,.0f}، "
            f"{m['hours_normal']:g} ساعت عادی + {m['hours_overtime']:g} ساعت اضافه‌کاری)"
            for m in rows)
        return {"ok": False, "tracking": None,
                "message": f"چند ردیف با این نام در حکم هست: {listing}؛ "
                           "کد پرسنلی ردیفی را که باید ویرایش شود بگو."}
    row = rows[0]
    try:
        result = store.update_work_order_mechanic_hours(
            order["tracking"], row["personnel_code"], normal, overtime)
    except ValueError as exc:
        return {"ok": False, "tracking": None, "message": str(exc)}
    old, new = result["old"], result["new"]
    row_cost = (new["hours_normal"] * (row.get("hourly_rate") or 0)
                + new["hours_overtime"] * (row.get("overtime_rate") or 0))
    return {"ok": True, "tracking": order["tracking"],
            "message": f"ساعت‌های ردیف دستمزد ویرایش شد: "
                       f"{row.get('first_name') or ''} {row.get('last_name') or ''} "
                       f"({row['personnel_code']}) در حکم کار {order['tracking']} — "
                       f"عادی {old['hours_normal']:g} ← {new['hours_normal']:g} ساعت، "
                       f"اضافه‌کاری {old['hours_overtime']:g} ← {new['hours_overtime']:g} ساعت؛ "
                       f"هزینه این ردیف: {row_cost:,.0f}.\n"
                       f"{_cost_line(order['tracking'])}"}


def edit_part_in_work_order_step(work_order_id: str, part: str,
                                 quantity=None, unit_price=None,
                                 name: str | None = None) -> dict:
    """ردیف قطعه را ویرایش کن: تعداد/قیمت واحد/نام (راوند ۶۴).

    فقط فیلد گفته‌شده عوض می‌شود؛ شناسه PART-<id> دقیقاً همان ردیف
    است و نام تکراری یعنی شناسه ردیف خواسته می‌شود.
    """
    order, error = _open_work_order_or_error(work_order_id, "ردیف قطعه‌اش")
    if error is not None:
        return error
    if quantity is None and unit_price is None and name is None:
        return {"ok": False, "tracking": None,
                "message": "مقدار تازه را بگو: تعداد، قیمت واحد، یا نام قطعه."}
    try:
        clean_quantity = (None if quantity is None
                          else _parse_row_number(quantity, "تعداد قطعه"))
        clean_price = (None if unit_price is None
                       else _parse_row_number(unit_price, "قیمت واحد قطعه"))
    except ValueError as exc:
        return {"ok": False, "tracking": None, "message": str(exc)}
    rows = _part_rows(order["tracking"], part)
    if not rows:
        return {"ok": False, "tracking": None,
                "message": f"قطعه «{part}» در حکم کار {order['tracking']} نیست."}
    if len(rows) > 1:
        listing = "، ".join(
            f"PART-{p['id']} ({p['quantity']:g} عدد × {p['unit_price']:,.0f})"
            for p in rows)
        return {"ok": False, "tracking": None,
                "message": f"چند ردیف با این نام در حکم هست: {listing}؛ "
                           "شناسه ردیفی را که باید ویرایش شود بگو."}
    row = rows[0]
    try:
        result = store.update_work_order_part(
            order["tracking"], row["id"], clean_quantity, clean_price, name)
    except ValueError as exc:
        return {"ok": False, "tracking": None, "message": str(exc)}
    old, new = result["old"], result["new"]
    return {"ok": True, "tracking": order["tracking"],
            "message": f"ردیف قطعه ویرایش شد: PART-{new['id']} در حکم کار "
                       f"{order['tracking']} — نام «{old['part_name']}» ← «{new['part_name']}»، "
                       f"تعداد {old['quantity']:g} ← {new['quantity']:g}، "
                       f"قیمت واحد {old['unit_price']:,.0f} ← {new['unit_price']:,.0f}؛ "
                       f"هزینه این ردیف: {new['quantity'] * new['unit_price']:,.0f}.\n"
                       f"{_cost_line(order['tracking'])}"}


def remove_mechanic_from_work_order_step(work_order_id: str, personnel: str) -> dict:
    """ردیف دستمزد تعمیرکار را از حکم کار حذف کن (راوند ۵۹، وحید).

    برای ردیف تکراری/اشتباه است؛ خود پرسنل و حکم کار سر جایشان می‌مانند.
    نام تکراری بین ردیف‌های حکم یعنی باید کد پرسنلی داده شود.
    """
    order = store.get_work_order(work_order_id)
    if order is None:
        return {"ok": False, "tracking": None,
                "message": f"حکم کاری با شماره {work_order_id} پیدا نشد."}
    if order.get("status") in ("بسته شده", "لغو شده"):
        return {"ok": False, "tracking": None,
                "message": f"حکم کار {order['tracking']} {order.get('status')} است؛ "
                           "ردیف دستمزدش حذف نمی‌شود."}
    rows = _mechanic_rows(order["tracking"], personnel)
    if not rows:
        return {"ok": False, "tracking": None,
                "message": f"«{personnel}» در تعمیرکاران حکم کار {order['tracking']} نیست."}
    if len(rows) > 1:
        listing = "، ".join(
            f"{m['personnel_code']} (نرخ عادی {m.get('hourly_rate') or 0:,.0f})"
            for m in rows)
        return {"ok": False, "tracking": None,
                "message": f"چند ردیف با این نام در حکم هست: {listing}؛ "
                           "کد پرسنلی ردیفی را که باید حذف شود بگو."}
    row = rows[0]
    store.remove_work_order_mechanic(order["tracking"], row["personnel_code"])
    cost = store.work_order_cost(order["tracking"])
    return {"ok": True, "tracking": order["tracking"],
            "message": f"ردیف دستمزد حذف شد: {row.get('first_name') or ''} "
                       f"{row.get('last_name') or ''} ({row['personnel_code']}) "
                       f"از حکم کار {order['tracking']}.\n"
                       f"هزینه حکم کار تا اینجا: {cost['total']:,.0f} "
                       f"(قطعات {cost['parts_total']:,.0f} + دستمزد {cost['labor_total']:,.0f})"}


def remove_part_from_work_order_step(work_order_id: str, part_name: str) -> dict:
    """ردیف قطعه را از حکم کار حذف کن (راوند ۵۹)."""
    order = store.get_work_order(work_order_id)
    if order is None:
        return {"ok": False, "tracking": None,
                "message": f"حکم کاری با شماره {work_order_id} پیدا نشد."}
    if order.get("status") in ("بسته شده", "لغو شده"):
        return {"ok": False, "tracking": None,
                "message": f"حکم کار {order['tracking']} {order.get('status')} است؛ "
                           "ردیف قطعه‌اش حذف نمی‌شود."}
    removed = store.remove_work_order_part(order["tracking"], part_name)
    if not removed:
        return {"ok": False, "tracking": None,
                "message": f"قطعه «{part_name}» در حکم کار {order['tracking']} نیست."}
    cost = store.work_order_cost(order["tracking"])
    return {"ok": True, "tracking": order["tracking"],
            "message": f"ردیف قطعه حذف شد: {part_name} از حکم کار {order['tracking']}.\n"
                       f"هزینه حکم کار تا اینجا: {cost['total']:,.0f} "
                       f"(قطعات {cost['parts_total']:,.0f} + دستمزد {cost['labor_total']:,.0f})"}


def add_part_to_work_order_step(work_order_id: str, part_name: str,
                                quantity: float = 1, unit_price: float = 0) -> dict:
    """قطعه را دستی به حکم کار اضافه کن (نام + تعداد + قیمت واحد)."""
    order = store.get_work_order(work_order_id)
    if order is None:
        return {"ok": False, "tracking": None,
                "message": f"حکم کاری با شماره {work_order_id} پیدا نشد."}
    if order.get("status") in ("بسته شده", "لغو شده"):
        return {"ok": False, "tracking": None,
                "message": f"حکم کار {order['tracking']} {order.get('status')} است؛ "
                           "دیگر نمی‌شود قطعه اضافه کرد."}
    if not (part_name or "").strip():
        return {"ok": False, "tracking": None,
                "message": "نام قطعه را بگو."}
    store.add_work_order_part(order["tracking"], part_name, quantity, unit_price)
    cost = store.work_order_cost(order["tracking"])
    return {"ok": True, "tracking": order["tracking"],
            "message": f"قطعه اضافه شد: {part_name} — {quantity:g} عدد × {unit_price:,.0f}.\n"
                       f"هزینه حکم کار تا اینجا: {cost['total']:,.0f} (قطعات {cost['parts_total']:,.0f} + دستمزد {cost['labor_total']:,.0f})"}


def complete_work_order_step(work_order_id: str, end_date: str | None = None) -> dict:
    """حکم کار و انتقال خرابی‌های باقی‌مانده را به‌صورت اتمیک ببند."""
    try:
        result = store.complete_work_order_and_rollover(work_order_id, end_date)
    except ValueError as exc:
        return {"ok": False, "tracking": None, "message": str(exc)}
    if result is None:
        order = store.get_work_order(work_order_id)
        if order is None:
            message = f"حکم کاری با شماره {work_order_id} پیدا نشد."
        elif order.get("status") == "بسته شده":
            message = f"حکم کار {order['tracking']} قبلاً بسته شده است."
        else:
            message = f"حکم کار {order['tracking']} لغو شده است؛ حکم کار لغوشده را نمی‌شود بست."
        return {"ok": False, "tracking": order.get("tracking") if order else None,
                "message": message}
    order = result["order"]
    evaluation = result["evaluation"]
    cost = store.work_order_cost(order["tracking"])
    readiness_note = f"آمادگی فعلی: {evaluation['readiness']}٪ · وضعیت: {evaluation['status']}. "
    if result["remaining_count"]:
        remaining_note = (f"ارزیابی سیستمی {evaluation['tracking']} با "
                          f"{result['remaining_count']} خرابی باقی‌مانده ثبت شد؛ {readiness_note}")
    else:
        remaining_note = (f"ارزیابی سیستمی {evaluation['tracking']} بدون خرابی ثبت شد؛ "
                          f"{readiness_note}")
    # راوند ۵۴: درخواست فقط با اتمام همه حکم‌هایش اتمام می‌شود.
    if result.get("request_completed"):
        request_note = (f"درخواست {result['request_id']} «اتمام شده» شد؛ "
                        "روال این خودرو کامل شد.")
    else:
        open_ids = result.get("open_work_order_ids") or []
        unassigned = store.unassigned_faults_for_request(result["request_id"])
        parts = []
        if open_ids:
            parts.append(f"{len(open_ids)} حکم کار باز مانده است "
                         f"({'، '.join(open_ids)})")
        if unassigned:
            parts.append(f"{len(unassigned)} خرابی بدون حکم کار مانده است "
                         f"({'، '.join(f['tracking'] for f in unassigned)})؛ "
                         "برای آن‌ها حکم کار صادر کن")
        request_note = (f"درخواست {result['request_id']} هنوز «در حال انجام» است؛ "
                        + "؛ ".join(parts) + ".")
    return {"ok": True, "tracking": order["tracking"],
            "message": f"حکم کار {order['tracking']} بسته شد. تاریخ پایان: {order['end_date']} | "
                       f"خرابی‌های رفع‌شده: {len(result['fixed_ids'])} | هزینه نهایی: {cost['total']:,.0f}\n"
                       f"{remaining_note}{request_note}"}


def work_order_cost_step(work_order_id: str) -> dict:
    """هزینه یک حکم کار را حساب کن و نشان بده."""
    order = store.get_work_order(work_order_id)
    if order is None:
        return {"ok": False, "tracking": None,
                "message": f"حکم کاری با شماره {work_order_id} پیدا نشد."}
    cost = store.work_order_cost(order["tracking"])
    lines = [f"هزینه حکم کار {order['tracking']}:"]
    for part in cost["parts"]:
        lines.append(f"- [PART-{part['id']}] قطعه: {part['part_name']} — {part['quantity']:g} × {part['unit_price']:,.0f} = {part['quantity'] * part['unit_price']:,.0f}")
    for mechanic in cost["mechanics"]:
        name = f"{mechanic.get('first_name') or ''} {mechanic.get('last_name') or ''}".strip()
        lines.append(f"- [{mechanic['personnel_code']}] تعمیرکار: {name} — {mechanic['hours_normal']:g} ساعت عادی + {mechanic['hours_overtime']:g} اضافه‌کاری = {mechanic['cost']:,.0f}")
    lines.append(f"مجموع قطعات: {cost['parts_total']:,.0f} | مجموع دستمزد: {cost['labor_total']:,.0f}")
    lines.append(f"هزینه نهایی: {cost['total']:,.0f}")
    return {"ok": True, "tracking": order["tracking"], "message": "\n".join(lines)}
