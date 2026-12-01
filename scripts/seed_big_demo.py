#!/usr/bin/env python3
"""سید دیتای بزرگ نمایشی (دمو) برای پروژه نت — حدود ۵۰۰ هزار تجهیز.

این اسکریپت یک دیتابیس **جداگانه** می‌سازد و داده نمایشی واقعی‌نما
داخلش می‌ریزد تا گزارش‌ساز و چت با حجم واقعی تست شوند:

- تجهیز (پیش‌فرض ۵۰۰٬۰۰۰): مدل‌های ایرانی (سمند، پراید، پژو، تارا،
  دنا، شاهین، تیبا، وانت نیسان، کامیون، اتوبوس و...)، یگان‌های ۳۰ شهر
  ایران، پلاک واقعی (`12ب345-11`: دو رقم + حرف + سه رقم + کد شهر).
- برای هر تجهیز ۱۰ ارزیابی با تاریخ شمسی تصادفی در ۱۴۰۵ (از اول
  فروردین تا ۱۰ آذر)، هر ارزیابی با خرابی‌های **مختص همان مدل خودرو**
  (بانک خرابی هر مدل جداست) و آمادگی/وضعیت طبق فرمول خود برنامه
  (۱۰۰ منهای مجموع تاثیر خرابی‌های باز؛ غیر عملیاتی → حداکثر ۲۹٪).
- ۷۰٪ ارزیابی‌های خراب‌دار تا درخواست تعمیراتی **تاییدشده** جلو می‌روند؛
  ۷۰٪ آن درخواست‌ها حکم کار می‌گیرند (۶۰٪ بسته‌شده، ۴۰٪ باز)؛ حکم کار
  قطعات (نام+تعداد+قیمت) و تعمیرکار با ساعت عادی/اضافه‌کاری دارد.
  حکم کار بسته‌شده، چرخه واقعی برنامه را طی می‌کند: خرابی‌هایش
  «رفع شده» می‌شوند و ارزیابی سیستمی جدید (ساخته «سیستم») با خرابی‌های
  باقی‌مانده ثبت می‌شود.
- پرسنل: ۲۰ نفر با فیلدهای متنوع (کد ملی با رقم کنترل درست، موبایل،
  یگان، سمت/تخصص، نرخ ساعت عادی و اضافه‌کاری، تاریخ شروع، فعال/غیرفعال).
- تعمیرگاه: ۵ تا (تهران، اصفهان، مشهد، شیراز، تبریز)، هر کدام ۳
  تعمیرکار از همان پرسنل.

اجرا (از ریشه پروژه، با venv فعال):
    python scripts/seed_big_demo.py
    python scripts/seed_big_demo.py --equipment 1000        # تست کوچک اول (چند ثانیه)
    python scripts/seed_big_demo.py --clean                  # اجرای کامل؛ تست قبلی پاک می‌شود
    python scripts/seed_big_demo.py --db data/other.db      # فایل دیگر

**هشدار مهم:**
- پیش‌فرض، فایل `data/demo-big.db` ساخته می‌شود — **نه** دیتابیس واقعی
  (`data/maintenance.db`). دیتای واقعی‌ات دست نمی‌خورد.
- برای اینکه بک‌اند با این دیتابیس بالا بیاید:
  `$env:VEHICLE_DB_PATH = "data\\demo-big.db"` (پاورشل، در همان ترمینال) بعد
  `python -m uvicorn api:app --reload --port 8000`
- اجرای کامل (۵۰۰ هزار تجهیز) حدود **۱۵ تا ۳۰ دقیقه** طول می‌کشد و
  فایل دیتابیس حدود **۲ تا ۴ گیگابایت** می‌شود؛ اول با
  `--equipment 1000` تست کن، بعد کامل را بزن. با Ctrl+C می‌شود قطعش
  کرد — تا آخرین چانکِ کامیت‌شده سالم می‌ماند (با `--append` ادامه بده).
- با ۵۰۰ هزار تجهیز، تب گاراژ (که لیست را کامل می‌خواند) خیلی کند
  می‌شود؛ این دیتا برای تست گزارش‌ساز و پرس‌وجوی چت است، نه برای
  گشتن در گرید.

فقط کتابخانه استاندارد + خود پروژه لازم است (بدون jdatetime).
"""

import argparse
import random
import sqlite3
import sys
import time
from pathlib import Path

# ریشه پروژه را به sys.path اضافه کن تا maintenance ایمپورت شود.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from maintenance import db  # noqa: E402

# ---------------------------------------------------------------- داده‌ها
# حرف‌های پلاک ایران (زیرمجموعه پرکاربرد) و کد شهرهای پلاک.
PLATE_LETTERS = ["الف", "ب", "پ", "ت", "ث", "ج", "د", "ز", "س", "ش",
                 "ص", "ط", "ع", "ق", "ل", "م", "ن", "و", "ه", "ی"]
PLATE_CODES = ["11", "22", "33", "44", "55", "66", "77", "88", "99",
               "13", "23", "43", "53", "63", "14", "24", "34", "74",
               "15", "25", "35", "85", "16", "26", "36", "17", "27",
               "37", "18", "28", "38", "19", "29", "39", "21", "31",
               "41", "51", "61", "71", "81", "91", "12", "32", "42",
               "52", "62", "72", "82", "92", "10", "20", "30", "40",
               "50", "60", "70", "80", "90"]

