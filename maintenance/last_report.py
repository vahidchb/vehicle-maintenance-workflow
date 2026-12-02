"""آخرین spec گزارش هر سشن — چسب قطعی دکمه دانلود (راوند ۳۸).

چرا این فایل هست: قانون پرامپت راوند ۳۵ («گزارشش کن» یعنی دوباره
build_report؛ دکمه را فقط وقتی نام ببر که همین دور ابزار گزارش را
زده‌ای) در عمل توسط مدل واقعی رعایت نشد — وحید با کد کاملِ راوند ۳۷
باز هم پیام «با زدن دکمه گزارش را دانلود کن» را دید، بدون اینکه
دکمه‌ای زیر پیام باشد. پرامپت به مدل «می‌گوید»، تضمین نمی‌کند؛
لایه درستِ اجرا کد است، نه پرامپت. پس بک‌اند خودش spec را می‌چسباند:

1. هر دوری که گزارش‌ساز spec تولید کند، همان spec برای همان سشن
   در جدول `last_report_spec` ذخیره می‌شود (یک ردیف برای هر سشن؛
   جدول جدا، نه ستون session_memory — spec فقط در دورهای گزارش
   نوشته می‌شود و ردیف سشن را باد نمی‌کند؛ با ری‌استارت بک‌اند هم
   می‌ماند، چون روی دیسک است).
2. اگر دوری spec نداشت و پیام کاربر پیگیری گزارش بود («گزارشش کن»،
   «دانلود کن»، ...) و spec ذخیره‌شده‌ای هست، همان spec به جواب
   می‌چسبد — هر دو دکمه (PDF + CSV) زیر پیام تازه می‌آیند، بدون
   اینکه مدل ابزار زده باشد.
3. اگر متن جواب از دکمه دانلود حرف بزند ولی نه spec هست و نه spec
   ذخیره‌شده، همان جمله با یک جمله درست جایگزین می‌شود — مدل دیگر
   نمی‌تواند دکمه‌ای را وعده بدهد که وجود ندارد.

total ذخیره‌شده عینا برگردانده می‌شود (بدون COUNT تازه — دلیلش در
LEARN_FA §47: اندپوینت‌های دانلود ردیف‌ها را از اول و زنده می‌خوانند
و total فقط برچسب و مرز مسیر فوری/جاب است؛ COUNT تازه یک فراخوانی
بازبینی مدل دیگر روی دور پیگیری می‌خواست).
"""
import json
import re
from datetime import datetime, timezone

from . import db, report_builder

# جمله درست، به‌جای وعده دکمه‌ای که نیست — خودش «دکمه» ندارد تا
# بازنویسی دوباره رویش نخورد (idempotent).
_BUTTON_REPLACEMENT = "برای دانلود، اول گزارش را با فیلترش دوباره بخواه."

# کلمه‌هایی که می‌گویند پیام درباره گزارش/دانلود است (بعد از نرمال‌سازی:
# نیم‌فاصله و فاصله و خط تیره حذف می‌شود، «پی‌دی‌اف» و «پی دی اف» یکی
# می‌شوند؛ «ي/ك» عربی به «ی/ک» فارسی برمی‌گردد).
_REPORT_KEYWORDS = (
    "گزارش", "دانلود", "پیدیاف", "pdf", "csv", "سیاسوی",
    "بفرستش", "همونو",
)
# کلمه‌هایی که می‌گویند پیام یک درخواست تازه با حوزه/فیلتر تازه است،
# نه پیگیری گزارش قبلی — اگر یکی از این‌ها باشد، spec قدیمی نمی‌چسبد.
_NEW_SCOPE_WORDS = (
    # نما (entity)
    "تجهیز", "ارزیابی", "خرابی", "درخواست", "حکمکار", "پرسنل",
    "یگان", "تعمیرگاه", "بانکخرابی", "واحد", "مقاله",
    # فیلتر/وضعیت
    "عملیاتی", "آمادگی", "بالای", "بالاتر", "کمتر", "وضعیت", "فیلتر",
    "مشروط",
)


def _normalize(text: str) -> str:
    """متن را برای تطابق زیررشته‌ای نرمال کن: حروف عربی ← فارسی،
    نیم‌فاصله/فاصله/خط‌تیره و علامت‌ها حذف، لاتین کوچک."""
    t = (text or "").lower()
    t = t.replace("ي", "ی").replace("ك", "ک")
    t = t.replace("‌", "").replace("‍", "")
    t = re.sub(r"[\s\-_«»\"'.,!?؟:؛()]+", "", t)
    return t


