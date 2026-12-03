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
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from .dates import today_shamsi
from maintenance.report_builder import (count_report_rows,
                                        iter_report_rows, normalize_spec,
                                        view_info)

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




# ---------- رندر مستقیم با Canvas (راوند ۴۲) ----------
# پلات‌پس برای هر سلول یک Paragraph می‌ساخت و جدول را چندبار
# صفحه‌بندی می‌کرد؛ در ۲۰ هزار ردیف ~۲۰ ثانیه طول می‌کشید. اینجا
# مستقیم با Canvas می‌کشیم: ارتفاع ثابت، صفحه‌بندی دستی، سربرگ
# در هر صفحه تکرار می‌شود. ظاهر دقیقاً همان قبلی است: RTL با _fa،
# وزیرمتن، A4 افقی، سربرگ قرمز، واترمارک تارا، ردیف‌های نیمه‌شفاف.
#
# سه بهینه‌سازی که سرعت را می‌سازند (اندازه‌گیری‌شده با cProfile):
# ۱) واترمارک یک بار در یک Form XObject تعریف می‌شود و هر صفحه فقط
#    doForm می‌زند — وگرنه drawImage در هر صفحه هش MD5 عکس را
#    از اول می‌زد (~۹ ثانیه از ۲۰ ثانیه پروفایل).
# ۲) متن کل صفحه در یک TextObject جمع می‌شود؛ drawRightString به‌ازای
#    هر خط یک آبجکت متنی جدا می‌ساخت. عرض هر خط را _wrap_cell از
#    قبل حساب کرده، پس در رسم دیگر stringWidth صدا نمی‌شود.
# ۳) خط‌کش جدول (عمودی‌ها + افقی‌ها) یک بار در پایان هر صفحه کشیده
#    می‌شود، نه یک مستطیل + خط به‌ازای هر ردیف.

_MARGIN = 12 * mm            # حاشیه چپ/راست/بالا
_BOTTOM_MARGIN = 14 * mm     # حاشیه پایین (بالاتر از شماره صفحه)
_FOOTER_Y = 10 * mm          # شماره صفحه این‌قدر از پایین فاصله دارد
_BODY_FONT = "Vazirmatn"
_BODY_SIZE = 9.5
_BODY_LEADING = 13.5         # فاصله خطوط (مثل leading قدیمی)
_ROW_PAD = 4                 # پدینگ بالا/پایین ردیف
_HEADER_HEIGHT = 20
_HEADER_SIZE = 10
_MAX_LINES_PER_CELL = 8      # سقف خط در یک سلول (ردیف نباید از صفحه بلندتر شود)


def _row_fill(body_index_1based: int):
    """رنگ پس‌زمینه یک ردیف داده (شماره ۱-بنیان).

    ردیف‌های زوج نیمه‌شفاف‌اند تا واترمارک از زیرشان دیده شود؛
    ردیف‌های فرد هیچ پس‌زمینه‌ای ندارند. سربرگ قرمز مات است و
    جدا کشیده می‌شود.
    """
    return _ROW_TINT if body_index_1based % 2 == 0 else None


def _wrap_cell(text: str, font_name: str, font_size: float,
               max_width: float) -> list[tuple[str, float]]:
    """متن شکل‌یافته (visual) را به خطوطِ در عرض جا تقسیم کن.

    همان منطق Paragraph قدیمی: متن شکل‌یافته را روی فاصله می‌شکند.
    کلمه‌ای که تنهایی از عرض ستون بلندتر باشد، به اجبار نصف می‌شود.
    برمی‌گرداند [(خط، عرض خط)] — عرض از قبل حساب شده تا رسم برای
    راست‌چین‌کردن دیگر stringWidth نزند (بهینه‌سازی ۲).
    """
    if stringWidth(text, font_name, font_size) <= max_width:
        return [(text, stringWidth(text, font_name, font_size))]
    lines: list[tuple[str, float]] = []
    current = ""
    current_w = 0.0
    space_w = stringWidth(" ", font_name, font_size)
    for word in text.split(" "):
        word_w = stringWidth(word, font_name, font_size)
        trial_w = word_w if not current else current_w + space_w + word_w
        if trial_w <= max_width:
            current = word if not current else current + " " + word
            current_w = trial_w
            continue
        if current:
            lines.append((current, current_w))
        # کلمه بلند تنها را از بلندترین پیشوندِ جاشونده ببر
        while word_w > max_width and len(word) > 1:
            lo, hi = 1, len(word)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if stringWidth(word[:mid], font_name, font_size) <= max_width:
                    lo = mid
                else:
                    hi = mid - 1
            lines.append((word[:lo],
                          stringWidth(word[:lo], font_name, font_size)))
            word = word[lo:]
            word_w = stringWidth(word, font_name, font_size)
        current, current_w = word, word_w
    if current:
        lines.append((current, current_w))
    return lines