# (شهر، استان) — برای یگان‌ها.
CITIES = [
    ("تهران", "تهران"), ("کرج", "البرز"), ("اصفهان", "اصفهان"),
    ("مشهد", "خراسان رضوی"), ("شیراز", "فارس"), ("تبریز", "آذربایجان شرقی"),
    ("قم", "قم"), ("اهواز", "خوزستان"), ("کرمان", "کرمان"),
    ("رشت", "گیلان"), ("ارومیه", "آذربایجان غربی"), ("کرمانشاه", "کرمانشاه"),
    ("یزد", "یزد"), ("بندرعباس", "هرمزگان"), ("ساری", "مازندران"),
    ("اردبیل", "اردبیل"), ("همدان", "همدان"), ("زنجان", "زنجان"),
    ("قزوین", "قزوین"), ("خرم‌آباد", "لرستان"), ("سنندج", "کردستان"),
    ("ایلام", "ایلام"), ("بوشهر", "بوشهر"), ("زاهدان", "سیستان و بلوچستان"),
    ("شهرکرد", "چهارمحال و بختیاری"), ("یاسوج", "کهگیلویه و بویراحمد"),
    ("بیرجند", "خراسان جنوبی"), ("بجنورد", "خراسان شمالی"),
    ("سمنان", "سمنان"), ("گرگان", "گلستان"),
]

# (نام مدل، نوع، وزن) — وزن یعنی سهم در ۵۰۰ هزار تا.
MODELS = [
    ("سمند LX", "سواری", 12), ("پراید", "سواری", 12),
    ("پژو 405", "سواری", 10), ("پژو پارس", "سواری", 10),
    ("تیبا", "سواری", 8), ("سمند سورن", "سواری", 6),
    ("پژو 206", "سواری", 6), ("ساینا", "سواری", 6),
    ("دنا", "سواری", 6), ("شاهین", "سواری", 5),
    ("تارا", "سواری", 5), ("دنا پلاس", "سواری", 5),
    ("رانا", "سواری", 5), ("کوییک", "سواری", 5),
    ("پژو 207", "سواری", 4), ("وانت نیسان", "وانت", 4),
    ("وانت پراید", "وانت", 3), ("هایما S7", "سواری", 2),
    ("جک J7", "سواری", 2), ("چانگان CS35", "سواری", 2),
    ("آریو", "سواری", 2), ("ام‌وی‌ام X22", "سواری", 2),
    ("وانت مزدا", "وانت", 2), ("کامیون بنز 1924", "کامیون", 2),
    ("کامیونت ایسوزو", "کامیون", 2), ("اتوبوس اسکانیا", "اتوبوس", 1),
    ("مینی‌بوس هیوندای", "مینی‌بوس", 1), ("ون هایس", "ون", 1),
]

MODEL_KIND = {name: kind for name, kind, _w in MODELS}
MODEL_NAMES = [name for name, _k, _w in MODELS]
MODEL_WEIGHTS = [w for _n, _k, w in MODELS]
# دسته‌ها طبق قانون برنامه: حیاتی → غیر عملیاتی (۴۰ تا ۷۰)،
# مهم → عملیاتی مشروط (۲۰ تا ۴۰)، کم‌اهمیت → عملیاتی (۱ تا ۱۰).
BASE_FAULTS = [
    ("موتور", "روغن‌سوزی موتور", "غیر عملیاتی", 40, 65),
    ("موتور", "سوختن واشر سرسیلندر", "غیر عملیاتی", 50, 70),
    ("موتور", "داغ کردن موتور", "غیر عملیاتی", 45, 65),
    ("موتور", "خرابی استارت", "عملیاتی مشروط", 20, 35),
    ("موتور", "خرابی دینام", "عملیاتی مشروط", 25, 40),
    ("موتور", "نشتی رادیاتور", "عملیاتی مشروط", 20, 35),
    ("موتور", "لرزش موتور درجا", "عملیاتی", 5, 15),
    ("موتور", "دود آبی اگزوز", "عملیاتی مشروط", 20, 35),
    ("موتور", "کم شدن سطح روغن", "عملیاتی", 5, 15),
    ("ترمز", "تمام شدن لنت ترمز", "غیر عملیاتی", 40, 60),
    ("ترمز", "خرابی بوستر ترمز", "غیر عملیاتی", 45, 65),
    ("ترمز", "نشتی روغن ترمز", "غیر عملیاتی", 40, 60),
    ("ترمز", "صدای ترمز هنگام توقف", "عملیاتی", 5, 10),
    ("ترمز", "لرزش پدال ترمز", "عملیاتی مشروط", 15, 30),
    ("گیربکس", "لغزش دنده", "غیر عملیاتی", 40, 60),
    ("گیربکس", "سختی تعویض دنده", "عملیاتی مشروط", 20, 35),
    ("گیربکس", "نشتی واسکازین گیربکس", "عملیاتی مشروط", 15, 30),
    ("گیربکس", "صدای گیربکس در حرکت", "عملیاتی مشروط", 20, 35),
    ("جلوبندی", "خرابی کمک‌فنر", "عملیاتی مشروط", 20, 35),
    ("جلوبندی", "صدای جلوبندی در دست‌انداز", "عملیاتی", 5, 15),
    ("جلوبندی", "خرابی سیبک", "عملیاتی مشروط", 20, 30),
    ("جلوبندی", "خرابی بوش طبق", "عملیاتی", 10, 20),
    ("چرخ", "پنچری لاستیک", "عملیاتی", 5, 10),
    ("چرخ", "ساییدگی لاستیک", "عملیاتی", 5, 15),
    ("چرخ", "خرابی بلبرینگ چرخ", "عملیاتی مشروط", 20, 30),
    ("برق", "خرابی باتری", "عملیاتی مشروط", 20, 30),
    ("برق", "سوختن چراغ جلو", "عملیاتی", 1, 10),
    ("برق", "خرابی برف‌پاک‌کن", "عملیاتی", 1, 10),
    ("برق", "خرابی کولر", "عملیاتی مشروط", 15, 30),
    ("برق", "خرابی فیوز اصلی", "عملیاتی", 5, 15),
    ("بدنه", "ضربه به سپر جلو", "عملیاتی", 1, 10),
    ("بدنه", "زنگ‌زدگی بدنه", "عملیاتی", 5, 10),
    ("بدنه", "خرابی قفل درب", "عملیاتی", 5, 10),
    ("فرمان", "خلاصی فرمان", "عملیاتی مشروط", 20, 35),
    ("فرمان", "خرابی پمپ هیدرولیک فرمان", "عملیاتی مشروط", 25, 40),
    ("سوخت", "خرابی پمپ بنزین", "عملیاتی مشروط", 20, 35),
    ("سوخت", "گرفتگی انژکتور", "عملیاتی مشروط", 15, 30),
    ("اگزوز", "سوراخ اگزوز", "عملیاتی", 5, 15),
    ("اگزوز", "خرابی کاتالیست", "عملیاتی مشروط", 20, 30),
    ("کولر", "خرابی کمپرسور کولر", "عملیاتی مشروط", 20, 35),
    ("کولر", "خالی شدن گاز کولر", "عملیاتی", 5, 15),
]

