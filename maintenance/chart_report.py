"""گزارش نموداری (راوند ۶۸) — نمودار رنگی از داده واقعی، قابل دانلود.

وحید: «قابلیت دانلود گزارش های نمودار های مختلف هم بهش اضافه کن بر اساس
داده ها و خواسته ی کاربر اون گزارش نموداری ساخته بشه رنگی و خوشگل و
دانلود بشه».

مدل فقط spec می‌دهد (نوع نمودار، نما، بُعد گروه‌بندی، سنجه، فیلتر)؛
تجمیع سمت سرور روی همان پنج نمای سفید گزارش‌ساز انجام می‌شود
(report_builder.VIEWS) — هیچ SQL آزادی از مدل نمی‌آید: نام نما/بُعد/
سنجه فقط از فهرست سفید و مقدار فیلترها پارامتری‌اند.

رندر با Pillow است (matplotlib در محیط وحید نیست و وابستگی تازه هم
لازم نیست؛ Pillow همراه reportlab می‌آید) با فونت وزیرمتن و شکل‌دهی
فارسی (arabic-reshaper + bidi، مثل pdf_report). خروجی PNG برای نمایش
در چت و دانلود، و PDF تک‌صفحه‌ای (نمودار + عنوان + تاریخ + فیلترها).
نمودار کوچک و فوری است (یک کوئری تجمیعی)؛ جاب پس‌زمینه لازم ندارد.
"""

import math
from io import BytesIO
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display

from . import db, report_builder
from .dates import today_shamsi

ERROR_PREFIX = "«نمودار» خطا:"

CHART_TYPES = {
    "bar": "میله‌ای",
    "line": "خطی",
    "donut": "دونات",
    "pie": "دایره‌ای",
    "stacked_bar": "میله‌ای انباشته",
}

MAX_CATEGORIES = 12
MAX_SERIES = 6
MAX_MONTHS = 24

_FONTS_DIR = Path(__file__).resolve().parent.parent / "data" / "fonts"

# پالت رنگی اپ: سرمه‌ای/آبی/آسمانی + رنگ‌های متمایز برای دسته‌ها.
PALETTE = [
    (56, 189, 248),    # sky
    (37, 99, 235),     # blue
    (45, 212, 191),    # teal
    (74, 222, 128),    # green
    (251, 191, 36),    # amber
    (244, 114, 182),   # pink
    (167, 139, 250),   # violet
    (251, 146, 60),    # orange
    (34, 211, 238),    # cyan
    (248, 113, 113),   # red
    (163, 230, 53),    # lime
    (96, 165, 250),    # light blue
]
_BG_TOP = (10, 22, 40)      # #0a1628 سرمه‌ای اپ
_BG_BOTTOM = (16, 42, 84)
_CARD = (255, 255, 255, 14)
_TEXT = (241, 245, 249)
_MUTED = (148, 163, 184)
_GRID = (255, 255, 255, 28)


class ChartError(ValueError):
    """خطای نمودار — پیامش فارسی است و مستقیم به کاربر نشان داده می‌شود."""


# --- spec: اعتبارسنجی با فهرست سفید ---

def _view(entity: str) -> dict:
    try:
        return report_builder.VIEWS[(entity or "").strip()]
    except KeyError:
        names = "، ".join(f"{k} ({v['title']})"
                          for k, v in report_builder.VIEWS.items())
        raise ChartError(f"نمای «{entity}» را نمی‌شناسم. نماها: {names}")


def _columns(view: dict) -> dict:
    return {c["key"]: c for c in view["columns"]}


def _date_column(view: dict) -> str | None:
    for c in view["columns"]:
        if c["kind"] == "date":
            return c["key"]
    return None


def _check_dimension(view: dict, dimension: str, what: str = "بُعد") -> str:
    """بُعد گروه‌بندی: ستون متنی/تاریخی نما یا «month» (ماه تاریخ نما)."""
    dimension = (dimension or "").strip()
    if dimension == "month":
        if _date_column(view) is None:
            raise ChartError(f"نمای «{view['title']}» تاریخ ندارد؛ "
                             "گروه‌بندی ماهانه نمی‌شود.")
        return dimension
    column = _columns(view).get(dimension)
    if column is None or column["kind"] not in ("text", "date"):
        options = [c["key"] for c in view["columns"]
                   if c["kind"] in ("text", "date")]
        if _date_column(view):
            options.append("month")
        raise ChartError(
            f"{what} «{dimension}» در نمای «{view['title']}» نیست. "
            f"{what}های مجاز: {'، '.join(options)}")
    return dimension


