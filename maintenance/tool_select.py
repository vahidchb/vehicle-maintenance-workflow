"""انتخاب پویای ابزار — به مدل فقط ابزارهایی را بفرست که لازم دارد.

ایده (از وحید): به‌جای اینکه هر بار همه ۲۵ ابزار را
بفرستیم، فقط ابزارهای مربوط به «درخواست فعلی» را می‌فرستیم.
انتخاب قطعی (deterministic) است — فراخوانی اضافه‌ای به مدل نیست
و با فلسفه workflow صریح این پروژه جور است.

ابزارها سه دسته‌اند:
1. همیشه‌روشن (core): از هر حالتی معتبرند — جستجوی خودرو،
   ثبت تجهیز، سرچ مقاله، خواندن مقاله، گزارش، جستجوی بانک خرابی
   و ثبت یگان.
2. جستجوهای فقط‌خواندنی: وقتی پیام کاربر به جستجو/لیست/گزارش یا
   یک شماره رهگیری یا یک حوزه (یگان، تعمیرگاه، پرسنل) اشاره کند.
3. ابزار مرحله: فقط ابزار قدم بعدی خودروی فعال، از روی
   workflow.current_stage(plate) — مثلا اگر خودرو ثبت شده و
   ارزیابی ندارد، فقط register_evaluation اضافه می‌شود.

راوند ۲۹ (بارگذاری تنبل — اصل وحید): چت تازه که کانتکسی ندارد،
هیچ‌چیز را از قبل لود نمی‌کند؛ با هر پیام، از روی حرف کاربر فهمیده
می‌شود دارد درباره چه چیزی حرف می‌زند و فقط همان داده/ابزارها
می‌آیند. پس دسته ۲ و ۳ فقط وقتی اضافه می‌شوند که پیام به آن‌ها
اشاره کند؛ پیام سلام فقط core را می‌بیند.

اگر هیچ پلاکی در بحث نیست، ابزارهای راه‌اندازی (ثبت تعمیرگاه و
پرسنل و اتصال مکانیک به تعمیرگاه) فقط وقتی می‌آیند که پیام هم به
آن حوزه اشاره کند و هم فعل ثبت/اضافه داشته باشد.

خودروی فعال (active_plate) دو منبع دارد:
- سشن: پلاکی که در دورهای قبلی با آن کار شده (در session_memory).
- پیام فعلی کاربر: اگر پلاک ثبت‌شده‌ای در آن باشد، همان برنده است
  (کاربر وسط مکالمه خودرو را عوض کرده).

کلید قطع (kill-switch): اگر TOOL_SELECTION=off باشد (در .env)،
انتخاب خاموش می‌شود و همه ابزارها فرستاده می‌شوند — برای اینکه
بشود با/بدون انتخاب را با هم مقایسه کرد (A/B).
"""
import json
import re

from . import config, store, workflow
from .tools import TOOLS

# --- دسته‌های ابزار (با اسم؛ ترتیب نهایی همان ترتیب TOOLS است) ---

# همیشه‌روشن: از هر حالتی معتبرند.
CORE_TOOLS = [
    "search_vehicle",
    "register_equipment",
    "search_articles",
    "read_article",
    "run_report",
    "build_report",
    "search_fault_bank",
    "register_unit",
]

# جستجوهای فقط‌خواندنی: ارزان و از هر مرحله‌ای معتبرند.
SEARCH_TOOLS = [
    "search_repair_request",
    "search_evaluation",
    "search_work_order",
    "search_unit",
    "search_garage",
    "search_personnel",
]

# ابزارهای راه‌اندازی: وقتی هیچ پلاکی در بحث نیست، تا بشود اول
# یگان/تعمیرگاه/پرسنل را ثبت کرد (پرسنل نت اول ثبت می‌شوند).
SETUP_TOOLS = [
    "register_garage",
    "register_personnel",
    "add_mechanic_to_garage",
]

# ابزار قدم بعدی، بر اساس مرحله فعلی خودرو (کلید current_stage).
# مرحله evaluation دو ابزار می‌خواهد (ارزیابی جدید برای چرخه تازه،
# یا خرابی برای آخرین ارزیابی) و در تابع stage_tools جدا حساب می‌شود.
# رد درخواست در مرحله‌های repair_request و approval در دسترس است
# (در approval حکم کاری صادر نشده، پس رد مستقیم می‌شود) و لغو حکم کار
# در مرحله work_order؛ در مرحله work_order اول باید حکم کار لغو شود
# تا رد درخواست ممکن شود.
_STAGE_TOOLS = {
    "equipment": [],  # خودرو هنوز ثبت نشده؛ register_equipment در core هست
    # مرحله fault: خرابی بیشتر روی همان ارزیابی هم مجاز است، نه فقط
    # درخواست تعمیراتی (راوند ۴۹؛ قبلاً خرابی دوم ثبت نمی‌شد).
    "fault": ["register_fault", "register_repair_request"],
    "repair_request": ["approve_request", "reject_request"],
    # راوند ۶۶: ابزار راه‌اندازی (تعمیرگاه/پرسنل/تعمیرکار تعمیرگاه) در
    # مرحله حکم کار همیشه نمی‌آید (~۱٬۱۷۵ توکن)؛ سرنخ حوزه+فعل ثبت
    # یا قطعه/تعمیرکار+فعل آن‌ها را می‌آورد.
    "approval": ["register_work_order", "reject_request"],
    # راوند ۵۴: در مرحله حکم کار، صدور حکم تازه برای خرابی‌های بدون
    # حکم (مثلا بعد از لغو یک حکم) هم ممکن است — همان مودال گروه‌بندی.
    "work_order": ["register_work_order",
                   "add_mechanic_to_work_order", "add_part_to_work_order",
                   "remove_mechanic_from_work_order", "remove_part_from_work_order",
                   "edit_mechanic_hours", "edit_part_in_work_order",
                   "complete_work_order", "cancel_work_order"],
}