# خرابی‌های اضافه مخصوص چند مدل (بانک خرابی برای هر مدل جداست).
MODEL_EXTRAS = {
    "پراید": [("موتور", "خرابی پلوس پراید", "عملیاتی مشروط", 20, 35),
              ("برق", "خرابی سیم‌کشی پراید", "عملیاتی مشروط", 15, 30)],
    "سمند LX": [("موتور", "خرابی ECU سمند", "عملیاتی مشروط", 25, 40),
                ("جلوبندی", "لق بودن طبق سمند", "عملیاتی مشروط", 15, 30)],
    "پژو 405": [("موتور", "خرابی واشر سرسیلندر پژو 405", "غیر عملیاتی", 50, 70)],
    "پژو پارس": [("برق", "خرابی چراغ‌های پارس", "عملیاتی", 1, 10)],
    "تارا": [("موتور", "خطای سنسور اکسیژن تارا", "عملیاتی مشروط", 15, 30)],
    "دنا پلاس": [("برق", "خرابی مولتی‌مدیا دنا پلاس", "عملیاتی", 5, 15)],
    "کامیون بنز 1924": [("ترمز", "خرابی ترمز بادی", "غیر عملیاتی", 45, 65),
                        ("موتور", "خرابی توربو", "غیر عملیاتی", 40, 60)],
    "اتوبوس اسکانیا": [("ترمز", "خرابی ترمز بادی اتوبوس", "غیر عملیاتی", 45, 65),
                       ("برق", "خرابی درب برقی اتوبوس", "عملیاتی مشروط", 15, 30)],
}

# قطعات هر زیرسیستم برای حکم کار: (نام قطعه، کمترین قیمت، بیشترین قیمت) — تومان.
PARTS = {
    "موتور": [("روغن موتور", 800000, 1800000), ("فیلتر روغن", 150000, 350000),
              ("شمع", 200000, 600000), ("تسمه تایم", 900000, 2500000),
              ("واشر سرسیلندر", 1200000, 3500000), ("دینام", 2500000, 6000000),
              ("استارت", 2000000, 5000000), ("رادیاتور", 3000000, 8000000),
              ("پمپ آب", 1500000, 4000000)],
    "ترمز": [("لنت ترمز", 600000, 1500000), ("دیسک ترمز", 1200000, 3000000),
             ("بوستر ترمز", 2500000, 6000000), ("روغن ترمز", 200000, 500000),
             ("لنت عقب", 500000, 1200000)],
    "گیربکس": [("واسکازین گیربکس", 800000, 2000000), ("کلاچ", 2500000, 7000000),
               ("دیسک و صفحه", 3000000, 8000000), ("بلبرینگ گیربکس", 1500000, 4000000)],
    "جلوبندی": [("کمک‌فنر", 1500000, 4500000), ("سیبک", 600000, 1500000),
                ("بوش طبق", 400000, 1200000), ("میل موج‌گیر", 800000, 2000000)],
    "چرخ": [("لاستیک", 3500000, 9000000), ("بلبرینگ چرخ", 1200000, 3500000),
            ("رینگ", 2000000, 6000000)],
    "برق": [("باتری", 4500000, 12000000), ("چراغ جلو", 1500000, 5000000),
            ("برف‌پاک‌کن", 300000, 900000), ("فیوز", 50000, 200000)],
    "بدنه": [("سپر جلو", 2500000, 7000000), ("آینه بغل", 800000, 2500000),
             ("قفل درب", 600000, 1800000), ("گلگیر", 2000000, 6000000)],
    "فرمان": [("پمپ هیدرولیک", 2500000, 6000000), ("جعبه فرمان", 4000000, 10000000),
              ("تسمه هیدرولیک", 500000, 1200000)],
    "سوخت": [("پمپ بنزین", 2000000, 5500000), ("انژکتور", 1500000, 4500000),
             ("فیلتر بنزین", 200000, 600000)],
    "اگزوز": [("کاتالیست", 5000000, 15000000), ("منبع اگزوز", 1500000, 4000000),
             ("لوله اگزوز", 800000, 2500000)],
    "کولر": [("کمپرسور کولر", 4000000, 12000000), ("گاز کولر", 800000, 2000000),
             ("رادیاتور بخاری", 1500000, 4000000)],
}

FIRST_NAMES = ["علی", "حسن", "رضا", "محمد", "مهدی", "احمد", "جواد", "سعید",
               "امیر", "حسین", "مصطفی", "حمید", "فرهاد", "بهروز", "کیان",
               "آرش", "نیما", "پارسا", "سینا", "داریوش"]
