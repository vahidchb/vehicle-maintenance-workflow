"""خروجی PDF گزارش‌ساز — فارسی، راست‌به‌چپ، با فونت وزیرمتن.

متن فارسی در PDF به «شکل‌دهی» نیاز دارد: حروف به‌هم‌چسبیده با
arabic-reshaper شکل می‌گیرند و با python-bidi به ترتیب دیداری
(راست‌به‌چپ) درمی‌آیند، وگرنه حروف جدا جدا و برعکس چاپ می‌شوند.
فونت وزیرمتن (Regular + Bold) در ریپو نیست (فایل باینری است و روی
گیت نمی‌رود)؛ یک بار با `python scripts/download_fonts.py` دانلود
می‌شود و در data/fonts/ می‌نشیند. اگر فونت نباشد، خطای فارسی واضح
برمی‌گردد تا PDF خراب ساخته نشود.

پس‌زمینه PDF یک عکس کم‌رنگ سرمه‌ای از خودروست (واترمارک): عکس از
frontend/public/ برداشته می‌شود — اول samand.jpg، اگر نبود tara.jpg،
dena-plus.jpg، pride.jpg، pars.jpg (اولین فایلی که باشد). با Pillow
(همراه reportlab می‌آید) به دو رنگ سرمه‌ای/سفید تبدیل و لبه‌هایش
محو می‌شود تا مستطیل عکس دیده نشود. اگر هیچ عکسی نباشد یا Pillow
در دسترس نباشد، PDF بدون واترمارک ولی سالم ساخته می‌شود.
"""

import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Flowable, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

from .dates import today_shamsi

# ریشه پروژه = پوشه والد maintenance؛ فونت‌ها در data/fonts/ هستند.
_FONTS_DIR = Path(__file__).resolve().parent.parent / "data" / "fonts"
_REGULAR = "Vazirmatn-Regular.ttf"
_BOLD = "Vazirmatn-Bold.ttf"

# واترمارک: سرمه‌ای #1B2A4A، شفافیت ~۲۲٪ (هایلایت ولی کم‌رنگ).
NAVY = (27, 42, 74)
_WATERMARK_ALPHA = 55  # از ۲۵۵ — بزرگ‌تر = پررنگ‌تر
# عکس خودرو، به ترتیب اولویت (نسبت به ریشه پروژه)؛ اولین موجود برنده است.
# تارا اول است — وحید عکس پیش‌نمایش (تارا) را از سمند خوشگل‌تر دانست.
CAR_PHOTO_CANDIDATES = [
    "frontend/public/tara.jpg",
    "frontend/public/samand.jpg",
    "frontend/public/dena-plus.jpg",
    "frontend/public/pride.jpg",
    "frontend/public/pars.jpg",
]

RED = colors.HexColor("#e10600")
DARK = colors.HexColor("#1a1a1e")
# ردیف‌های یکی‌درمیان: خاکستری خیلی روشن ولی نیمه‌شفاف تا واترمارک
# خودرو از پشت ردیف‌ها هم دیده شود (onPage زیر محتوا کشیده می‌شود).
_ROW_TINT = colors.Color(0.957, 0.957, 0.965, alpha=0.5)
GRID = colors.HexColor("#c9c9cf")
MUTED = colors.HexColor("#666666")

_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


class FontMissingError(FileNotFoundError):
    """فونت وزیرمتن پیدا نشد — پیامش می‌گوید چه باید کرد."""


def _fonts_dir(fonts_dir: str | Path | None) -> Path:
    return Path(fonts_dir) if fonts_dir else _FONTS_DIR