def _check_measure(view: dict, measure: str) -> tuple[str, str | None]:
    """سنجه: count یا sum:<ستون عددی> یا avg:<ستون عددی>."""
    measure = (measure or "count").strip()
    if measure == "count":
        return "count", None
    func, _, field = measure.partition(":")
    column = _columns(view).get(field.strip())
    if func not in ("sum", "avg") or column is None \
            or column["kind"] not in ("number", "money", "percent"):
        options = ["count"] + [
            f"{f}:{c['key']}" for c in view["columns"]
            if c["kind"] in ("number", "money", "percent")
            for f in ("sum", "avg")]
        raise ChartError(
            f"سنجه «{measure}» در نمای «{view['title']}» نیست. "
            f"سنجه‌های مجاز: {'، '.join(options)}")
    return func, field.strip()


def normalize_chart_spec(raw: dict | None) -> dict:
    """ورودی خام ابزار/API را اعتبارسنجی و یکنواخت کن.

    برمی‌گرداند: {chart_type, entity, dimension, measure, series,
                  filters, title}
    فیلترها با همان اعتبارسنجی گزارش‌ساز چک می‌شوند (AND، پارامتری).
    """
    raw = raw or {}
    chart_type = str(raw.get("chart_type") or "bar").strip()
    if chart_type not in CHART_TYPES:
        raise ChartError(
            f"نوع نمودار «{chart_type}» را نمی‌شناسم. نوع‌ها: "
            f"{'، '.join(CHART_TYPES)}")
    entity = str(raw.get("entity") or "").strip()
    view = _view(entity)
    dimension = _check_dimension(view, str(raw.get("dimension") or ""))
    func, field = _check_measure(view, str(raw.get("measure") or "count"))
    measure = "count" if func == "count" else f"{func}:{field}"
    series = str(raw.get("series") or "").strip() or None
    if chart_type == "stacked_bar" and not series:
        raise ChartError("نمودار انباشته به بُعد دوم (series) نیاز دارد؛ "
                         "مثلا dimension=month و series=status.")
    if series:
        series = _check_dimension(view, series, "بُعد دوم")
        if series == dimension:
            raise ChartError("بُعد دوم نباید همان بُعد اول باشد.")
    # فیلترها: همان قانون گزارش‌ساز (فیلد/عملگر سفید + مقدار پارامتری).
    try:
        report_spec = report_builder.normalize_spec(
            {"entity": entity, "filters": raw.get("filters") or []})
    except report_builder.ReportError as exc:
        raise ChartError(str(exc))
    title = str(raw.get("title") or "").strip() or _default_title(
        view, dimension, func, field)
    return {
        "chart_type": chart_type,
        "entity": entity,
        "dimension": dimension,
        "measure": measure,
        "series": series,
        "filters": report_spec["filters"],
        "title": title,
    }


def _dimension_label(view: dict, dimension: str) -> str:
    if dimension == "month":
        return "ماه"
    return _columns(view)[dimension]["label"]


def _measure_label(view: dict, func: str, field: str | None) -> str:
    if func == "count":
        return "تعداد"
    label = _columns(view)[field]["label"]
    return f"{'مجموع' if func == 'sum' else 'میانگین'} {label}"


def _default_title(view: dict, dimension: str, func: str,
                   field: str | None) -> str:
    return (f"{_measure_label(view, func, field)} {view['title']} "
            f"به تفکیک {_dimension_label(view, dimension)}")


# --- تجمیع سمت سرور ---

def _dimension_expr(view: dict, dimension: str) -> str:
    if dimension == "month":
        return f"substr(\"{_date_column(view)}\", 1, 7)"
    return f"\"{dimension}\""