# ارقام فارسی و عربی به لاتین — کاربر پلاک را با ارقام فارسی می‌نویسد
# ولی پلاک در دیتابیس با ارقام لاتین ذخیره شده؛ برای اینکه پیدا شود،
# موقع مقایسه هر دو را به لاتین برمی‌گردانیم.
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_digits(text: str) -> str:
    """ارقام فارسی/عربی متن را به لاتین برگردان."""
    return str(text or "").translate(_DIGITS)


def normalize_digits(text: str) -> str:
    """ارقام فارسی/عربی متن را به لاتین برگردان."""
    return str(text or "").translate(_DIGITS)


# --- کاندیداهای پلاک از دل پیام (راوند ۲۹) ---
# قبلاً detect_plate برای پیدا کردن پلاک، همه پلاک‌های ثبت‌شده
# (۵۰۰ هزارتا) را با list_vehicles می‌خواند و زیررشته‌ای مقایسه
# می‌کرد — هر پیام چت دو بار این کار را می‌کرد و دقیقه‌ها طول می‌کشید.
# حالا برعکس است: از دل پیام، تکه‌های پلاک‌مانند درمی‌آیند و هر کدام
# با یک lookup ایندکس‌دار (get_vehicle) چک می‌شوند؛ چیزی که در پیام
# نیست، اصلاً خوانده نمی‌شود. پلاکِ «تازه» (هنوز ثبت نشده) پیدا نمی‌شود
# — درست مثل قبل، چون قبلاً هم فقط پلاک‌های ثبت‌شده تطابق می‌خوردند.

# حروف پلاک: حروف فارسی/عربی (الف، ب، ...). الگوها فاصله‌های احتمالی
# بین بخش‌های پلاک را هم می‌خورند («12 ب 345 - 11»).
_PLATE_LETTER = r"[\u0600-\u06FF]"
_OFFICIAL_CANDIDATE_RE = re.compile(
    r"(?<!\d)\d{2,3}\s*" + _PLATE_LETTER + r"{1,4}\s*\d{3}\s*-\s*\d{2}(?!\d)")
_DASHLESS_CANDIDATE_RE = re.compile(
    r"(?<!\d)\d{2,3}\s*" + _PLATE_LETTER + r"{1,4}\s*\d{3}\s*\d{2}(?!\d)")
# شکل «ایران XX» (راوند ۴۶): «11ب123 - ایران 15» — عدد بعد از «ایران»
# کد استان است؛ خط‌تیره قبل از «ایران» هم ممکن است بیاید یا نیاید.
_IRAN_CANDIDATE_RE = re.compile(
    r"(?<!\d)\d{2,3}\s*" + _PLATE_LETTER + r"{1,4}\s*\d{3}\s*-?\s*ایران\s*\d{2}(?!\d)")
# سقف کاندیدا: توکن‌های بیمارگونه نباید هزاران lookup بسازند.
_MAX_CANDIDATES = 300

# واحدهای مبلغ/تعداد/اندازه (راوند ۶۵): عدد کنار این‌ها مبلغ یا تعداد
# است، نه پلاک — «250 هزار»، «1 عدد»، «4 لیتری»، «مبلغ 250».
_AMOUNT_UNITS = {
    "مبلغ", "هزار", "میلیون", "میلیارد", "تومان", "تومن", "ریال",
    "عدد", "لیتر", "لیتری", "ساعت", "کیلو", "گرم", "متر", "درصد",
    "دانه", "تا", "جفت", "دست", "بسته", "کارتن", "قلم", "مورد",
    "نفر", "روز", "ماه", "سال", "کیلومتر", "قیمت", "هزینه", "جمع",
    "تعداد", "وزن", "٪", "%",
}
_TOKEN_SPLIT_RE = re.compile(r"[^\s،,;:()«»؟?!\"']+")


def _clean_token(token: str) -> str:
    """توکن را برای مقایسه با واحدها یکدست کن (نیم‌فاصله و نقطه پایانی)."""
    return token.replace("\u200c", "").strip(".-")