def ensure_fonts(fonts_dir: str | Path | None = None) -> tuple[Path, Path]:
    """وجود دو فایل فونت را چک کن؛ نبود، خطای فارسی بده."""
    directory = _fonts_dir(fonts_dir)
    regular = directory / _REGULAR
    bold = directory / _BOLD
    missing = [p.name for p in (regular, bold) if not p.is_file()]
    if missing:
        raise FontMissingError(
            "فونت وزیرمتن پیدا نشد "
            f"({', '.join(missing)} در {directory}). "
            "اول این را اجرا کن: python scripts/download_fonts.py")
    return regular, bold


# راوند ۴۰ — ورکر دائمی: این پرچم دیگر bool نیست، پوشه‌ای است که
# فونت‌هایش ثبت شده (False یعنی هنوز ثبت نشده). در ورکر تک‌مصرفِ
# راند ۳۶ تا ۳۸ هر جاب پروسه تازه داشت و «یک بار ثبت شد» کافی بود؛
# ولی ورکر دائمی چند جاب را در یک پروسه می‌سازد و fonts_dir هر جاب
# می‌تواند فرق کند (تست «فونت نیست» با پوشه خالی). پس اگر پوشه عوض
# شد، فونت‌ها دوباره اعتبارسنجی و ثبت می‌شوند — پوشه خراب هنوز خطا
# می‌دهد، حتی اگر جاب قبلی فونت خوب را ثبت کرده باشد. (تست‌ها هنوز
# با `pdf_report._fonts_registered = False` کش را خالی می‌کنند.)
_fonts_registered = False


def _register_fonts(fonts_dir: str | Path | None = None) -> None:
    global _fonts_registered
    directory = _fonts_dir(fonts_dir)
    if _fonts_registered is not False and _fonts_registered == directory:
        return
    regular, bold = ensure_fonts(fonts_dir)
    pdfmetrics.registerFont(TTFont("Vazirmatn", str(regular)))
    pdfmetrics.registerFont(TTFont("Vazirmatn-Bold", str(bold)))
    _fonts_registered = directory


_CACHE_UNSET = object()
# کش واترمارک: (بایت‌های PNG، پهنا، ارتفاع، ImageReader کش‌شده) یا None
# (یعنی عکسی نیست). ImageReader کش‌شده مهم است: reportlab عکس را با
# identity ریدر (id شیء) در سند اینترن می‌کند — اگر هر صفحه یک ریدر
# تازه می‌ساخت (مثل قبل از راوند ۳۶)، هر صفحه PNG را از نو دیکد و
# دوباره در PDF جا می‌داد (~۶۷ میلی‌ثانیه به‌ازای هر صفحه، یعنی نیمی
# از زمان رندر گزارش پنج‌هزار ردیفی). با یک ریدر واحد، دیکد و embed
# فقط یک بار انجام می‌شود و صفحه‌های بعد فقط به همان XObject ارجاع
# می‌دهند. ریدر، BytesIO خودش را در fp نگه می‌دارد، پس زنده می‌ماند.
_watermark_cache = _CACHE_UNSET