LAST_NAMES = ["رضایی", "محمدی", "حسینی", "کریمی", "احمدی", "موسوی", "جعفری",
              "صادقی", "عزیزی", "قاسمی", "نادری", "شریفی", "توکلی", "رستمی",
              "اکبری", "مرادی", "یوسفی", "حیدری", "سلیمانی", "فرجی"]
# (سمت، تخصص) پرسنل.
ROLES = [("مکانیک", "موتور"), ("مکانیک", "گیربکس"), ("مکانیک", "جلوبندی"),
         ("مکانیک", "سیستم تعلیق"), ("برق‌کار", "برق و الکترونیک"),
         ("ترمزکار", "ترمز"), ("صافکار", "بدنه"), ("نقاش", "بدنه"),
         ("دیاگ‌کار", "عیب‌یابی الکترونیکی"), ("سرویس‌کار", "سرویس دوره‌ای"),
         ("مکانیک", "کولر و بخاری"), ("مکانیک", "سوخت‌رسانی")]

GARAGES = [
    {"name": "شهید همت", "city": "تهران", "province": "تهران",
     "unit": "یگان تهران", "manager": "اکبر شریفی"},
    {"name": "مرکزی", "city": "اصفهان", "province": "اصفهان",
     "unit": "یگان اصفهان", "manager": "محمود کریمی"},
    {"name": "رضا", "city": "مشهد", "province": "خراسان رضوی",
     "unit": "یگان مشهد", "manager": "جواد موسوی"},
    {"name": "سعدی", "city": "شیراز", "province": "فارس",
     "unit": "یگان شیراز", "manager": "بهنام صادقی"},
    {"name": "ستارخان", "city": "تبریز", "province": "آذربایجان شرقی",
     "unit": "یگان تبریز", "manager": "یوسف نادری"},
]

# ---------------------------------------------------------------- تاریخ شمسی
# روزهای هر ماه ۱۴۰۵ (۱۴۰۵ کبیسه نیست؛ اسفند ۲۹ روزه). برای ۱۴۰۳ اسفند ۳۰ روزه است.
# سال‌های ۱۳۹۸ تا ۱۴۰۲ هم برای تاریخ شروع پرسنل لازم‌اند (کبیسه نیستند).
_MONTH_31_30 = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29]
MONTH_DAYS = {y: list(_MONTH_31_30) for y in (1398, 1400, 1401, 1402, 1404, 1405)}
MONTH_DAYS[1403] = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 30]
# امروز: ۱۰ آذر ۱۴۰۵ = روز ۲۵۶ سال.
TODAY_DOY = 256
YEAR = 1405


def doy_to_date(doy: int, year: int = YEAR) -> str:
    """روز سال (۱ تا ۳۶۵) را به «YYYY/MM/DD» تبدیل کن."""
    days = MONTH_DAYS[year]
    month = 1
    while doy > days[month - 1]:
        doy -= days[month - 1]
        month += 1
    return f"{year}/{month:02d}/{doy:02d}"


def add_days(date_str: str, delta: int) -> str:
    """چند روز به یک تاریخ شمسی اضافه کن (سقف: امروز)."""
    year, month, day = (int(p) for p in date_str.split("/"))
    doy = sum(MONTH_DAYS[year][:month - 1]) + day + delta
    max_doy = sum(MONTH_DAYS[year]) if year != YEAR else TODAY_DOY
    doy = min(doy, max_doy)
    return doy_to_date(doy, year)


def rand_date_1405(rnd: random.Random, lo: int = 1, hi: int = TODAY_DOY) -> str:
    return doy_to_date(rnd.randint(lo, hi))


def rand_date_year(rnd: random.Random, year: int) -> str:
    days = MONTH_DAYS[year]
    month = rnd.randint(1, 12)
    return f"{year}/{month:02d}/{rnd.randint(1, days[month - 1]):02d}"


# ---------------------------------------------------------------- ابزار کوچک
def national_id(rnd: random.Random, used: set) -> str:
    """کد ملی ۱۰ رقمی با رقم کنترل درست (الگوریتم رسمی)."""
    while True:
        digits = [rnd.randint(0, 9) for _ in range(9)]
        if len(set(digits)) == 1 or digits[0] == 0:
            continue
        total = sum(d * (10 - i) for i, d in enumerate(digits))
        rest = total % 11
        check = rest if rest < 2 else 11 - rest
        code = "".join(str(d) for d in digits) + str(check)
        if code not in used:
            used.add(code)
            return code


def mobile(rnd: random.Random) -> str:
    prefix = rnd.choice(["0912", "0913", "0919", "0935", "0936", "0901", "0902"])
    return prefix + "".join(str(rnd.randint(0, 9)) for _ in range(7))


def round_price(value: int) -> int:
    """قیمت را به نزدیک‌ترین ۵۰ هزار تومان گرد کن."""
    return max(50000, round(value / 50000) * 50000)


def readiness_and_status(faults: list) -> tuple[int, str]:
    """آمادگی و وضعیت یک ارزیابی از روی خرابی‌هایش (فرمول خود برنامه)."""
    order = {"عملیاتی": 0, "عملیاتی مشروط": 1, "غیر عملیاتی": 2}
    readiness = 100
    status = "عملیاتی"
    for severity, impact in faults:
        readiness -= impact
        if order[severity] > order[status]:
            status = severity
    readiness = max(0, readiness)
    if status == "غیر عملیاتی":
        readiness = min(readiness, 29)
    return readiness, status