def _plate_candidates(text: str) -> list[str]:
    """تکه‌های پلاک‌مانند پیام را برگردان — بلندترین اول.

    - شکل رسمی و بی‌خط و «ایران XX» (با فاصله‌های احتمالی بین بخش‌ها).
    - توکن کاملِ دارای رقم (پلاک فقط‌عددی «123»، شکل غیررسمی «1الف23»).
    راوند ۶۵: زیررشته ساخته نمی‌شود. قبلاً همه زیررشته‌های هر دنباله
    رقم کاندیدا بودند و «250 هزار تومن» کاندیدای «50» می‌ساخت؛ پلاک
    ۵۰ در دیتابیس وحید هست، پس وسط ثبت قطعه موضوع به سمند پلاک ۵۰
    پرید و ثبت قطعه رد شد. حالا عدد فقط به‌صورت توکن کامل کاندیداست
    و عدد کنار واحد مبلغ/تعداد (هزار/عدد/لیتری/…) اصلاً کاندیدا نیست.
    """
    # شماره رهگیری پلاک نیست: رقم‌های WO-2083854 نباید کاندیدای پلاک
    # شوند (وحید ۲۰۲۶-۱۲-۱۴: یک پیام ساده ۱۷۲ کوئری get_vehicle زد).
    text = _TRACKING_RE.sub(" ", text or "")
    normalized = normalize_digits(text).replace("ي", "ی").replace("ك", "ک")
    found: set[str] = set()
    for pattern in (_OFFICIAL_CANDIDATE_RE, _DASHLESS_CANDIDATE_RE,
                    _IRAN_CANDIDATE_RE):
        for match in pattern.finditer(normalized):
            found.add(match.group(0))
            found.add("".join(match.group(0).split()))
    tokens = _TOKEN_SPLIT_RE.findall(normalized)
    for index, token in enumerate(tokens):
        token = token.strip(".-")
        if not token or not any(ch.isdigit() for ch in token):
            continue
        # «پلاک123» چسبیده: بخش بعد از «پلاک» کاندیداست.
        if token.startswith("پلاک") and len(token) > len("پلاک"):
            found.add(token[len("پلاک"):].strip(".-"))
            continue
        if token.isdigit():
            # پلاک فقط‌عددی: توکن کامل و دست‌کم دو رقم؛ کنار واحد
            # مبلغ/تعداد یعنی مبلغ است، نه پلاک.
            if len(token) < 2:
                continue
            neighbours = {
                _clean_token(tokens[index - 1]) if index > 0 else "",
                _clean_token(tokens[index + 1])
                if index + 1 < len(tokens) else "",
            }
            if neighbours & _AMOUNT_UNITS:
                continue
            found.add(token)
        elif re.fullmatch(r"[\d.,]+", token):
            # عدد اعشاری/هزارگان («250,000») مبلغ است، کاندیدا نیست.
            continue
        else:
            # توکن کامل رقم‌دار (شکل غیررسمی پلاک)؛ زیررشته‌اش نه.
            found.add(token)
    candidates = sorted(found, key=lambda c: (-len(c), c))
    return candidates[:_MAX_CANDIDATES]


def _plate_from_tracking(code: str, cache: dict | None = None) -> str | None:
    """پلاکِ یک شماره رهگیری را از دیتابیس بگیر؛ اگر نبود None.

    EQ → تجهیز، EV → ارزیابی، FLT → خرابی، REQ → درخواست،
    WO → حکم کار (از راه درخواستش). FB/GRG/PER پلاک ندارند.
    فقط پلاکِ ثبت‌شده برگردانده می‌شود (شکل کانونی ذخیره‌شده).
    """
    code = (code or "").strip().upper()
    # کش یک دور چت (راوند ۶۳): همان شماره در همان دور دوباره خوانده نمی‌شود.
    if cache is not None and ("tracking", code) in cache:
        return cache[("tracking", code)]
    result = _plate_from_tracking_uncached(code)
    if cache is not None:
        cache[("tracking", code)] = result
    return result


def _plate_from_tracking_uncached(code: str) -> str | None:
    prefix = code.split("-", 1)[0]
    record = None
    if prefix == "EQ":
        record = store.get_record("equipment", code)
    elif prefix == "EV":
        record = store.get_evaluation(code)
    elif prefix == "FLT":
        record = store.get_fault(code)
    elif prefix == "REQ":
        record = store.get_request(code)
    elif prefix == "WO":
        order = store.get_work_order(code)
        if order is not None:
            record = store.get_request(order.get("request_id") or "")
    else:
        return None
    if record is None:
        return None
    plate = (record.get("plate") or "").strip()
    if not plate:
        return None
    vehicle = store.get_vehicle(plate)
    return vehicle["plate"] if vehicle is not None else None


def _latest_user_text(messages: list[dict]) -> str:
    """متن آخرین پیام کاربر؛ اگر نبود رشته خالی."""
    for message in reversed(messages or []):
        if message.get("role") == "user":
            return message.get("content") or ""
    return ""