def _navy_watermark() -> tuple[bytes, int, int, "ImageReader"] | None:
    """عکس خودرو را به واترمارک سرمه‌ای کم‌رنگ تبدیل کن (PNG با آلفا).

    تیره‌ها سرمه‌ای می‌شوند، روشن‌ها سفید؛ لبه‌ها محو می‌شود تا
    مستطیل عکس دیده نشود. نتیجه کش می‌شود (هر پروسه یک بار).
    نبودِ عکس یا Pillow یعنی None — یعنی PDF بدون واترمارک.
    """
    global _watermark_cache
    if _watermark_cache is not _CACHE_UNSET:
        return _watermark_cache
    _watermark_cache = None
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageOps

        root = Path(__file__).resolve().parent.parent
        photo = next((root / p for p in CAR_PHOTO_CANDIDATES
                      if (root / p).is_file()), None)
        if photo is None:
            return None
        img = Image.open(photo).convert("L")
        img.thumbnail((1200, 1200))
        img = ImageOps.autocontrast(img)
        # بالای عکس معمولا آسمان خالی است؛ ۱۲٪ بالایی را می‌بریم تا
        # بدنه خودرو بالاتر بیاید و پشت جدول (بالای صفحه) قرار بگیرد.
        width, height = img.size
        img = img.crop((0, int(height * 0.12), width, height))
        width, height = img.size
        # دو رنگ: تیره → سرمه‌ای، روشن → سفید (هر کانال جدا، با merge).
        def channel(navy_value: int):
            return img.point([round(navy_value + (255 - navy_value) * g / 255)
                              for g in range(256)])
        rgba = Image.merge("RGB", tuple(channel(v) for v in NAVY)).convert("RGBA")
        # ماسک آلفا: وسط پر، لبه‌ها محو تا مستطیل عکس دیده نشود.
        feather = max(4, int(min(width, height) * 0.08))
        mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(mask).rectangle(
            [feather, feather, width - feather, height - feather], fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(feather))
        rgba.putalpha(mask.point(
            lambda v: round(v / 255 * _WATERMARK_ALPHA)))
        buffer = BytesIO()
        rgba.save(buffer, "PNG")
        data = buffer.getvalue()
        _watermark_cache = (data, width, height, ImageReader(BytesIO(data)))
        return _watermark_cache
    except Exception:
        return None


# حروف راست‌به‌چپ قوی (عربی/فارسی/عبری) — فقط این‌ها به شکل‌دهی و
# بازچینش bidi نیاز دارند؛ ارقام فارسی (۰-۹)، ٪، ٬، خط تیره و اسلش
# «ضعیف»‌اند و reshape/get_display روی رشته‌ای که فقط آن‌ها را دارد
# هیچ تغییری نمی‌دهد. _fa رشته‌های بدون حرف را از مسیر سریع برمی‌گرداند.
_RTL_LETTER_RE = re.compile(
    r"[\u0590-\u05ff\u0621-\u064a\u0671-\u06d3\ufe70-\ufeff\ufb50-\ufdff]")


@lru_cache(maxsize=8192)
def _reshape_display(text: str) -> str:
    """شکل‌دهی + ترتیب دیداری یک رشته — کش‌شده.

    بیشتر سلول‌های یک گزارش تکراری‌اند (وضعیت، یگان، مدل خودرو، تاریخ)؛
    reshape خالص پایتون است و هر بار ۵ بار از ConfigParser می‌خواند —
    بدون کش، ۳۵ هزار سلول نمای تجهیزات ~۵ ثانیه فقط reshape می‌خواست.
    رشته‌های بدون حرف راست‌به‌چپ اصلا reshape نمی‌شوند (مسیر سریع بالا).
    """
    if not _RTL_LETTER_RE.search(text):
        return text
    return get_display(arabic_reshaper.reshape(text))


def _fa(text: object) -> str:
    """متن را برای PDF آماده کن: ارقام فارسی + شکل‌دهی + ترتیب دیداری."""
    return _reshape_display(str(text).translate(_FA_DIGITS))


def _format_value(kind: str, value) -> str:
    """مقدار یک سلول را برای PDF خوش‌خوان کن (ارقام فارسی، جداکننده هزارگان)."""
    if value in ("", None):
        return "—"
    if kind in ("money", "number", "percent"):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        if number.is_integer():
            text = f"{int(number):,}".replace(",", "٬")
        else:
            text = f"{number:,.2f}".replace(",", "٬")
        return f"{text}٪" if kind == "percent" else text
    return str(value)