def aggregate(spec: dict) -> dict:
    """تجمیع واقعی از دیتابیس: {labels, series:[{name, values}], total}.

    دسته‌ها بر اساس مقدار نزولی و سقف MAX_CATEGORIES؛ باقی در «سایر»
    جمع می‌شود (برای میانگین فقط برترین‌ها می‌مانند). بُعد ماه زمانی
    مرتب است و «سایر» ندارد. مقدار خالی بُعد «نامشخص» می‌شود.
    """
    spec = normalize_chart_spec(spec)
    view = _view(spec["entity"])
    func, field = _check_measure(view, spec["measure"])
    agg = "COUNT(*)" if func == "count" else \
        f"{'SUM' if func == 'sum' else 'AVG'}(COALESCE(\"{field}\", 0))"
    dim_expr = _dimension_expr(view, spec["dimension"])
    series_expr = (_dimension_expr(view, spec["series"])
                   if spec["series"] else None)
    where_sql, params = report_builder._where_sql(
        {"filters": spec["filters"]})
    select_series = f", {series_expr} AS series" if series_expr else ""
    group_series = ", series" if series_expr else ""
    sql = (f"SELECT {dim_expr} AS dim{select_series}, {agg} AS value "
           f"FROM ({view['sql']}) {where_sql} "
           f"GROUP BY dim{group_series}")
    with db.connect() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    if not rows:
        raise ChartError("برای این نمودار داده‌ای پیدا نشد؛ "
                         "فیلترها را کمتر کن یا بُعد دیگری بگو.")

    def clean(value) -> str:
        text = str(value or "").strip()
        return text if text else "نامشخص"

    # جمع هر دسته (برای مرتب‌سازی و برش) و هر سری.
    by_dim: dict[str, dict[str, float]] = {}
    series_totals: dict[str, float] = {}
    for row in rows:
        dim = clean(row[0])
        if series_expr:
            name, value = clean(row[1]), float(row[2] or 0)
        else:
            name, value = spec["title"], float(row[1] or 0)
        by_dim.setdefault(dim, {})[name] = \
            by_dim.setdefault(dim, {}).get(name, 0.0) + value
        series_totals[name] = series_totals.get(name, 0.0) + value

    if spec["dimension"] == "month":
        labels = sorted(by_dim)[-MAX_MONTHS:]
    else:
        ranked = sorted(by_dim,
                        key=lambda d: -sum(by_dim[d].values()))
        labels = ranked[:MAX_CATEGORIES]
        rest = ranked[MAX_CATEGORIES:]
        if rest and func != "avg":
            other: dict[str, float] = {}
            for dim in rest:
                for name, value in by_dim[dim].items():
                    other[name] = other.get(name, 0.0) + value
            by_dim["سایر"] = other
            labels = labels[:MAX_CATEGORIES - 1] + ["سایر"] \
                if len(labels) >= MAX_CATEGORIES else labels + ["سایر"]

    series_names = sorted(series_totals, key=lambda n: -series_totals[n])
    if len(series_names) > MAX_SERIES and func != "avg":
        keep, fold = series_names[:MAX_SERIES - 1], series_names[MAX_SERIES - 1:]
        for dim in by_dim:
            folded = sum(by_dim[dim].pop(name, 0.0) for name in fold)
            if folded:
                by_dim[dim]["سایر"] = by_dim[dim].get("سایر", 0.0) + folded
        series_names = keep + ["سایر"]
    else:
        series_names = series_names[:MAX_SERIES]

    series = [{
        "name": name,
        "values": [round(by_dim[dim].get(name, 0.0), 2) for dim in labels],
    } for name in series_names]
    total = round(sum(sum(s["values"]) for s in series), 2)
    return {
        "spec": spec,
        "labels": labels,
        "series": series,
        "total": total,
        "dimension_label": _dimension_label(view, spec["dimension"]),
        "measure_label": _measure_label(view, func, field),
        "filters_text": report_builder.filters_summary(
            {"entity": spec["entity"], "filters": spec["filters"],
             "sort_by": None, "sort_dir": "asc"}),
    }


def format_chart_summary(data: dict) -> str:
    """یک خط چت: عنوان + تعداد دسته + جمع — عددها از تجمیع واقعی‌اند."""
    spec = data["spec"]
    return (f"نمودار {CHART_TYPES[spec['chart_type']]} «{spec['title']}» — "
            f"{len(data['labels'])} دسته، جمع "
            f"{_format_number(data['total'])}")