def _explicit_numeric_plate(text: str, plate: str) -> bool:
    """عددِ پلاک در پیام صریح گفته شده؟ («پلاک 50» یا پیام فقط‌عدد)"""
    normalized = normalize_digits(text or "").replace("ي", "ی")
    if normalized.strip(" .،:؛؟!") == plate:
        return True
    return "پلاک" in normalized


def resolve_plate(messages: list[dict], active_plate: str | None = None,
                  cache: dict | None = None) -> str | None:
    """پلاکِ این دور را حل کن — چسبندگی پلاک (راوند ۴۸).

    وقتی بحث درباره یک پلاک است، موضوع همان پلاک می‌ماند حتی اگر در
    پیام‌های بعدی پلاک گفته نشود؛ اگر در پیام آخر پلاک دیگری آمد، همان
    پلاک تازه ملاک است. ترتیب حل:
    1. پلاک در پیام آخر کاربر (تعویض موضوع).
    2. پلاک فعال سشن.
    3. شماره رهگیری (EQ/EV/FLT/REQ/WO) در پیام آخر یا پیام‌های قبلی —
       پلاکش از دیتابیس گرفته می‌شود.
    4. آخرین پلاکِ گفته‌شده در تاریخچه مکالمه.
    فقط پلاکِ ثبت‌شده برگردانده می‌شود. پیام system اسکن نمی‌شود:
    مثال‌های «EV-001» داخل پرامپت رهگیری واقعی نیستند.
    """
    messages = list(messages or [])
    # 1. شماره رهگیری در پیام آخر — اول به خود رکورد برس، بعد از راه
    # تجهیز به پلاکش (وحید ۲۰۲۶-۱۲-۱۴: «اول به حکم کار برس با شماره
    # حکم کار، بعد به جدول تجهیز، بعد به پلاک مربوطه»).
    for match in _TRACKING_RE.finditer(_latest_user_text(messages)):
        found = _plate_from_tracking(match.group(0), cache)
        if found is not None:
            return found
    # 2. پلاک در پیام آخر کاربر — موضوع عوض می‌شود.
    latest = _latest_user_text(messages)
    plate = detect_plate(latest, cache=cache)
    if plate is not None:
        # نگهبان چسبندگی (راوند ۶۵): پلاک فقط‌عددیِ ضعیف — عددی وسط
        # جمله، بدون کلمه «پلاک» و بدون شماره رهگیری — موضوع فعال را
        # نمی‌دزدد («چرا کانتکس خودرو زود حذف میشود؟» وحید). تعویض
        # صریح می‌ماند: «پلاک 50» یا پیامِ فقط‌عدد، یا پلاک رسمی.
        session_plate = (active_plate or "").strip()
        if (session_plate and plate != session_plate and plate.isdigit()
                and not _explicit_numeric_plate(latest, plate)):
            pass  # به پلاک فعال سشن می‌افتیم (قدم ۳)
        else:
            return plate
    # 3. پلاک فعال سشن.
    session_plate = (active_plate or "").strip()
    if session_plate:
        vehicle = store.get_vehicle(session_plate)
        if vehicle is not None:
            return vehicle["plate"]
    # 4. شماره رهگیری در پیام‌های قبلی (غیر از system).
    # آرگومان‌های tool-call هم اسکن می‌شوند: پیام assistantای که ابزار
    # را صدا زده، شماره ارزیابی/درخواست را در آرگومان دارد.
    for message in reversed(messages):
        if message.get("role") == "system":
            continue
        texts = [message.get("content") or ""]
        for call in message.get("tool_calls") or []:
            fn = (call or {}).get("function") or {}
            texts.append(fn.get("arguments") or "")
        for text in texts:
            for match in _TRACKING_RE.finditer(text or ""):
                found = _plate_from_tracking(match.group(0), cache)
                if found is not None:
                    return found
    # 5. آخرین پلاکِ گفته‌شده در تاریخچه (غیر از system).
    for message in reversed(messages):
        if message.get("role") == "system":
            continue
        content = message.get("content") or ""
        if content:
            found = detect_plate(content, cache=cache)
            if found is not None:
                return found
    return None


def resolve_plate_from_memory(memory: dict, user_text: str,
                              cache: dict | None = None) -> str | None:
    """حل پلاک از روی حافظه سشن + پیام جدید (برای api.py و run_chat).

    ترکیب پیام‌ها همان ترکیب build_context است (خلاصه + پیام‌های آخر
    + پیام جدید)؛ پرامپت سیستمی در آن نیست، پس resolve_plate آن را
    اسکن نمی‌کند.
    """
    memory = memory or {}
    history: list[dict] = []
    if memory.get("summary"):
        history.append({"role": "user", "content": memory["summary"]})
    history.extend(memory.get("recent") or [])
    history.append({"role": "user", "content": user_text})
    return resolve_plate(history, memory.get("active_plate"), cache=cache)