def is_report_followup(user_text: str) -> bool:
    """آیا پیام کاربر پیگیری گزارش قبلی است؟

    پیگیری = از گزارش/دانلود حرف می‌زند و نه نمای تازه‌ای می‌گوید و
    نه فیلتر تازه‌ای. «گزارشش کن»، «دانلود کن»، «پی‌دی‌افش کن»،
    «دانلودش کن»، «بفرستش»، «گزارشو بده»، «همونو بده»، «csv» →
    پیگیری‌اند. «گزارش تجهیزات را بده» یا «خرابی‌های غیر عملیاتی
    را بده» تازه‌اند (نما/فیلتر دارند) و spec قدیمی نمی‌خواهند.
    """
    norm = _normalize(user_text)
    if not norm:
        return False
    if not any(word in norm for word in _REPORT_KEYWORDS):
        return False
    if any(word in norm for word in _NEW_SCOPE_WORDS):
        return False
    return True


def rewrite_button_mention(reply: str) -> str:
    """جمله‌هایی که از دکمه دانلود وعده می‌دهند را با جمله درست عوض کن.

    فقط جمله‌ای عوض می‌شود که «دکمه» و «دانلود» را با هم داشته باشد
    («از دکمه «دانلود PDF گزارش» زیر این پیام استفاده کن» → جمله درست)؛
    بقیه جمله‌ها دست نمی‌خورند. اگر جمله‌بندی چندجمله‌ای باشد و وعده
    در دو جمله پخش شده باشد (یکی «دکمه»، دیگری «دانلود»)، آن را نمی‌گیرد
    — محدودیت شناخته‌شده، در LEARN_FA §47 آمده.
    """
    if "دکمه" not in reply or "دانلود" not in reply:
        return reply
    parts = re.split(r"(?<=[.!؟\n])", reply)
    out = []
    for part in parts:
        stripped = part.strip()
        if "دکمه" in stripped and "دانلود" in stripped:
            leading = part[:len(part) - len(part.lstrip())]
            out.append(leading + _BUTTON_REPLACEMENT)
        else:
            out.append(part)
    return "".join(out)


def save_last_report_spec(session_id: str, spec: dict) -> bool:
    """آخرین spec گزارش یک سشن را ذخیره کن؛ spec نامعتبر ذخیره نمی‌شود.

    هیچ‌وقت خطا نمی‌دهد — ذخیره best-effort است و نباید جواب چت را
    بشکند (spec از chat_one_turn آمده و از قبل نرمال‌شده است؛
    اعتبارسنجی اینجا دفاع دوم است).
    """
    if not session_id or not isinstance(spec, dict):
        return False
    try:
        validated = report_builder.normalize_spec(dict(spec))
    except (report_builder.ReportError, ValueError, TypeError):
        return False
    total = spec.get("total")
    if isinstance(total, int):
        validated["total"] = total
    with db.lock:
        with db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO last_report_spec"
                " (session_id, spec_json, updated_at) VALUES (?, ?, ?)",
                (session_id,
                 json.dumps(validated, ensure_ascii=False),
                 datetime.now(timezone.utc).isoformat()),
            )
    return True


def load_last_report_spec(session_id: str) -> dict | None:
    """آخرین spec گزارش یک سشن را بخوان؛ نبود یا نامعتبر → None.

    spec ذخیره‌شده دوباره اعتبارسنجی می‌شود (normalize_spec) تا
    spec خراب/قدیمی نتواند اندپوینت دانلود را ۵۰۰ کند؛ total ذخیره‌شده
    رویش برمی‌گردد. ردیف نامعتبر پاک می‌شود تا هربار دوباره خوانده نشود.
    """
    if not session_id:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT spec_json FROM last_report_spec WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    if row is None:
        return None
    try:
        raw = json.loads(row["spec_json"])
        validated = report_builder.normalize_spec(dict(raw))
    except (ValueError, TypeError, report_builder.ReportError):
        with db.lock:
            with db.connect() as conn:
                conn.execute(
                    "DELETE FROM last_report_spec WHERE session_id = ?",
                    (session_id,),
                )
        return None
    total = raw.get("total") if isinstance(raw, dict) else None
    if isinstance(total, int):
        validated["total"] = total
    return validated