def _format_number(value: float) -> str:
    if abs(value) >= 1_000_000_000:
        return f"{value / 1_000_000_000:.2f}B".rstrip("0").rstrip(".")
    if abs(value) >= 1_000_000:
        return f"{value / 1_000_000:.2f}M".rstrip("0").rstrip(".")
    if abs(value) >= 10_000:
        return f"{value:,.0f}"
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.1f}"


# --- رندر PNG با Pillow ---

def _fa(text: object) -> str:
    """متن فارسی برای Pillow: اگر libraqm باشد خودش شکل‌دهی و RTL را
    انجام می‌دهد و متن خام درست است (reshaper دوباره برعکسش می‌کند —
    در دموی اول همین شد)؛ بدون raqm با reshaper+bidi شکل می‌دهیم."""
    from PIL import features
    if features.check("raqm"):
        return str(text)
    return get_display(arabic_reshaper.reshape(str(text)))


def _font(size: int, bold: bool = False):
    from PIL import ImageFont
    name = "Vazirmatn-Bold.ttf" if bold else "Vazirmatn-Regular.ttf"
    path = _FONTS_DIR / name
    if not path.is_file():
        raise ChartError(
            f"فونت وزیرمتن پیدا نشد ({name} در {_FONTS_DIR}). "
            "اول این را اجرا کن: python scripts/download_fonts.py")
    return ImageFont.truetype(str(path), size)


def _lerp(a: tuple, b: tuple, t: float) -> tuple:
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _canvas(width: int = 1600, height: int = 1000):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (width, height), _BG_TOP)
    draw = ImageDraw.Draw(img, "RGBA")
    for y in range(height):
        draw.line([(0, y), (width, y)],
                  fill=_lerp(_BG_TOP, _BG_BOTTOM, y / height))
    # هاله‌های رنگی ملایم گوشه‌ها — حس شیشه‌ای اپ.
    for cx, cy, r, color in ((150, 80, 420, (37, 99, 235, 46)),
                             (1500, 920, 460, (56, 189, 248, 36)),
                             (1450, 60, 300, (167, 139, 250, 30))):
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
    draw.rounded_rectangle([48, 48, width - 48, height - 48], radius=36,
                           fill=_CARD, outline=(255, 255, 255, 42), width=2)
    return img, draw


def _header(draw, data: dict, width: int) -> int:
    """عنوان راست‌چین + زیرنویس (فیلتر/تاریخ)؛ y شروع بدنه را بده."""
    spec = data["spec"]
    draw.text((width - 96, 84), _fa(spec["title"]),
              font=_font(46, bold=True), fill=_TEXT, anchor="ra")
    subtitle = (f"{data['filters_text']} • {today_shamsi()}"
                if data["filters_text"] != "بدون فیلتر"
                else today_shamsi())
    draw.text((width - 96, 148), _fa(subtitle),
              font=_font(26), fill=_MUTED, anchor="ra")
    # خط تأکید رنگی زیر عنوان.
    for i, color in enumerate(PALETTE[:6]):
        x = width - 96 - (i + 1) * 56
        draw.rounded_rectangle([x, 196, x + 48, 206], radius=5, fill=color)
    return 240


def _legend(draw, names: list[str], width: int, y: int = 884) -> None:
    """راهنمای سری‌ها — راست‌به‌چپ، وسط‌چین."""
    if len(names) <= 1:
        return
    font = _font(25)
    widths = [draw.textlength(_fa(n), font=font) + 52 for n in names]
    x = (width + sum(widths)) / 2
    for i, name in enumerate(names):
        x -= widths[i]
        draw.rounded_rectangle([x + widths[i] - 30, y + 4,
                                x + widths[i] - 2, y + 32],
                               radius=8, fill=PALETTE[i % len(PALETTE)])
        draw.text((x + widths[i] - 42, y), _fa(name), font=font,
                  fill=_TEXT, anchor="ra")