def detect_plate(text: str, plates: list[str] | None = None,
                 cache: dict | None = None) -> str | None:
    """اگر پلاک ثبت‌شده‌ای در متن باشد، همان را برگردان؛ وگرنه None.

    مقایسه با تطابق زیررشته (substring) است؛ اگر چند پلاک پیدا شد،
    بلندترین برنده است (تا پلاک کوتاه‌تر اشتباهی انتخاب نشود).
    پلاک‌های تک‌حرفی نادیده گرفته می‌شوند (همه‌جا پیدا می‌شوند).

    راوند ۲۹: وقتی لیست پلاک داده نشد، به‌جای خواندن همه پلاک‌ها،
    کاندیداهای پیام با lookup ایندکس‌دار چک می‌شوند (get_vehicle با
    کاندیدهای نرمال‌سازی راوند ۲۷/۲۸: خام، نرمال، بی‌خط). اگر لیست
    صریحاً داده شد، همان تطابق زیررشته‌ای قدیمی روی همان لیست است.
    """
    if plates is not None:
        normalized = normalize_digits(text)
        best: str | None = None
        for plate in plates:
            plate = (plate or "").strip()
            if len(plate) < 2:
                continue
            if normalize_digits(plate) in normalized:
                if best is None or len(plate) > len(best):
                    best = plate
        return best
    # کش یک دور چت (راوند ۶۳): همان متن/کاندیدا در همان دور دوباره
    # کوئری نمی‌زند — اسکن تاریخچه در هر دور چت تکرار می‌شد.
    if cache is not None and ("detect", text) in cache:
        return cache[("detect", text)]
    result = None
    for candidate in _plate_candidates(text):
        if cache is not None and ("candidate", candidate) in cache:
            found = cache[("candidate", candidate)]
        else:
            vehicle = store.get_vehicle(candidate)
            found = vehicle["plate"] if vehicle is not None else None
            if cache is not None:
                cache[("candidate", candidate)] = found
        if found is not None:
            result = found
            break
    if cache is not None:
        cache[("detect", text)] = result
    return result


def plate_from_tool_call(name: str, arguments: str, result: str = "",
                         allow_result_scan: bool = True,
                         cache: dict | None = None) -> str | None:
    """پلاک خودروی یک فراخوانی ابزار را پیدا کن؛ اگر نبود None.

    ترتیب جستجو:
    1. آرگومان plate (ابزارهای ثبت و گزارش).
    2. evaluation_id یا request_id در آرگومان‌ها (از دیتابیس پلاک را بگیر).
    3. پلاک در متن query یا نتیجه ابزار (مثلا جستجو با نام خودرو،
       که پلاک در جوابش می‌آید) — با detect_plate ایندکس‌دار؛ قبلاً
       برای همین قدم همه پلاک‌ها خوانده می‌شدند (راوند ۲۹).

    قدم ۳ فقط وقتی مجاز است که هنوز پلاک فعالی نداریم
    (allow_result_scan)؛ وگرنه عددهای داخل نتیجه یک جستجو (مثلا
    «پژو 405» و کدهای FB-404 در خروجی بانک خرابی) پلاک یک خودروی
    بی‌ربط را پیدا می‌کنند و موضوع بحث را می‌دزدند — باگ راوند ۴۹:
    بعد از جستجوی بانک خرابی، پلاک فعال عوض شد و register_fault
    برای ارزیابی تازه رد شد.
    """
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        args = {}
    if not isinstance(args, dict):
        args = {}

    plate = (args.get("plate") or "").strip()
    if plate:
        return plate

    evaluation_id = (args.get("evaluation_id") or "").strip()
    if evaluation_id:
        evaluation = store.get_evaluation(evaluation_id)
        if evaluation is not None:
            return evaluation["plate"]

    request_id = (args.get("request_id") or "").strip()
    if request_id:
        request = store.get_request(request_id)
        if request is not None:
            return request["plate"]

    if not allow_result_scan:
        return None
    query = args.get("query") or ""
    found = detect_plate(query, cache=cache)
    if found is not None:
        return found
    return detect_plate(result, cache=cache)


def _evaluation_stage_tools(plate: str) -> list[str]:
    """ابزار مرحله evaluation: هم ارزیابی جدید (چرخه تازه) و هم خرابی
    برای آخرین ارزیابی معتبرند — مدل از روی پیام کاربر انتخاب می‌کند."""
    return ["register_evaluation", "register_fault"]


def stage_tools(plate: str, stage_key: str | None = None,
                has_open: bool | None = None,
                vehicle_known: bool = False) -> list[str]:
    """ابزار قدم بعدی یک خودرو را از روی مرحله فعلی‌اش برگردان.

    تغییر یگان مال خودروست نه یک قدم — در هر مرحله‌ای که خودرو ثبت
    شده باشد معتبر است (و در core نیست تا توکن همیشه‌روشن زیاد نشود).
    """
    if stage_key is None:
        stage_key = workflow.current_stage(plate)["stage_key"]
    if stage_key == "evaluation":
        tools = _evaluation_stage_tools(plate)
    else:
        tools = list(_STAGE_TOOLS.get(stage_key, []))
    # حکم کار باز چرخه قبلی نباید قفل شود: اگر ارزیابی تازه چرخه
    # تازه‌ای شروع کرده، بستن/لغو حکم کار قبلی هم در دسترس می‌ماند.
    if stage_key != "work_order" and (
            workflow.has_open_work_order(plate) if has_open is None else has_open):
        for extra in _STAGE_TOOLS["work_order"]:
            if extra not in tools:
                tools.append(extra)
    # راوند ۶۶: تغییر یگان/پلاک و پلاک رندوم دیگر با هر خودروی شناخته‌شده
    # نمی‌آیند (~۷۷۳ توکن در هر پیام)؛ سرنخ حرف کاربر در select_tools
    # آن‌ها را می‌آورد (یگان+عوض، پلاک+اصلاح، «رندوم»).
    return tools


