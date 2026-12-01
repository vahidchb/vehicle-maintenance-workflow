"""خروجی PDF گزارش‌ساز — فارسی، راست‌به‌چپ، با فونت وزیرمتن.

متن فارسی در PDF به «شکل‌دهی» نیاز دارد: حروف به‌هم‌چسبیده با
arabic-reshaper شکل می‌گیرند و با python-bidi به ترتیب دیداری
(راست‌به‌چپ) درمی‌آیند، وگرنه حروف جدا جدا و برعکس چاپ می‌شوند.
فونت وزیرمتن (Regular + Bold) در ریپو نیست (فایل باینری است و روی
گیت نمی‌رود)؛ یک بار با `python scripts/download_fonts.py` دانلود
می‌شود و در data/fonts/ می‌نشیند. اگر فونت نباشد، خطای فارسی واضح
برمی‌گردد تا PDF خراب ساخته نشود.
"""

from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

from .dates import today_shamsi

# ریشه پروژه = پوشه والد maintenance؛ فونت‌ها در data/fonts/ هستند.
_FONTS_DIR = Path(__file__).resolve().parent.parent / "data" / "fonts"
_REGULAR = "Vazirmatn-Regular.ttf"
_BOLD = "Vazirmatn-Bold.ttf"

RED = colors.HexColor("#e10600")
DARK = colors.HexColor("#1a1a1e")
LIGHT_ROW = colors.HexColor("#f4f4f6")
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
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), RED),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_ROW]),
            ("GRID", (0, 0), (-1, -1), 0.5, GRID),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(table)

    story.append(Spacer(1, 6 * mm))

    def footer(canvas, doc):
        canvas.saveState()
        text = _fa(f"گزارش‌ساز نت — صفحه {doc.page}")
        canvas.setFont("Vazirmatn", 8)
        canvas.setFillColor(MUTED)
        canvas.drawCentredString(landscape(A4)[0] / 2, 10 * mm, text)
        canvas.restoreState()

    from io import BytesIO
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm,
        topMargin=12 * mm, bottomMargin=14 * mm,
        title=result["title"], author="گزارش‌ساز نت")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
