"""تاریخ شمسی — همه تاریخ‌های سیستم به شمسی گفته و ذخیره می‌شوند.

تاریخ‌ها در دیتابیس به‌صورت متن «YYYY/MM/DD» شمسی نگه داشته می‌شوند
(مثلا «1405/09/09»)؛ چون صفرگذاری شده‌اند، مرتب‌سازی متنی هم درست
کار می‌کند. برای تاریخ امروز سیستم از jdatetime استفاده می‌شود
(کتابخانه کوچک و خالص پایتون؛ در requirements.txt هست).
"""
import re

import jdatetime

# «1405/09/09» — چهار رقم سال، دو رقم ماه، دو رقم روز.
_DATE_RE = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$")


def today_shamsi() -> str:
    """تاریخ امروز سیستم به شمسی، مثلا «1405/09/09»."""
    return jdatetime.date.today().strftime("%Y/%m/%d")


def normalize_shamsi_date(value: str | None) -> str:
    """یک تاریخ شمسی را به شکل یکنواخت «YYYY/MM/DD» برگردان.

    ورودی خالی یا خراب → رشته خالی (یعنی «تاریخ ندارد»، نه خطا).
    «1405/9/9» هم درست می‌شود: «1405/09/09».
    """
    text = (value or "").strip().replace("-", "/").replace(".", "/")
    match = _DATE_RE.match(text)
    if not match:
        return ""
    year, month, day = (int(part) for part in match.groups())
    try:
        jdatetime.date(year, month, day)
    except ValueError:
        return ""
    return f"{year:04d}/{month:02d}/{day:02d}"


def or_today(value: str | None) -> str:
    """تاریخ داده‌شده (اگر درست بود) وگرنه امروز سیستم."""
    return normalize_shamsi_date(value) or today_shamsi()