# --- سرنخ‌های تنبل ابزار (راوند ۲۹) ---
# پیام کاربر به کدام حوزه اشاره می‌کند؟ جستجو/لیست/گزارش، فعل‌های «بده»
# (بده/بیاور/بگو — «… را بده» هم یک درخواستِ دیدن است)، یک شماره
# رهگیری، یا یک دامنه (یگان، تعمیرگاه، پرسنل). نیم‌فاصله و ي/ك یکدست
# می‌شوند تا «جست‌وجو» و «جستوجو» یکی حساب شوند.
_SEARCH_HINTS = ("گزارش", "لیست", "فهرست", "جستجو", "جستوجو", "سرچ",
                 "پیدا", "نشان", "نمایش", "سوابق", "تاریخچه", "آمار",
                 "بده", "بیاور", "بگو")
_SETUP_VERBS = ("ثبت", "اضافه", "جدید", "بساز", "ایجاد", "تعریف", "استخدام")
# دامنه → ابزار جستجوی خودش. ابزارهای راه‌اندازی (SETUP_TOOLS) فقط وقتی
# می‌آیند که هم دامنه گفته شده باشد و هم فعل ثبت/اضافه.
_DOMAIN_SEARCH_TOOLS = {
    "یگان": "search_unit",
    "تعمیرگاه": "search_garage",
    "گاراژ": "search_garage",
    "پرسنل": "search_personnel",
    "مکانیک": "search_personnel",
    "تعمیرکار": "search_personnel",
}
_TRACKING_RE = re.compile(
    r"\b(?:EQ|EV|FLT|REQ|WO|FB|GRG|PER)-\d+\b", re.IGNORECASE)


# --- حذف و ویرایش (راوند ۶۱) ---
# کنار هر ابزار ثبت، حذف و ویرایشش هست؛ ولی هر ۱۷ تا در هر پیام
# نمی‌آیند (توکن). شماره رهگیری در پیام، حذف+ویرایش همان موجودیت را
# می‌آورد؛ فعل حذف/ویرایش + نام موجودیت هم همان را می‌آورد، حتی
# بدون شماره. اگر فعل بود ولی شماره در پیام‌های قبلی بود («حذفش
# کن» بعد از لیست)، موجودیت‌های شماره‌های اخیر هم می‌آیند.
_DELETE_EDIT_BY_PREFIX = {
    "EQ": ("delete_equipment", "edit_equipment"),
    "EV": ("delete_evaluation", "edit_evaluation"),
    "FLT": ("delete_fault", "edit_fault"),
    "REQ": ("delete_repair_request", "edit_repair_request"),
    "WO": ("delete_work_order", "edit_work_order"),
    "GRG": ("delete_garage", "edit_garage"),
    "PER": ("delete_personnel", "edit_personnel"),
    "FB": ("delete_fault_bank_row",),
    "U": ("delete_unit", "edit_unit"),
}
# نام موجودیت در حرف کاربر ← (ابزار حذف، ابزار ویرایش یا None)
_DELETE_EDIT_BY_WORD = (
    ("بانک خرابی", ("delete_fault_bank_row", None)),
    ("تجهیز", ("delete_equipment", "edit_equipment")),
    ("خودرو", ("delete_equipment", "edit_equipment")),
    ("ارزیابی", ("delete_evaluation", "edit_evaluation")),
    ("خرابی", ("delete_fault", "edit_fault")),
    ("درخواست", ("delete_repair_request", "edit_repair_request")),
    ("حکم کار", ("delete_work_order", "edit_work_order")),
    ("تعمیرگاه", ("delete_garage", "edit_garage")),
    ("پرسنل", ("delete_personnel", "edit_personnel")),
    ("مکانیک", ("delete_personnel", "edit_personnel")),
    ("تعمیرکار", ("delete_personnel", "edit_personnel")),
    ("یگان", ("delete_unit", "edit_unit")),
)
_DELETE_VERBS = ("حذف", "پاک")
_EDIT_VERBS = ("ویرایش", "اصلاح", "تغییر", "عوض")
_UNIT_CODE_RE = re.compile(r"\bU-\d+\b", re.IGNORECASE)