def _truncate_lines(lines: list[tuple[str, float]], font_name: str,
                    font_size: float,
                    max_width: float) -> list[tuple[str, float]]:
    """خطوط سلول را به سقف برسان؛ اگر بریده شد، آخرش '…' بگذار."""
    if len(lines) <= _MAX_LINES_PER_CELL:
        return lines
    kept = list(lines[:_MAX_LINES_PER_CELL])
    last, _w = kept[-1]
    while last and stringWidth(last + "…", font_name, font_size) > max_width:
        last = last[:-1]
    kept[-1] = (last + "…",
                stringWidth(last + "…", font_name, font_size))
    return kept


def _column_weights(columns: list[dict]) -> list[float]:
    """وزن عرض هر ستون (نسبت به هم) — از روی نوع و کلید ستون.

    ستون‌های متنیِ بلند (شرح خرابی، فهرست خرابی‌ها) سهم بیشتری از عرض
    می‌گیرند؛ عدد/درصد/تاریخ باریک‌ترند. (رفتار قدیمی همین بود: ستون
    متن عریض، ستون عددی باریک.)
    """
    weights = []
    for col in columns:
        if col["key"] in {"description", "faults"}:
            weights.append(2.0)
        else:
            weights.append({"text": 1.0, "date": 0.8, "number": 0.7,
                            "percent": 0.7, "money": 0.8}.get(
                                col.get("kind", "text"), 1.0))
    return weights


def _column_layout(columns: list[dict]) -> tuple[list[float], list[float]]:
    """عرض هر ستون + x شروع هر ستون (از حاشیه چپ)."""
    page_width = landscape(A4)[0] - 2 * _MARGIN
    weights = _column_weights(columns)
    total_w = sum(weights)
    widths = [page_width * w / total_w for w in weights]
    starts: list[float] = []
    x = _MARGIN
    for w in widths:
        starts.append(x)
        x += w
    return widths, starts


def _watermark_geometry() -> tuple[float, float, float, float] | None:
    """مختصات و اندازه واترمارک روی صفحه (x, y, w, h) — یا None."""
    watermark = _navy_watermark()
    if watermark is None:
        return None
    _data, width, height, _reader = watermark
    page_w, page_h = landscape(A4)
    aspect = width / height
    target_w = page_w * 0.75
    target_h = target_w / aspect
    if target_h > page_h * 0.9:
        target_h = page_h * 0.9
        target_w = target_h * aspect
    # عکس در وسط صفحه، ۸٪ بالاتر از مرکز (جای سربرگ/عنوان را نمی‌گیرد).
    return ((page_w - target_w) / 2,
            (page_h - target_h) / 2 + page_h * 0.08,
            target_w, target_h)


def _draw_page_decor(canvas: Canvas, page_no: int,
                     form_name: str | None) -> None:
    """واترمارک (فرم از پیش‌ساخته) + شماره صفحه روی هر صفحه."""
    if form_name is not None:
        canvas.doForm(form_name)
    canvas.saveState()
    canvas.setFont(_BODY_FONT, 8)
    canvas.setFillColor(MUTED)
    canvas.drawCentredString(landscape(A4)[0] / 2, _FOOTER_Y,
                             _fa(f"گزارش‌ساز نت — صفحه {page_no}"))
    canvas.restoreState()


def _draw_table_grid(canvas: Canvas, table_top: float, table_bottom: float,
                     boundaries: list[float], starts: list[float],
                     total_width: float) -> None:
    """خط‌کش جدول یک صفحه: قاب دور + جداکننده‌های عمودی + افقی‌ها.

    در پایان صفحه یک‌جا کشیده می‌شود (بهینه‌سازی ۳)؛ boundaries مرز
    افقی هر ردیف است (اولین = بالای سربرگ، آخرین = پایین جدول).
    """
    canvas.saveState()
    canvas.setStrokeColor(GRID)
    canvas.setLineWidth(0.5)
    canvas.rect(_MARGIN, table_bottom, total_width,
                table_top - table_bottom, stroke=1, fill=0)
    for x in starts[1:]:
        canvas.line(x, table_bottom, x, table_top)
    for y in boundaries[1:-1]:
        canvas.line(_MARGIN, y, _MARGIN + total_width, y)
    canvas.restoreState()