# ---------------------------------------------------------------- بانک خرابی هر مدل
def model_fault_pool(model: str) -> list:
    """خرابی‌های یک مدل: زیرمجموعه ثابت از خرابی‌های پایه + اضافه‌های مدل.

    بانک خرابی در دیتابیس با (نام خودرو، زیرسیستم، عنوان) یکتاست، پس
    هر مدل بانک خودش را دارد — خرابی «مختص همان خودرو» است.
    """
    rnd = random.Random(f"fault-pool-{model}")
    pool = rnd.sample(BASE_FAULTS, rnd.randint(12, 16))
    pool.extend(MODEL_EXTRAS.get(model, []))
    return pool


def build_bank(models: list) -> dict:
    """(نام خودرو، زیرسیستم، عنوان) → (دسته، تاثیر معمول) برای بانک."""
    bank = {}
    for name, _kind, _weight in models:
        for subsystem, title, severity, lo, hi in model_fault_pool(name):
            key = (name, subsystem, title)
            if key not in bank:
                bank[key] = (severity, (lo + hi) // 2)
    return bank


# ---------------------------------------------------------------- شمارنده رهگیری
def max_suffix(conn: sqlite3.Connection, table: str, column: str) -> int:
    """بزرگ‌ترین عدد آخر شماره‌های یک ستون (مثل EQ-123 → ۱۲۳)."""
    biggest = 0
    for (value,) in conn.execute(f"SELECT {column} FROM {table}"):
        try:
            number = int(str(value).rsplit("-", 1)[-1])
        except (ValueError, IndexError):
            continue
        biggest = max(biggest, number)
    return biggest


class Counters:
    """شمارنده شماره رهگیری، ادامه از بزرگ‌ترین شماره موجود در دیتابیس."""

    def __init__(self, conn: sqlite3.Connection):
        self.next = {
            "EQ": max_suffix(conn, "equipment", "tracking") + 1,
            "EV": max_suffix(conn, "evaluations", "tracking") + 1,
            "FLT": max_suffix(conn, "faults", "tracking") + 1,
            "REQ": max_suffix(conn, "repair_requests", "tracking") + 1,
            "WO": max_suffix(conn, "work_orders", "tracking") + 1,
            "FB": max_suffix(conn, "fault_bank", "tracking") + 1,
            "GRG": max_suffix(conn, "garages", "tracking") + 1,
            "PER": max_suffix(conn, "personnel", "code") + 1,
        }

    def take(self, prefix: str) -> str:
        number = self.next[prefix]
        self.next[prefix] += 1
        return f"{prefix}-{number:03d}"


# ---------------------------------------------------------------- سید پایه
def seed_units(conn: sqlite3.Connection) -> dict:
    """یگان‌های ۳۰ شهر (هر شهر ۲ یگان)؛ موجودها دوباره ساخته نمی‌شوند.

    برمی‌گرداند: نام یگان → کد یگان.
    """
    existing = {name: code for code, name in
                conn.execute("SELECT code, name FROM units")}
    used_codes = {code for code in existing.values()}
    free = (f"{i:02d}" for i in range(1, 100) if f"{i:02d}" not in used_codes)
    rows = []
    for city, _province in CITIES:
        for suffix in ("", " ۲"):
            name = f"یگان {city}{suffix}"
            if name in existing:
                continue
            code = next(free)
            existing[name] = code
            rows.append((code, name, "{}"))
    conn.executemany("INSERT OR IGNORE INTO units (code, name, extra_data)"
                     " VALUES (?, ?, ?)", rows)
    return existing


def seed_personnel(conn: sqlite3.Connection, counters: Counters,
                   units: dict, rnd: random.Random) -> list:
    """۲۰ پرسنل با فیلدهای متنوع؛ برمی‌گرداند: لیست کدهای پرسنلی."""
    used_ids = {row[0] for row in
                conn.execute("SELECT national_id FROM personnel WHERE national_id IS NOT NULL")}
    used_codes = {row[0] for row in conn.execute("SELECT code FROM personnel")}
    unit_codes = list(units.values())
    firsts = rnd.sample(FIRST_NAMES, len(FIRST_NAMES))
    lasts = rnd.sample(LAST_NAMES, len(LAST_NAMES))
    rows = []
    codes = []
    for i in range(20):
        code = counters.take("PER")
        while code in used_codes:
            code = counters.take("PER")
        used_codes.add(code)
        codes.append(code)
        role, specialty = ROLES[i % len(ROLES)]
        hourly = rnd.choice([180000, 200000, 220000, 250000, 280000, 300000,
                             350000, 400000, 450000])
        active = 0 if i in (17, 19) else 1  # ۲ نفر غیرفعال
        rows.append((code, national_id(rnd, used_ids), firsts[i], lasts[i],
                     mobile(rnd), rnd.choice(unit_codes), role, specialty,
                     hourly, round(hourly * 1.5), rand_date_year(rnd, rnd.choice([1398, 1400, 1401, 1402, 1403, 1404])),
                     active, "{}"))
    conn.executemany(
        "INSERT INTO personnel (code, national_id, first_name, last_name,"
        " phone, unit_code, role, specialty, hourly_rate, overtime_rate,"
        " start_date, active, extra_data) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        rows)
    return codes


def seed_garages(conn: sqlite3.Connection, counters: Counters, units: dict,
                 personnel_codes: list, rnd: random.Random) -> list:
    """۵ تعمیرگاه، هر کدام ۳ تعمیرکار از پرسنل؛ برمی‌گرداند لیست
    (tracking تعمیرگاه، نام، [کد ۳ تعمیرکار])."""
    rows = []
    mech_rows = []
    result = []
    for i, garage in enumerate(GARAGES):
        tracking = counters.take("GRG")
        rows.append((tracking, garage["name"], garage["city"],
                     garage["province"], units[garage["unit"]],
                     garage["manager"], mobile(rnd), "{}"))
        mechanics = personnel_codes[i * 3:(i + 1) * 3]
        for code in mechanics:
            mech_rows.append((tracking, code))
        result.append((tracking, garage["name"], mechanics))
    conn.executemany(
        "INSERT INTO garages (tracking, name, city, province, unit_code,"
        " manager_name, manager_phone, extra_data) VALUES (?,?,?,?,?,?,?,?)",
        rows)
    conn.executemany(
        "INSERT OR IGNORE INTO garage_mechanics (garage_id, personnel_code)"
        " VALUES (?, ?)", mech_rows)
    return result


# ---------------------------------------------------------------- تولید خودرو
def unique_plate(rnd: random.Random, seen: set) -> str:
    """پلاک واقعی یکتا: دو رقم + حرف + سه رقم + کد شهر."""
    while True:
        plate = (f"{rnd.randint(10, 99)}{rnd.choice(PLATE_LETTERS)}"
                 f"{rnd.randint(100, 999)}-{rnd.choice(PLATE_CODES)}")
        if plate not in seen:
            seen.add(plate)
            return plate


def generate_vehicle(rnd: random.Random, counters: Counters, units: dict,
                     bank: dict, garages: list, model_pool: dict,
                     model_names: list, model_weights: list,
                     unit_codes: list, seen_plates: set,
                     args) -> dict:
    """یک تجهیز + ۱۰ ارزیابی + خرابی‌ها + درخواست‌ها + حکم کارها.

    برمی‌گرداند دیکشنری ردیف‌های آماده برای executemany، به ترتیب
    پدر→فرزند (تجهیز، ارزیابی، خرابی، درخواست، واسط، حکم کار،
    مکانیک‌ها و قطعات حکم کار).
    """
    out = {key: [] for key in (
        "equipment", "evaluations", "faults", "requests", "request_faults",
        "work_orders", "wo_mechanics", "wo_parts")}
    model = rnd.choices(model_names, weights=model_weights)[0]
    kind = MODEL_KIND[model]
    plate = unique_plate(rnd, seen_plates)
    unit = rnd.choice(unit_codes)
    eq = counters.take("EQ")
    reg_date = rand_date_year(rnd, rnd.choice([1403, 1404, 1405]))
    out["equipment"].append((eq, plate, model, kind, unit, reg_date, "{}"))

    pool = model_pool[model]
    eval_doys = sorted(rnd.sample(range(1, 245), args.evals_per_equipment))
    for doy in eval_doys:
        date = doy_to_date(doy)
        if rnd.random() < 0.15:
            chosen = []
        else:
            k = rnd.choices([1, 2, 3], weights=[0.5, 0.35, 0.15])[0]
            chosen = rnd.sample(pool, min(k, len(pool)))
        impacts = [rnd.randint(lo, hi) for _s, _t, _sev, lo, hi in chosen]
        fault_pairs = [(sev, imp) for (_s, _t, sev, _lo, _hi), imp
                       in zip(chosen, impacts)]
        readiness, status = readiness_and_status(fault_pairs)
        ev = counters.take("EV")
        subsystem = chosen[0][0] if chosen else ""
        summary = (f"ارزیابی {date}؛ {len(chosen)} خرابی"
                   if chosen else "ارزیابی بدون خرابی")
        out["evaluations"].append(
            (ev, plate, None, subsystem, "", date, "شما",
             readiness, status, summary, "{}"))

        # وضعیت نهایی خرابی‌ها را از همین‌جا معلوم می‌کنیم: اگر حکم کار
        # بسته شود، خرابی‌های درخواست «رفع شده» و بقیه «منتقل شده» می‌شوند.
        fault_rows = []
        fault_ids = []
        for (sub, title, sev, _lo, _hi), imp in zip(chosen, impacts):
            fid = counters.take("FLT")
            fault_ids.append(fid)
            fault_rows.append([fid, ev, plate, title, sub, "باز", sev, imp,
                               bank[(model, sub, title)], "{}"])
        request_fault_idx = []
        closed_wo = None
        if chosen and rnd.random() < args.advance_rate:
            n_req = max(1, round(len(chosen) * rnd.uniform(0.7, 1.0)))
            request_fault_idx = sorted(rnd.sample(range(len(chosen)), n_req))
            req = counters.take("REQ")
            req_date = add_days(date, rnd.randint(0, 3))
            titles = "، ".join(chosen[i][1] for i in request_fault_idx[:2])
            if len(request_fault_idx) > 2:
                titles += " و…"
            out["requests"].append(
                (req, ev, fault_ids[request_fault_idx[0]], plate,
                 f"درخواست تعمیر {titles} (ارزیابی {ev})",
                 "تایید شده", req_date, "شما", "{}"))
            for i in request_fault_idx:
                out["request_faults"].append((req, fault_ids[i]))
            if rnd.random() < args.wo_rate:
                garage_id, garage_name, mechanics = rnd.choice(garages)
                wo = counters.take("WO")
                wo_date = add_days(req_date, rnd.randint(0, 2))
                closed = rnd.random() < args.closed_rate
                end_date = add_days(wo_date, rnd.randint(1, 7)) if closed else ""
                # قطعات: ۱ تا ۳ قلم از زیرسیستم خرابی‌های درخواست.
                subs = [chosen[i][0] for i in request_fault_idx]
                part_rows, parts_text = _wo_parts(rnd, subs)
                for name, qty, price in part_rows:
                    out["wo_parts"].append((wo, name, qty, price))
                # تعمیرکاران: ۱ یا ۲ نفر از ۳ تعمیرکار همین تعمیرگاه.
                for code in rnd.sample(mechanics, rnd.randint(1, 2)):
                    out["wo_mechanics"].append(
                        (wo, code, rnd.choice([1, 2, 2, 3, 4, 5, 6, 8]),
                         rnd.choice([0, 0, 0, 1, 2, 3, 4])))
                out["work_orders"].append(
                    (wo, req, plate, garage_name, parts_text,
                     "بسته شده" if closed else "باز", garage_id,
                     wo_date, end_date, "شما", "{}"))
                if closed:
                    closed_wo = (wo, end_date, subsystem)
        # وضعیت نهایی خرابی‌ها + ارزیابی سیستمی بعد از بستن حکم کار.
        if closed_wo is not None:
            wo, end_date, ev_subsystem = closed_wo
            fixed = set(request_fault_idx)
            remaining = [i for i in range(len(chosen)) if i not in fixed]
            for i, row in enumerate(fault_rows):
                row[5] = "رفع شده" if i in fixed else "منتقل شده"
            new_ev = counters.take("EV")
            rem_pairs = [(chosen[i][2], impacts[i]) for i in remaining]
            new_readiness, new_status = readiness_and_status(rem_pairs)
            out["evaluations"].append(
                (new_ev, plate, None, ev_subsystem, "", end_date, "سیستم",
                 new_readiness, new_status,
                 f"ارزیابی سیستمی پس از بسته شدن حکم کار {wo} (تاریخ {end_date})",
                 "{}"))
            for i in remaining:
                sub, title, sev, _lo, _hi = chosen[i]
                out["faults"].append(
                    (counters.take("FLT"), new_ev, plate, title, sub,
                     "باز", sev, impacts[i], bank[(model, sub, title)], "{}"))
        out["faults"].extend(tuple(r) for r in fault_rows)
    return out


def _wo_parts(rnd: random.Random, subsystems: list) -> tuple:
    """۱ تا ۳ قطعه برای حکم کار؛ ترجیحا از زیرسیستم خرابی‌ها."""
    count = rnd.randint(1, 3)
    rows = []
    texts = []
    for _ in range(count):
        sub = rnd.choice(subsystems) if subsystems else rnd.choice(list(PARTS))
        name, lo, hi = rnd.choice(PARTS.get(sub, PARTS["موتور"]))
        qty = rnd.choice([1, 1, 1, 2, 2, 3, 4])
        price = round_price(rnd.randint(lo, hi))
        rows.append((name, qty, price))
        texts.append(f"{name} ×{qty}")
    return rows, "، ".join(texts)


# ---------------------------------------------------------------- اجرا
INSERT_SQL = {
    "equipment": ("INSERT INTO equipment (tracking, plate, name, kind,"
                  " unit_code, date, extra_data) VALUES (?,?,?,?,?,?,?)"),
    "evaluations": ("INSERT INTO evaluations (tracking, plate, inspection_id,"
                    " subsystem, note, date, created_by, readiness, status,"
                    " summary, extra_data) VALUES (?,?,?,?,?,?,?,?,?,?,?)"),
    "faults": ("INSERT INTO faults (tracking, evaluation_id, plate,"
               " description, subsystem, status, severity, impact, bank_id,"
               " extra_data) VALUES (?,?,?,?,?,?,?,?,?,?)"),
    "requests": ("INSERT INTO repair_requests (tracking, evaluation_id,"
                 " fault_id, plate, description, status, date, created_by,"
                 " extra_data) VALUES (?,?,?,?,?,?,?,?,?)"),
    "request_faults": ("INSERT INTO request_faults (request_id, fault_id)"
                       " VALUES (?, ?)"),
    "work_orders": ("INSERT INTO work_orders (tracking, request_id, plate,"
                    " shop, parts, status, garage_id, date, end_date,"
                    " created_by, extra_data) VALUES (?,?,?,?,?,?,?,?,?,?,?)"),
    "wo_mechanics": ("INSERT INTO work_order_mechanics (work_order_id,"
                     " personnel_code, hours_normal, hours_overtime)"
                     " VALUES (?,?,?,?)"),
    "wo_parts": ("INSERT INTO work_order_parts (work_order_id, part_name,"
                 " quantity, unit_price) VALUES (?,?,?,?)"),
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="سید دیتای بزرگ نمایشی برای پروژه نت")
    parser.add_argument("--db", default="data/demo-big.db",
                        help="فایل دیتابیس (پیش‌فرض: data/demo-big.db)")
    parser.add_argument("--equipment", type=int, default=500000,
                        help="تعداد تجهیز (پیش‌فرض: 500000)")
    parser.add_argument("--evals-per-equipment", type=int, default=10,
                        help="ارزیابی برای هر تجهیز (پیش‌فرض: 10)")
    parser.add_argument("--advance-rate", type=float, default=0.7,
                        help="سهم ارزیابی‌های خراب‌دار که درخواست تاییدشده"
                             " می‌گیرند (پیش‌فرض: 0.7)")
    parser.add_argument("--wo-rate", type=float, default=0.7,
                        help="سهم درخواست‌ها که حکم کار می‌گیرند (پیش‌فرض: 0.7)")
    parser.add_argument("--closed-rate", type=float, default=0.6,
                        help="سهم حکم کارها که بسته می‌شوند (پیش‌فرض: 0.6)")
    parser.add_argument("--seed", type=int, default=14050910,
                        help="بذر تصادف (تکرارپذیر بودن داده‌ها)")
    parser.add_argument("--chunk", type=int, default=1000,
                        help="تجهیز در هر کامیت (پیش‌فرض: 1000)")
    parser.add_argument("--clean", action="store_true",
                        help="اگر فایل دیتابیس بود، اول پاکش کن")
    parser.add_argument("--append", action="store_true",
                        help="به دیتابیس موجود اضافه کن (شماره‌ها ادامه می‌یابند)")
    parser.add_argument("--force", action="store_true",
                        help="اجازه پاک کردن maintenance.db با --clean")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    rnd = random.Random(args.seed)
    project_root = Path(__file__).resolve().parent.parent
    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = project_root / db_path

    if db_path.exists() and args.clean:
        if db_path.name == "maintenance.db" and not args.force:
            print("خطا: --clean روی maintenance.db (دیتای واقعی) کار نمی‌کند؛"
                  " اگر واقعا همین را می‌خواهی، --force هم بده.", flush=True)
            return 2
        db_path.unlink()
        print(f"فایل قبلی پاک شد: {db_path}", flush=True)

    # اسکیما را با خود پروژه بساز (اگر فایل تازه است).
    db.set_db_path(db_path)
    db.init_db()

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA cache_size = -262144")
    conn.execute("PRAGMA temp_store = MEMORY")
    try:
        existing_equipment = conn.execute(
            "SELECT COUNT(*) FROM equipment").fetchone()[0]
        if existing_equipment and not args.append:
            print(f"خطا: دیتابیس {db_path} همین حالا {existing_equipment} تجهیز"
                  " دارد. برای اضافه کردن --append بده، یا برای پاک کردن"
                  " --clean.", flush=True)
            return 2

        counters = Counters(conn)
        units = seed_units(conn)
        unit_codes = list(units.values())
        personnel_codes = seed_personnel(conn, counters, units, rnd)
        garages = seed_garages(conn, counters, units, personnel_codes, rnd)
        conn.commit()
        print(f"یگان: {len(units)} · پرسنل: {len(personnel_codes)} ·"
              f" تعمیرگاه: {len(garages)} (هر کدام ۳ تعمیرکار)", flush=True)

        # بانک خرابی همه مدل‌ها (چند صد ردیف).
        bank_info = build_bank(MODELS)
        bank = {}
        bank_rows = []
        for (model, sub, title), (sev, impact) in bank_info.items():
            tracking = counters.take("FB")
            bank[(model, sub, title)] = tracking
            bank_rows.append((tracking, model, MODEL_KIND[model], sub, title,
                              "", sev, impact, "{}"))
        conn.executemany(
            "INSERT OR IGNORE INTO fault_bank (tracking, vehicle_name,"
            " vehicle_kind, subsystem, title, description, severity,"
            " impact, extra_data) VALUES (?,?,?,?,?,?,?,?,?)", bank_rows)
        # اگر بانکی از قبل بود، شماره واقعی‌اش را از دیتابیس بخوان.
        for tracking, model, _kind, sub, title in conn.execute(
                "SELECT tracking, vehicle_name, vehicle_kind, subsystem, title"
                " FROM fault_bank"):
            bank[(model, sub, title)] = tracking
        conn.commit()
        print(f"بانک خرابی: {len(bank)} ردیف", flush=True)

        model_pool = {name: model_fault_pool(name) for name in MODEL_NAMES}
        seen_plates = {row[0] for row in
                       conn.execute("SELECT plate FROM equipment")}

        # ایندکس‌ها را موقت برمی‌داریم (بعد از بارگذاری دوباره می‌سازیم)؛
        # درج حجیم بدون ایندکس چند برابر سریع‌تر است.
        indexes = conn.execute(
            "SELECT name, sql FROM sqlite_master"
            " WHERE type = 'index' AND sql IS NOT NULL").fetchall()
        for name, _sql in indexes:
            conn.execute(f'DROP INDEX "{name}"')
        conn.commit()

        buffers = {key: [] for key in INSERT_SQL}
        start = time.perf_counter()
        done = 0
        try:
            for i in range(args.equipment):
                data = generate_vehicle(
                    rnd, counters, units, bank, garages, model_pool,
                    MODEL_NAMES, MODEL_WEIGHTS, unit_codes, seen_plates, args)
                for key, rows in data.items():
                    buffers[key].extend(rows)
                done += 1
                if done % args.chunk == 0 or done == args.equipment:
                    for key, rows in buffers.items():
                        if rows:
                            conn.executemany(INSERT_SQL[key], rows)
                    conn.commit()
                    for rows in buffers.values():
                        rows.clear()
                    elapsed = time.perf_counter() - start
                    rate = done / elapsed if elapsed else 0
                    eta = (args.equipment - done) / rate if rate else 0
                    print(f"تجهیز {done}/{args.equipment} —"
                          f" {elapsed:,.0f} ثانیه گذشته،"
                          f" حدود {eta / 60:,.1f} دقیقه مانده",
                          flush=True)
        finally:
            # ایندکس‌ها را برگردان، حتی اگر وسط کار قطع شد.
            for _name, sql in indexes:
                conn.execute(sql)
            conn.commit()
            conn.execute("ANALYZE")
            conn.commit()

        total_seconds = time.perf_counter() - start
        print("تمام شد.", flush=True)
        for table in ("equipment", "evaluations", "faults", "repair_requests",
                      "request_faults", "work_orders", "work_order_mechanics",
                      "work_order_parts", "fault_bank", "units", "garages",
                      "personnel"):
            count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"  {table}: {count:,}", flush=True)
        size_mb = db_path.stat().st_size / (1024 * 1024)
        print(f"زمان: {total_seconds / 60:,.1f} دقیقه ·"
              f" حجم فایل: {size_mb:,.0f} مگابایت", flush=True)
        print(f"برای استفاده: VEHICLE_DB_PATH={db_path} و ری‌استارت بک‌اند.",
              flush=True)
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