def _styles() -> dict:
    return {
        "title": ParagraphStyle("title", fontName="Vazirmatn-Bold",
                                fontSize=16, leading=24, textColor=DARK,
                                alignment=1, spaceAfter=4),
        "subtitle": ParagraphStyle("subtitle", fontName="Vazirmatn",
                                   fontSize=10, leading=15, textColor=MUTED,
                                   alignment=1, spaceAfter=10),
        "header": ParagraphStyle("header", fontName="Vazirmatn-Bold",
                                 fontSize=10, leading=14, textColor=colors.white,
                                 alignment=2),
        "cell": ParagraphStyle("cell", fontName="Vazirmatn",
                               fontSize=9.5, leading=13.5, textColor=DARK,
                               alignment=2),
        "empty": ParagraphStyle("empty", fontName="Vazirmatn",
                                fontSize=11, leading=16, textColor=MUTED,
                                alignment=1, spaceBefore=20),
        "footer": ParagraphStyle("footer", fontName="Vazirmatn",
                                 fontSize=8, leading=11, textColor=MUTED,
                                 alignment=1),
    }


def _column_weights(columns: list[dict]) -> list[int]:
    """پهنای ستون‌ها: شرح و خرابی‌ها پهن‌تر، بقیه باریک‌تر."""
    wide = {"description", "faults", "vehicle", "name", "garage"}
    weights = []
    for column in columns:
        if column["key"] in ("description", "faults"):
            weights.append(3)
        elif column["key"] in wide:
            weights.append(2)
        else:
            weights.append(1)
    return weights