def _nice_max(value: float) -> float:
    if value <= 0:
        return 1.0
    power = 10 ** math.floor(math.log10(value))
    for step in (1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if value <= step * power:
            return step * power
    return 10 * power


def _draw_bar(draw, data: dict, top: int, width: int, height: int) -> None:
    """میله افقی — برچسب فارسی سمت راست، مقدار انتهای میله."""
    labels, values = data["labels"], data["series"][0]["values"]
    label_w, value_w = 330, 170
    x0, x1 = 96 + value_w, width - 96 - label_w
    area_h = height - top - 110
    slot = area_h / max(len(labels), 1)
    bar_h = min(slot * 0.62, 64)
    vmax = _nice_max(max(values) if values else 1)
    for i in range(5):
        gx = x0 + (x1 - x0) * i / 4
        draw.line([(gx, top), (gx, top + area_h)], fill=_GRID, width=1)
        draw.text((gx, top + area_h + 14),
                  _format_number(vmax * i / 4), font=_font(22),
                  fill=_MUTED, anchor="ma")
    for i, (label, value) in enumerate(zip(labels, values)):
        cy = top + slot * i + slot / 2
        color = PALETTE[i % len(PALETTE)]
        draw.text((width - 96, cy), _fa(label), font=_font(28),
                  fill=_TEXT, anchor="rm")
        bar_len = (x1 - x0) * (value / vmax if vmax else 0)
        draw.rounded_rectangle([x1 - bar_len, cy - bar_h / 2, x1,
                                cy + bar_h / 2], radius=int(bar_h / 2),
                               fill=color)
        draw.text((x1 - bar_len - 16, cy), _format_number(value),
                  font=_font(27, bold=True), fill=color, anchor="rm")


def _axes(draw, top: int, width: int, height: int, vmax: float):
    """محور عمودی + خطوط راهنما؛ (x0, x1, y0, y1) ناحیه رسم را بده."""
    x0, x1 = 190, width - 96
    y0, y1 = top + 30, height - 190
    for i in range(6):
        gy = y1 - (y1 - y0) * i / 5
        draw.line([(x0, gy), (x1, gy)], fill=_GRID, width=1)
        draw.text((x0 - 16, gy), _format_number(vmax * i / 5),
                  font=_font(22), fill=_MUTED, anchor="rm")
    draw.line([(x0, y1), (x1, y1)], fill=(255, 255, 255, 90), width=2)
    return x0, x1, y0, y1


def _x_labels(draw, labels: list[str], centers: list[float], y: int) -> None:
    font = _font(23)
    for label, cx in zip(labels, centers):
        text = _fa(label)
        if draw.textlength(text, font=font) > 150:
            text = _fa(str(label)[:14] + "…")
        draw.text((cx, y), text, font=font, fill=_TEXT, anchor="ma")


def _draw_line(draw, data: dict, top: int, width: int, height: int) -> None:
    labels = data["labels"]
    all_values = [v for s in data["series"] for v in s["values"]]
    vmax = _nice_max(max(all_values) if all_values else 1)
    x0, x1, y0, y1 = _axes(draw, top, width, height, vmax)
    n = max(len(labels), 1)
    centers = [x0 + (x1 - x0) * (i + 0.5) / n for i in range(n)]
    for si, series in enumerate(data["series"]):
        color = PALETTE[si % len(PALETTE)]
        points = [(centers[i], y1 - (y1 - y0) * (v / vmax if vmax else 0))
                  for i, v in enumerate(series["values"])]
        if len(points) > 1:
            draw.line(points, fill=color, width=6, joint="curve")
        for (px, py), value in zip(points, series["values"]):
            draw.ellipse([px - 9, py - 9, px + 9, py + 9], fill=color,
                         outline=(255, 255, 255), width=3)
            draw.text((px, py - 20), _format_number(value),
                      font=_font(23, bold=True), fill=color, anchor="mb")
    _x_labels(draw, labels, centers, y1 + 16)
    _legend(draw, [s["name"] for s in data["series"]], width)


def _draw_stacked(draw, data: dict, top: int, width: int,
                  height: int) -> None:
    labels = data["labels"]
    totals = [sum(s["values"][i] for s in data["series"])
              for i in range(len(labels))]
    vmax = _nice_max(max(totals) if totals else 1)
    x0, x1, y0, y1 = _axes(draw, top, width, height, vmax)
    n = max(len(labels), 1)
    slot = (x1 - x0) / n
    bar_w = min(slot * 0.58, 110)
    centers = []
    for i, label in enumerate(labels):
        cx = x0 + slot * (i + 0.5)
        centers.append(cx)
        y = y1
        for si, series in enumerate(data["series"]):
            value = series["values"][i]
            h = (y1 - y0) * (value / vmax if vmax else 0)
            if h > 0:
                draw.rounded_rectangle(
                    [cx - bar_w / 2, y - h, cx + bar_w / 2, y],
                    radius=10, fill=PALETTE[si % len(PALETTE)])
            y -= h
        draw.text((cx, y - 14), _format_number(totals[i]),
                  font=_font(25, bold=True), fill=_TEXT, anchor="mb")
    _x_labels(draw, labels, centers, y1 + 16)
    _legend(draw, [s["name"] for s in data["series"]], width)


def _draw_donut(draw, data: dict, top: int, width: int, height: int,
                hole: bool) -> None:
    labels, values = data["labels"], data["series"][0]["values"]
    total = sum(values) or 1
    cx, cy, r = 520, (top + height) / 2 + 10, 300
    start = -90.0
    for i, value in enumerate(values):
        sweep = 360.0 * value / total
        if sweep > 0:
            draw.pieslice([cx - r, cy - r, cx + r, cy + r],
                          start=start, end=start + sweep,
                          fill=PALETTE[i % len(PALETTE)])
        start += sweep
    if hole:
        draw.ellipse([cx - 168, cy - 168, cx + 168, cy + 168],
                     fill=_lerp(_BG_TOP, _BG_BOTTOM, 0.45))
        draw.text((cx, cy - 34), _format_number(total),
                  font=_font(58, bold=True), fill=_TEXT, anchor="ma")
        draw.text((cx, cy + 42), _fa(data["measure_label"]),
                  font=_font(27), fill=_MUTED, anchor="ma")
    # راهنما سمت راست: رنگ + نام + مقدار + درصد.
    lx, ly = width - 96, top + 30
    row_h = min(58, (height - top - 140) / max(len(labels), 1))
    for i, (label, value) in enumerate(zip(labels, values)):
        y = ly + i * row_h
        draw.rounded_rectangle([lx - 30, y + 4, lx - 2, y + 32], radius=8,
                               fill=PALETTE[i % len(PALETTE)])
        draw.text((lx - 46, y), _fa(label), font=_font(28), fill=_TEXT,
                  anchor="ra")
        pct = 100.0 * value / total
        draw.text((lx - 430, y), f"{_format_number(value)}  ({pct:.1f}%)",
                  font=_font(26, bold=True),
                  fill=PALETTE[i % len(PALETTE)], anchor="ra")


def render_png(spec: dict, data: dict | None = None) -> bytes:
    """نمودار را PNG رنگی کن (۱۶۰۰×۱۰۰۰)؛ داده نبود خودش تجمیع می‌کند."""
    data = data or aggregate(spec)
    width, height = 1600, 1000
    img, draw = _canvas(width, height)
    top = _header(draw, data, width)
    chart_type = data["spec"]["chart_type"]
    if chart_type == "bar":
        _draw_bar(draw, data, top, width, height)
    elif chart_type == "line":
        _draw_line(draw, data, top, width, height)
    elif chart_type == "stacked_bar":
        _draw_stacked(draw, data, top, width, height)
    elif chart_type == "donut":
        _draw_donut(draw, data, top, width, height, hole=True)
    else:  # pie
        _draw_donut(draw, data, top, width, height, hole=False)
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def make_chart_pdf(spec: dict, data: dict | None = None) -> bytes:
    """PDF تک‌صفحه‌ای: نمودار + عنوان + تاریخ + خلاصه فیلترها."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    from . import pdf_report

    data = data or aggregate(spec)
    png = render_png(spec, data)
    page_w, page_h = landscape(A4)
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=landscape(A4))
    canvas.setFillColorRGB(_BG_TOP[0] / 255, _BG_TOP[1] / 255,
                           _BG_TOP[2] / 255)
    canvas.rect(0, 0, page_w, page_h, stroke=0, fill=1)
    margin = 36
    img_w = page_w - 2 * margin
    img_h = img_w * 1000 / 1600
    canvas.drawImage(ImageReader(BytesIO(png)), margin,
                     page_h - margin - img_h, width=img_w, height=img_h,
                     mask="auto")
    pdf_report._register_fonts()
    canvas.setFillColorRGB(0.58, 0.64, 0.72)
    canvas.setFont("Vazirmatn", 11)
    footer = (f"{data['spec']['title']} • {data['filters_text']} • "
              f"{today_shamsi()}")
    canvas.drawRightString(page_w - margin, margin - 14,
                           pdf_report._reshape_display(footer))
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()