def _draw_title_block(canvas: Canvas, title: str, subtitle: str) -> float:
    """عنوان + زیرعنوان را فقط در صفحه اول بکش؛ y پایین بلوک را برگردان."""
    page_w, page_h = landscape(A4)
    y = page_h - _MARGIN
    canvas.saveState()
    canvas.setFillColor(DARK)
    canvas.setFont("Vazirmatn-Bold", 16)
    canvas.drawCentredString(page_w / 2, y - 18, _fa(title))
    canvas.setFont(_BODY_FONT, 9)
    canvas.setFillColor(MUTED)
    canvas.drawCentredString(page_w / 2, y - 18 - 24, _fa(subtitle))
    canvas.restoreState()
    return y - 18 - 24 - 14


PDF_CHUNK_ROWS = 500


def make_pdf_streaming(spec: dict, total: int | None = None,
                       fonts_dir: str | Path | None = None,
                       chunk_size: int = PDF_CHUNK_ROWS,
                       progress_cb=None,
                       prepared: dict | None = None) -> bytes:
    """PDF گزارش را با Canvas مستقیم بساز (راوند ۴۲؛ جایگزین پلات‌پس).

    امضا و رفتار همان قبلی است: spec نرمال می‌شود؛ total اگر داده نشد
    COUNT می‌زنیم؛ ردیف‌ها دسته‌ای (chunk_size) از iter_report_rows
    می‌آیند و همان‌طور که می‌رسند کشیده می‌شوند (هرگز کل گزارش در
    حافظه جمع نمی‌شود — مثل راوند ۳۲، فقط بدون آبجکت‌های پلات‌پس).
    ردیف‌هایی که بعد از COUNT اضافه شده‌اند هم کشیده می‌شوند و
    «مجموع ردیف‌ها» تعداد واقعیِ کشیده‌شده را نشان می‌دهد.
    progress_cb بعد از هر دسته با (streamed, total) صدا زده می‌شود.
    """
    _register_fonts(fonts_dir)
    spec = normalize_spec(spec, cap_limit=False)
    if total is None:
        total = count_report_rows(spec)
    info = view_info(spec["entity"])
    columns = list(reversed(info["columns"]))
    widths, starts = _column_layout(columns)
    total_width = sum(widths)

    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=landscape(A4))
    canvas.setTitle(info["title"])
    canvas.setAuthor("گزارش‌ساز نت")
    page_w, page_h = landscape(A4)
    content_top = page_h - _MARGIN
    content_bottom = _BOTTOM_MARGIN

    # واترمارک: یک بار در فرم تعریف می‌شود (بهینه‌سازی ۱)؛ هر صفحه
    # فقط doForm می‌زند. اگر عکسی نیست، فرم ساخته نمی‌شود.
    form_name: str | None = None
    geometry = _watermark_geometry()
    if geometry is not None:
        _data, _w, _h, reader = _navy_watermark()
        canvas.beginForm("r42-watermark", 0, 0, page_w, page_h)
        # آلفای واترمارک در خود عکس است (حداکثر _WATERMARK_ALPHA)؛
        # mask="auto" همان کانال آلفا را به‌کار می‌گیرد.
        canvas.drawImage(reader, geometry[0], geometry[1],
                         width=geometry[2], height=geometry[3], mask="auto")
        canvas.endForm()
        form_name = "r42-watermark"

    page_no = 1
    streamed = 0
    # وضعیت صفحه جاری: آبجکت متنی (متن کل صفحه در آن جمع می‌شود)،
    # مرزهای افقی ردیف‌ها برای خط‌کش پایان صفحه، و y جاری.
    text_obj = canvas.beginText()
    boundaries: list[float] = []
    table_top: float | None = None
    y = content_top

    def _finish_page() -> None:
        """صفحه جاری را تمام کن: خط‌کش + متن + دکور + صفحه بعد."""
        nonlocal page_no, text_obj, boundaries, table_top
        if table_top is not None and boundaries:
            _draw_table_grid(canvas, table_top, boundaries[-1],
                             boundaries, starts, total_width)
        canvas.drawText(text_obj)
        _draw_page_decor(canvas, page_no, form_name)
        canvas.showPage()
        page_no += 1
        text_obj = canvas.beginText()
        boundaries = []
        table_top = None

    def _draw_header() -> float:
        """سربرگ قرمز در y جاری؛ y پایین سربرگ را برگردان."""
        nonlocal table_top, boundaries
        y_top = y
        y_bottom = y_top - _HEADER_HEIGHT
        canvas.saveState()
        canvas.setFillColor(RED)
        canvas.rect(_MARGIN, y_bottom, total_width, _HEADER_HEIGHT,
                    stroke=0, fill=1)
        canvas.restoreState()
        text_obj.setFont("Vazirmatn-Bold", _HEADER_SIZE)
        text_obj.setFillColor(colors.white)
        for col, w, x in zip(columns, widths, starts):
            label = _fa(str(col["label"]))
            text_w = w - 10
            label_w = stringWidth(label, "Vazirmatn-Bold", _HEADER_SIZE)
            while label and label_w > text_w:
                label = label[:-1]
                label_w = stringWidth(label, "Vazirmatn-Bold", _HEADER_SIZE)
            if label != _fa(str(col["label"])):
                label = (label[:-1] + "…") if label else ""
                label_w = stringWidth(label, "Vazirmatn-Bold", _HEADER_SIZE)
            baseline = y_bottom + (_HEADER_HEIGHT - _HEADER_SIZE) / 2 + 1
            text_obj.setTextOrigin(x + w - 5 - label_w, baseline)
            text_obj.textOut(label)
        table_top = y_top
        boundaries = [y_top, y_bottom]
        return y_bottom

    def _draw_row(cells: list[list[tuple[str, float]]],
                  row_height: float, body_index: int) -> float:
        """یک ردیف داده در y جاری؛ y پایین ردیف را برگردان."""
        nonlocal boundaries
        y_top = y
        y_bottom = y_top - row_height
        fill = _row_fill(body_index)
        if fill is not None:
            canvas.saveState()
            canvas.setFillColor(fill)
            canvas.rect(_MARGIN, y_bottom, total_width, row_height,
                        stroke=0, fill=1)
            canvas.restoreState()
        text_obj.setFont(_BODY_FONT, _BODY_SIZE)
        text_obj.setFillColor(DARK)
        # بلوک متن وسط ردیف (مثل VALIGN MIDDLE قدیمی)
        first_baseline = y_top - _ROW_PAD - _BODY_SIZE
        for lines, w, x in zip(cells, widths, starts):
            for i, (line, line_w) in enumerate(lines):
                text_obj.setTextOrigin(
                    x + w - 5 - line_w,
                    first_baseline - i * _BODY_LEADING)
                text_obj.textOut(line)
        boundaries.append(y_bottom)
        return y_bottom

    # --- صفحه اول: عنوان + زیرعنوان + سربرگ ---
    y = _draw_title_block(
        canvas, info["title"],
        f"{spec['entity']} — {total} ردیف")
    y = _draw_header()

    if total == 0:
        # مثل قدیمی: فقط «چیزی پیدا نشد.» زیر سربرگ
        canvas.saveState()
        canvas.setFont(_BODY_FONT, 11)
        canvas.setFillColor(MUTED)
        canvas.drawCentredString(page_w / 2, y - 30,
                                 _fa("چیزی پیدا نشد."))
        canvas.restoreState()
    else:
        row_iter = iter_report_rows(spec, chunk_size=chunk_size,
                                    prepared=prepared)
        try:
            for chunk in row_iter:
                for row in chunk:
                    cells: list[list[tuple[str, float]]] = []
                    max_lines = 1
                    for col, w in zip(columns, widths):
                        text_w = w - 10
                        text = _fa(_format_value(col["kind"],
                                                 row.get(col["key"])))
                        lines = _wrap_cell(text, _BODY_FONT, _BODY_SIZE,
                                           text_w)
                        lines = _truncate_lines(lines, _BODY_FONT,
                                                _BODY_SIZE, text_w)
                        cells.append(lines)
                        max_lines = max(max_lines, len(lines))
                    row_height = _ROW_PAD * 2 + max_lines * _BODY_LEADING
                    if y - row_height < content_bottom:
                        _finish_page()
                        y = content_top
                        y = _draw_header()
                    y = _draw_row(cells, row_height, streamed + 1)
                    streamed += 1
                if progress_cb is not None:
                    progress_cb(streamed, total)
        finally:
            row_iter.close()

    # --- خط مجموع (تعداد واقعی کشیده‌شده) ---
    if y - 22 < content_bottom:
        _finish_page()
        y = content_top
    canvas.saveState()
    canvas.setFont(_BODY_FONT, 8)
    canvas.setFillColor(MUTED)
    canvas.drawCentredString(page_w / 2, y - 16,
                             _fa(f"مجموع ردیف‌ها: {streamed}"))
    canvas.restoreState()

    # صفحه آخر: خط‌کش + متن + دکور، بدون showPage اضافه (save خودش می‌بندد)
    if table_top is not None and boundaries:
        _draw_table_grid(canvas, table_top, boundaries[-1],
                         boundaries, starts, total_width)
    canvas.drawText(text_obj)
    _draw_page_decor(canvas, page_no, form_name)
    canvas.save()
    return buffer.getvalue()