def _table_style(n_body_rows: int) -> TableStyle:
    """استایل جدول گزارش: سربرگ قرمز مات، ردیف‌ها نیمه‌شفاف.

    `onPage` در reportlab اول صفحه (زیر محتوا) کشیده می‌شود، پس
    پس‌زمینه مات ردیف‌ها واترمارک را می‌پوشاند. ردیف‌های فرد هیچ
    پس‌زمینه‌ای ندارند و ردیف‌های زوج فقط تینت نیمه‌شفاف (آلفا ۰٫۵)
    می‌گیرند تا عکس خودرو از پشت داده‌ها دیده شود؛ سربرگ قرمز مات
    می‌ماند تا عنوان‌ها خوانا بمانند.

    راوند ۳۶: سلول‌های بدنه معمولا رشته ساده‌اند (نه Paragraph) و
    فونت/اندازه/ترازشان از همین‌جا می‌آید — FONTNAME و FONTSIZE و
    LEADING و ALIGN فقط برای ردیف‌های بدنه (از ردیف ۱ به بعد) اعمال
    می‌شوند تا سربرگ (که Paragraph است و استایل خودش را دارد) دست
    نخورد. مقدارها عین استایل «cell» قدیمی‌اند (وزیرمتن ۹٫۵، leading
    ۱۳٫۵، راست‌چین، تیره) تا خروجی با نسخه Paragraph مو نَزند.
    """
    commands = [
        ("BACKGROUND", (0, 0), (-1, 0), RED),
        ("GRID", (0, 0), (-1, -1), 0.5, GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("FONTNAME", (0, 1), (-1, -1), "Vazirmatn"),
        ("FONTSIZE", (0, 1), (-1, -1), 9.5),
        ("LEADING", (0, 1), (-1, -1), 13.5),
        ("TEXTCOLOR", (0, 1), (-1, -1), DARK),
        ("ALIGN", (0, 1), (-1, -1), "RIGHT"),
    ]
    for row_index in range(2, n_body_rows + 1, 2):
        commands.append(
            ("BACKGROUND", (0, row_index), (-1, row_index), _ROW_TINT))
    return TableStyle(commands)


def _page_decor():
    """دکور هر صفحه PDF: واترمارک خودرو + شماره صفحه پایین."""
    def page_decor(canvas, doc):
        canvas.saveState()
        watermark = _navy_watermark()
        if watermark is not None:
            data, img_w, img_h, reader = watermark
            page_w, page_h = landscape(A4)
            # واترمارک از بالای قاب شروع می‌شود تا بدنه خودرو پشت جدول
            # (بالای صفحه) بیفتد، نه فقط در فضای خالی زیر آن.
            avail_w = page_w - 2 * 12 * mm
            width = avail_w * 0.92
            height = width * img_h / img_w
            max_h = page_h * 0.85
            if height > max_h:
                height = max_h
                width = height * img_w / img_h
            # ریدر کش‌شده (نه ImageReader تازه به‌ازای هر صفحه): همان
            # شیء یعنی همان XObject در PDF — دیکد و embed فقط یک بار.
            canvas.drawImage(
                reader,
                (page_w - width) / 2, page_h - 12 * mm - height,
                width=width, height=height, mask="auto")
        text = _fa(f"گزارش‌ساز نت — صفحه {doc.page}")
        canvas.setFont("Vazirmatn", 8)
        canvas.setFillColor(MUTED)
        canvas.drawCentredString(landscape(A4)[0] / 2, 10 * mm, text)
        canvas.restoreState()

    return page_decor


# --- PDF استریمینگ (راوند ۳۲ + سلول رشته‌ای راوند ۳۶): همه ردیف‌ها،
# بدون اینکه همه‌شان یکجا در حافظه بیایند ---
# هر دسته ردیف یک Table جدا می‌شود و فقط وقتی قالب به آن می‌رسد ساخته
# می‌شود (Table تنبل)؛ پس یک گزارش ۶۳ هزار ردیفی هیچ‌وقت بیشتر از یک
# دسته سلول در حافظه ندارد. قالب reportlab فقط با همان پروتکل
# عمومی Flowable کار می‌کند (wrap/draw/split) — پس ترتیب دسته‌ها همان
# ترتیب کرسر دیتابیس است و هیچ دسته‌ای زودتر از نوبتش ساخته نمی‌شود
# (keepWithNext همه صفر است؛ چیزی به جلو نگاه نمی‌کند).
PDF_CHUNK_ROWS = 500


class _TableHolder(Flowable):
    """یک Table که یا آماده است یا با build ساخته می‌شود — اولین wrap.

    build یک callable است که دسته بعدی ردیف‌ها را از لیست ردیف‌ها می‌گیرد و
    Table آن را برمی‌گرداند (یا None اگر ردیفی نمانده باشد). جدولِ ساخته‌شده
    کش می‌شود تا wrap/draw/split چندباره همان را ببینند.
    """

    def __init__(self, table=None, build=None):
        super().__init__()
        self._table = table
        self._build = build

    def _table_or_none(self):
        if self._table is None and self._build is not None:
            self._table = self._build()
            self._build = None
        return self._table

    def wrap(self, avail_width, avail_height):
        table = self._table_or_none()
        if table is None:
            return (avail_width, 0)
        return table.wrap(avail_width, avail_height)

    def draw(self):
        table = self._table_or_none()
        if table is not None:
            table.drawOn(self.canv, 0, 0)
        # راوند ۳۶: جدولِ کشیده‌شده را همین‌جا رها کن. holder در لیست
        # story می‌ماند و اگر جدول کش‌شده را نگه دارد، حافظه با تعداد
        # ردیف‌ها خطی رشد می‌کند (گزارش ۷۱ هزار ردیفی: ۱۴۴ دسته ×
        # ~۱٫۲ مگابایت ≈ ۱۷۸ مگابایت اضافه — همان رشدی که احتمالا
        # پروسه بک‌اند را موقع رندر ۶۳ هزار ردیفی کشت). بعد از draw،
        # قالب دیگر به این holder برنمی‌گردد، پس رهاکردن امن است.

        self._table = None

    def split(self, avail_width, avail_height):
        table = self._table_or_none()
        if table is None:
            return []
        parts = table.split(avail_width, avail_height)
        if not parts:
            # هیچ ردیفی در فضای باقی‌مانده جا نمی‌شود (مثلا ۵pt ته صفحه):
            # جدول را نگه دار — قالب به صفحه بعد می‌رود و همین holder را
            # دوباره امتحان می‌کند. اگر اینجا رها می‌شد، wrap بعدی صفر
            # برمی‌گرداند و همه ردیف‌های باقی‌مانده بی‌صدا گم می‌شدند
            # (باگی که اول راوند ۳۶ همین را کرد: PDF پنج‌هزار ردیفی از
            # ۱٫۵۸ مگابایت به ۰٫۷۳ مگابایت افتاد).
            return []
        # جدول اصلی بعد از تقسیم دیگر لازم نیست — هر قسمت جدول
        # خودش را دارد؛ مثل draw رها می‌شود تا حافظه انباشته نشود.
        self._table = None
        return [_TableHolder(table=part) for part in parts]


class _DeferredTotal(Flowable):
    """خط «مجموع ردیف‌ها: N» در انتهای گزارش.

    تعداد را موقعی می‌خواند که قالب به این خط می‌رسد — یعنی بعد از اینکه
    همه دسته‌ها استریم شدند، پس عدد نهایی و درست است (حتی اگر زیرنویس
    بالای صفحه از total قدیمیِ spec آمده باشد و دیتا وسط دانلود عوض شده باشد).
    """

    def __init__(self, count_fn, styles):
        super().__init__()
        self._count_fn = count_fn
        self._styles = styles
        self._para = None

    def _ensure(self):
        if self._para is None:
            self._para = Paragraph(
                _fa(f"مجموع ردیف‌ها: {_format_value('number', self._count_fn())}"),
                self._styles["footer"])
        return self._para

    def wrap(self, avail_width, avail_height):
        self._para = None  # هر بار تازه بساز؛ تعداد تا اینجا نهایی است
        return self._ensure().wrap(avail_width, avail_height)

    def draw(self):
        self._ensure().drawOn(self.canv, 0, 0)

    def split(self, avail_width, avail_height):
        return []


def _chunk_table(columns: list[dict], widths: list[float],
                 styles: dict, rows: list[dict]) -> Table:
    """یک دسته ردیف را به Table تبدیل کن — همان سلول‌ها و استایل PDF.

    هر دسته سربرگ خودش را دارد (repeatRows=1) تا هر صفحه‌ای که دسته
    روی آن می‌افتد سربرگ داشته باشد.

    راوند ۳۶ — سلول رشته‌ای به‌جای Paragraph: سلولی که متن شکل‌گرفته‌اش
    در ستون جا می‌شود (stringWidth ≤ پهنا − ۱۰pt فاصله دو طرف) به‌صورت
    رشته ساده می‌رود؛ reportlab رشته را با drawString می‌کشد (ALIGN از
    _table_style) و دیگر برای هر سلول یک Paragraph با wrap و محاسبه
    خط‌شکنی ساخته نمی‌شود — همان گلوگاهی که رندر را ~۵ میلی‌ثانیه به‌ازای
    هر ردیف می‌کرد. سلولی که جا نمی‌شود (مثلا شرح خرابی بلند در ستون
    باریک) همان Paragraph قدیمی می‌ماند تا متن چندخطه شود و سرریز نکند؛
    خروجی دیداری در هر دو حالت یکی است. سربرگ همیشه Paragraph می‌ماند
    (فقط چند سلول در هر دسته است و استایل توپر/سفید خودش را دارد).
    اندازه‌گیری روی دیتابیس متوسط: در نمای تجهیزات ۳۵٬۰۰۰ از ۳۵٬۰۰۰
    سلول رشته‌ای شدند (۱۰۰٪).
    """
    header = [Paragraph(_fa(c["label"]), styles["header"]) for c in columns]
    body = []
    for row in rows:
        cells = []
        for column, width in zip(columns, widths):
            text = _fa(_format_value(column["kind"], row.get(column["key"])))
            if stringWidth(text, "Vazirmatn", 9.5) <= width - 10:
                cells.append(text)
            else:
                cells.append(Paragraph(text, styles["cell"]))
        body.append(cells)
    table = Table([header] + body, colWidths=widths, repeatRows=1)
    table.setStyle(_table_style(len(body)))
    return table


def make_pdf_streaming(spec: dict, total: int | None = None,
                       fonts_dir: str | Path | None = None,
                       chunk_size: int = PDF_CHUNK_ROWS,
                       progress_cb=None, prepared: dict | None = None) -> bytes:
    """از یک spec گزارش، PDF فارسی بساز — همه ردیف‌های مطابق، بدون LIMIT.

    total: تعداد واقعی ردیف‌ها برای زیرنویس؛ اگر داده نشد، یک COUNT زده
    می‌شود (مسیر مستقیم API). وقتی از چت می‌آید، total همان COUNT چت است
    و PDF هیچ COUNT دوباره‌ای نمی‌زند — کل کار: یک COUNT در چت + یک اسکن
    کامل ردیف‌ها در PDF (نه دو اسکن).
    progress_cb: اگر داده شد، بعد از ساخته‌شدن هر دسته با
    (ردیف‌های ساخته‌شده تا اینجا، total) صدا زده می‌شود — ورکر پس‌زمینه
    (راوند ۳۶) با آن پیشرفت را در فایل وضعیت جاب می‌نویسد؛ مسیر فوری
    None می‌فرستد.
    """
    from . import report_builder

    _register_fonts(fonts_dir)
    spec = report_builder.normalize_spec(spec, cap_limit=False)
    if total is None:
        total = report_builder.count_report_rows(spec)
    info = report_builder.view_info(spec["entity"])
    styles = _styles()

    columns = list(reversed(info["columns"]))
    page_width = landscape(A4)[0] - 2 * 12 * mm
    weights = _column_weights(columns)
    widths = [page_width * w / sum(weights) for w in weights]

    story = [Paragraph(_fa(info["title"]), styles["title"])]
    subtitle = " | ".join(part for part in [
        report_builder.filters_summary(spec),
        f"{total} ردیف",
        today_shamsi(),
    ] if part and part != "بدون فیلتر")
    story.append(Paragraph(_fa(subtitle), styles["subtitle"]))

    if total == 0:
        story.append(Paragraph(_fa("چیزی پیدا نشد."), styles["empty"]))
        row_iter = None
    else:
        # prepared (راوند ۳۸): کوئری هسته آماده از پروسه API — ورکر
        # با آن هیچ‌وقت بهینه‌ساز را صدا نمی‌زند (openai نمی‌بیند).
        row_iter = report_builder.iter_report_rows(
            spec, chunk_size, prepared=prepared)
        state = {"streamed": 0}

        def next_table():
            try:
                chunk = next(row_iter)
            except StopIteration:
                return None
            state["streamed"] += len(chunk)
            if progress_cb is not None:
                progress_cb(state["streamed"], total)
            return _chunk_table(columns, widths, styles, chunk)

        # یک holder اضافه‌تر از تقسیم total: اگر بین COUNT چت و ساخت PDF
        # چند ردیف اضافه شده باشد، سرریز گم نمی‌شود (holder خالی ارتفاع صفر دارد).
        n_chunks = (total + chunk_size - 1) // chunk_size + 1
        for _ in range(n_chunks):
            story.append(_TableHolder(build=next_table))
        story.append(_DeferredTotal(lambda: state["streamed"], styles))
        story.append(Spacer(1, 6 * mm))

    page_decor = _page_decor()

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm,
        topMargin=12 * mm, bottomMargin=14 * mm,
        title=info["title"], author="گزارش‌ساز نت")
    try:
        doc.build(story, onFirstPage=page_decor, onLaterPages=page_decor)
    finally:
        # ژنراتور ردیف‌ها را رها کن تا لیست ردیف‌ها آزاد شود — حتی اگر
        # ساخت PDF وسط راه خطا داد.
        if row_iter is not None:
            row_iter.close()
    return buffer.getvalue()
