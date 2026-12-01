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
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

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


_fonts_registered = False


def _register_fonts(fonts_dir: str | Path | None = None) -> None:
    global _fonts_registered
    if _fonts_registered:
        return
    regular, bold = ensure_fonts(fonts_dir)
    pdfmetrics.registerFont(TTFont("Vazirmatn", str(regular)))
    pdfmetrics.registerFont(TTFont("Vazirmatn-Bold", str(bold)))
    _fonts_registered = True


_CACHE_UNSET = object()
# کش واترمارک: (بایت‌های PNG، پهنا، ارتفاع) یا None (یعنی عکسی نیست).
_watermark_cache = _CACHE_UNSET


def _navy_watermark() -> tuple[bytes, int, int] | None:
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
        _watermark_cache = (buffer.getvalue(), width, height)
        return _watermark_cache
    except Exception:
        return None


def _fa(text: object) -> str:
    """متن را برای PDF آماده کن: ارقام فارسی + شکل‌دهی + ترتیب دیداری."""
    shaped = arabic_reshaper.reshape(str(text).translate(_FA_DIGITS))
    return get_display(shaped)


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
    """
    commands = [
        ("BACKGROUND", (0, 0), (-1, 0), RED),
        ("GRID", (0, 0), (-1, -1), 0.5, GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]
    for row_index in range(2, n_body_rows + 1, 2):
        commands.append(
            ("BACKGROUND", (0, row_index), (-1, row_index), _ROW_TINT))
    return TableStyle(commands)


def make_pdf(result: dict, fonts_dir: str | Path | None = None) -> bytes:
    """از نتیجه build_report یک PDF فارسی بساز و بایت‌هایش را برگردان."""
    _register_fonts(fonts_dir)
    styles = _styles()

    # جدول راست‌به‌چپ: ستون‌ها را برعکس می‌کنیم تا ستون اول سمت راست باشد.
    columns = list(reversed(result["columns"]))
    page_width = landscape(A4)[0] - 2 * 12 * mm
    weights = _column_weights(columns)
    widths = [page_width * w / sum(weights) for w in weights]

    story = [Paragraph(_fa(result["title"]), styles["title"])]
    subtitle = " | ".join(part for part in [
        result.get("filters_text") or "",
        f"{result['total']} ردیف",
        today_shamsi(),
    ] if part and part != "بدون فیلتر")
    story.append(Paragraph(_fa(subtitle), styles["subtitle"]))

    if not result["rows"]:
        story.append(Paragraph(_fa("چیزی پیدا نشد."), styles["empty"]))
    else:
        header = [Paragraph(_fa(c["label"]), styles["header"]) for c in columns]
        body = []
        for row in result["rows"]:
            body.append([
                Paragraph(_fa(_format_value(c["kind"], row.get(c["key"]))),
                          styles["cell"])
                for c in columns
            ])
        table = Table([header] + body, colWidths=widths, repeatRows=1)
        table.setStyle(_table_style(len(body)))
        story.append(table)

    story.append(Spacer(1, 6 * mm))

    def page_decor(canvas, doc):
        canvas.saveState()
        watermark = _navy_watermark()
        if watermark is not None:
            data, img_w, img_h = watermark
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
            canvas.drawImage(
                ImageReader(BytesIO(data)),
                (page_w - width) / 2, page_h - 12 * mm - height,
                width=width, height=height, mask="auto")
        text = _fa(f"گزارش‌ساز نت — صفحه {doc.page}")
        canvas.setFont("Vazirmatn", 8)
        canvas.setFillColor(MUTED)
        canvas.drawCentredString(landscape(A4)[0] / 2, 10 * mm, text)
        canvas.restoreState()

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm,
        topMargin=12 * mm, bottomMargin=14 * mm,
        title=result["title"], author="گزارش‌ساز نت")
    doc.build(story, onFirstPage=page_decor, onLaterPages=page_decor)
    return buffer.getvalue()