def _delete_edit_tools(user_text: str, hinted: str,
                       messages: list[dict]) -> set[str]:
    """ابزارهای حذف/ویرایش مربوط به همین پیام را برگردان (راوند ۶۱)."""
    names: set[str] = set()
    # 1) شماره رهگیری در پیام: حذف+ویرایش همان موجودیت، هر فعلی که باشد.
    codes = _TRACKING_RE.findall(user_text) + _UNIT_CODE_RE.findall(user_text)
    for code in codes:
        prefix = code.split("-")[0].upper()
        names.update(_DELETE_EDIT_BY_PREFIX.get(prefix, ()))
    wants_delete = any(verb in hinted for verb in _DELETE_VERBS)
    wants_edit = any(verb in hinted for verb in _EDIT_VERBS)
    if not (wants_delete or wants_edit):
        return names
    # 2) فعل + نام موجودیت، بدون شماره هم کار می‌کند. «بانک خرابی»
    # اول مصرف می‌شود تا «خرابی» داخلش ابزار خرابی را نیاورد.
    rest = hinted
    for word, (delete_tool, edit_tool) in _DELETE_EDIT_BY_WORD:
        if word in rest:
            if wants_delete:
                names.add(delete_tool)
            if wants_edit and edit_tool:
                names.add(edit_tool)
            rest = rest.replace(word, " ")
    # 3) فعل هست ولی موجودیت در پیام نیست («حذفش کن»): شماره‌های
    # چند پیام اخیر (لیستی که مدل تازه نشان داده) موجودیت را می‌گویند.
    if not codes:
        seen_prefixes: set[str] = set()
        for message in reversed((messages or [])[-8:]):
            if message.get("role") == "system":
                continue
            text = message.get("content") or ""
            for code in _TRACKING_RE.findall(text) + _UNIT_CODE_RE.findall(text):
                prefix = code.split("-")[0].upper()
                if prefix in seen_prefixes or prefix not in _DELETE_EDIT_BY_PREFIX:
                    continue
                seen_prefixes.add(prefix)
                delete_tool, *rest_tools = _DELETE_EDIT_BY_PREFIX[prefix]
                if wants_delete:
                    names.add(delete_tool)
                if wants_edit and rest_tools:
                    names.add(rest_tools[0])
            if len(seen_prefixes) >= 4:
                break
    return names


def _hint_text(text: str) -> str:
    """متن پیام برای تطبیق سرنخ: نیم‌فاصله حذف، ي/ك یکدست."""
    return (text or "").replace("\u200c", "").replace("ي", "ی").replace("ك", "ک")


_UNSET = object()


def selection_disabled() -> bool:
    """کلید قطع انتخاب ابزار (TOOL_SELECTION=off) روشن است؟"""
    return str(config.TOOL_SELECTION).strip().lower() in ("off", "0", "false", "no")


def select_tools(messages: list[dict], active_plate: str | None = None,
                 respect_switch: bool = True, resolved_plate=_UNSET,
                 cache: dict | None = None, stage_key: str | None = None,
                 has_open: bool | None = None,
                 vehicle_known: bool = False) -> list[dict]:
    """زیرمجموعه ابزارهای یک فراخوانی به مدل را برگردان.

    messages: مکالمه تا این لحظه (پلاک از آخرین پیام کاربر خوانده می‌شود).
    active_plate: پلاک خودروی فعلی سشن (از session_memory).

    تنبل (راوند ۲۹): همیشه core؛ جستجوها فقط وقتی پیام به جستجو/
    لیست/گزارش یا یک شماره رهگیری یا یک حوزه اشاره کند؛ راه‌اندازی
    فقط وقتی پیام هم حوزه (یگان/تعمیرگاه/پرسنل) و هم فعل ثبت/اضافه
    داشته باشد؛ ابزار مرحله وقتی پلاکی در بحث است (منطق قبلی).
    پیام سلام فقط core را می‌بیند (۸ ابزار به‌جای ۱۷).
    اگر TOOL_SELECTION=off باشد، همه ابزارها برگردانده می‌شوند.
    """
    if respect_switch and selection_disabled():
        return list(TOOLS)

    names: set[str] = set(CORE_TOOLS)

    # پلاک را اول از آخرین پیام کاربر بگیر (تعویض خودرو)، بعد از سشن.
    user_text = ""
    for message in reversed(messages):
        if message.get("role") == "user":
            user_text = message.get("content") or ""
            break
    hinted = _hint_text(user_text)
    if any(hint in hinted for hint in _SEARCH_HINTS) or _TRACKING_RE.search(user_text):
        names.update(SEARCH_TOOLS)
    # نمودار (راوند ۶۸): «نمودار/چارت/گراف» ابزار نمودار را می‌آورد؛
    # در core نیست تا هر پیام توکنش را ندهد.
    if any(word in hinted for word in ("نمودار", "چارت", "گراف")):
        names.add("build_chart")
    has_domain = False
    for word, search_tool in _DOMAIN_SEARCH_TOOLS.items():
        if word in hinted:
            has_domain = True
            names.add(search_tool)
    if has_domain and any(verb in hinted for verb in _SETUP_VERBS):
        names.update(SETUP_TOOLS)

    # پلاک حل‌شده همین دور را دوباره حل نکن (راوند ۶۳): chat_one_turn
    # یک بار حل می‌کند و اینجا می‌دهد؛ بدون آن، مثل قبل از پیام‌ها حل می‌شود.
    plate = (resolve_plate(messages, active_plate, cache=cache)
             if resolved_plate is _UNSET else resolved_plate)
    if plate is not None:
        names.update(stage_tools(plate, stage_key=stage_key,
                                 has_open=has_open,
                                 vehicle_known=vehicle_known))

    # شماره رهگیری در پیام یعنی کاربر روی همان رکورد کار می‌کند؛
    # ابزارهای قدمش را بیاور حتی اگر پلاک بحث خودروی دیگری باشد
    # (وحید ۲۰۲۶-۱۲-۱۴: «محسن را به WO-… اضافه کن» ابزار نداشت و
    # ثبت قطعه هم به کارکرد افراد گره خورد؛ قطعه مستقل است).
    for code in _TRACKING_RE.findall(user_text):
        prefix = code.split("-")[0].upper()
        if prefix == "WO":
            names.update(_STAGE_TOOLS["work_order"])
        elif prefix == "REQ":
            names.update(_STAGE_TOOLS["approval"])
            names.update(_STAGE_TOOLS["work_order"])
        elif prefix == "EV":
            names.update(_STAGE_TOOLS["fault"])
        elif prefix == "GRG":
            # شماره تعمیرگاه یعنی کار روی همان تعمیرگاه: برداشتن
            # تعمیرکارش هم در دسترس باشد (راوند ۷۰).
            names.add("remove_mechanic_from_garage")
    # حذف ردیف حکم کار بدون شماره رهگیری هم باید ابزار داشته باشد
    # (وحید ۲۰۲۶-۱۲-۱۴: «ردیف تکراری رو حذف کن» ابزار نداشت).
    if ("حذف" in hinted or "پاک" in hinted) and any(
            word in hinted for word in ("ردیف", "دستمزد", "قطعه", "تعمیرکار")):
        names.update(("remove_mechanic_from_work_order",
                      "remove_part_from_work_order"))
    # ویرایش ردیف حکم کار هم همین‌طور (راوند ۶۴؛ وحید ۲۰۲۶-۱۲-۱۴:
    # «ردیف محسن نقلی رو ساعت اضافه کار تو حکم کار رو بزن 3 و ساعت
    # عادی رو بزن 5» — نه شماره حکم داشت، نه فعل «ویرایش»؛ مدل گفت
    # ابزارش در دسترس نیست). فعل ویرایش/بزن + ساعت/ردیف/قطعه/قیمت/
    # تعداد، هر دو ابزار ویرایش ردیف را می‌آورد؛ شناسه PART-… هم.
    if (any(verb in hinted for verb in _EDIT_VERBS + ("بزن",)) and any(
            word in hinted for word in ("ساعت", "اضافهکار", "اضافه کار",
                                        "دستمزد", "ردیف", "قطعه",
                                        "قیمت", "تعداد"))) \
            or "PART-" in user_text.upper():
        names.update(("edit_mechanic_hours", "edit_part_in_work_order"))
    if ("قطعه" in hinted or "تعمیرکار" in hinted) and \
            any(verb in hinted for verb in _SETUP_VERBS):
        names.update(("add_part_to_work_order", "add_mechanic_to_work_order",
                      "register_personnel", "add_mechanic_to_garage"))
    # تغییر یگان/پلاک/رندوم فقط با سرنخ خودش (راوند ۶۶).
    if "رندوم" in hinted:
        names.add("assign_random_official_plates")
    if "یگان" in hinted and any(v in hinted for v in
                                 ("عوض", "منتقل", "تغییر", "جابهجا", "جابجا")):
        names.add("set_equipment_unit")
    if "پلاک" in hinted and any(v in hinted for v in
                                 ("عوض", "اصلاح", "درست", "بدفرم", "تغییر")):
        names.add("update_equipment_plate")
    # برداشتن تعمیرکار از تعمیرگاه بدون شماره هم ابزار داشته باشد
    # (راوند ۷۰؛ وحید: «محسن رو از تعمیرگاه شهید همت بردار»).
    if any(verb in hinted for verb in ("حذف", "پاک", "بردار", "برداشتن")) \
            and "تعمیرگاه" in hinted \
            and any(word in hinted for word in ("تعمیرکار", "مکانیک", "از")):
        names.add("remove_mechanic_from_garage")
    # حذف/ویرایش رکوردها (راوند ۶۱): شماره رهگیری یا فعل+نام موجودیت.
    names.update(_delete_edit_tools(user_text, hinted, messages))

    # ترتیب نهایی همان ترتیب TOOLS است تا خروجی پایدار باشد.
    return [tool for tool in TOOLS if tool["function"]["name"] in names]


def tool_names(tools: list[dict]) -> list[str]:
    """اسم ابزارهای یک لیست را برگردان (برای تست و لاگ)."""
    return [tool["function"]["name"] for tool in tools]
