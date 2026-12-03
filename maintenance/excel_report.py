"""خروجی Excel گزارش‌ها (راوند ۴۲) — همان spec، فرمت .xlsx.

چرا Excel: وحید گزارش زیر ۳۰ ثانیه می‌خواهد در هر فرمتی که بخواهد
(PDF/Excel/CSV). CSV سریع است ولی اکسل واقعی می‌خواهد: عددها عدد،
سرستون فارسی، ستون‌ها راست‌به‌چپ، فایل .xlsx که مستقیم در اکسل باز
می‌شود. openpyxl در حالت write-only استریم می‌کند (مثل CSV):
ردیف‌ها دسته‌دسته از کرسر باز می‌آیند و همان‌جا نوشته می‌شوند —
حافظه با تعداد ردیف رشد نمی‌کند.

نکته‌های مهم:
- بدون reshape فارسی: در xlsx متن خام می‌رود (اکسل خودش راست‌به‌چپ
  را درست نشان می‌دهد)؛ برخلاف PDF که reshape + bidi لازم دارد.
- عددها عدد می‌مانند (نه رشته با جداکننده هزارگان یا «٪»): اکسل
  بتواند جمع و میانگین بگیرد. None/خالی → سلول خالی.
- سرستون‌ها bold با پس‌زمینه قرمز (همان قرمز PDF)؛ ستون‌ها
  راست‌به‌چپ (sheet_view.rightToLeft) و عرض‌شان از روی نوع ستون.
- استریم: مسیر همگام فقط تا سقف INSTANT_MAX_ROWS ردیف (fetchall،
  مثل PDF فوری) و بالای آن جاب پس‌زمینه در ورکر جدا استریم می‌کند
  (همان RLock که در iter_report_rows_streaming توضیح داده شده).
"""

from datetime import datetime

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from . import report_builder

_HEADER_FILL = PatternFill("solid", fgColor="E10600")
_HEADER_FONT = Font(bold=True, color="FFFFFF")

# عرض ستون از روی نوع آن — ستون متنی بلند عریض‌تر، عددی باریک‌تر.
_KIND_WIDTHS = {"text": 18, "date": 14, "number": 12,
                "percent": 12, "money": 16}
_LONG_TEXT_KEYS = {"description", "faults"}
_LONG_TEXT_WIDTH = 42


def xlsx_filename(spec: dict) -> str:
    """اسم فایل Excel: report-<entity>-<YYYYMMDD-HHMMSS>.xlsx.

    لاتین است (نه فارسی مثل PDF) تا Content-Disposition و IDM با
    اسم فایل مشکلی نداشته باشند؛ entity از فهرست سفید report_builder
    می‌آید، پس در اسم فایل چیزی از ورودی کاربر نیست.
    """
    entity = str(spec.get("entity", "report")).strip() or "report"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"report-{entity}-{stamp}.xlsx"


def _xlsx_value(kind: str, value):
    """مقدار یک سلول برای Excel — عدد، عدد می‌ماند تا اکسل جمع بگیرد."""
    if value in ("", None):
        return None
    if kind in ("money", "number", "percent"):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        return int(number) if number.is_integer() else number
    return str(value)


def _column_width(column: dict) -> int:
    if column["key"] in _LONG_TEXT_KEYS:
        return _LONG_TEXT_WIDTH
    return _KIND_WIDTHS.get(column.get("kind", "text"), 18)


def write_xlsx(spec: dict, total: int, binary_file,
               progress_cb=None, chunk_size: int = 1000,
               use_streaming: bool = True,
               prepared: dict | None = None) -> int:
    """یک گزارش کامل را به‌صورت .xlsx در فایل باینری بنویس (استریم).

    اول سطر سرستون (برچسب‌های فارسی، همان PDF)، بعد ردیف‌ها
    دسته‌دسته. progress_cb بعد از هر دسته با (ردیف‌های نوشته‌شده،
    total) صدا زده می‌شود (ورکر جاب با آن sidecar را به‌روز می‌کند).
    تعداد ردیف‌های نوشته‌شده را برمی‌گرداند.
    """
    info = report_builder.view_info(spec["entity"])
    columns = info["columns"]
    wb = Workbook(write_only=True)
    ws = wb.create_sheet(info["title"])
    ws.sheet_view.rightToLeft = True
    for idx, column in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = (
            _column_width(column))
    header = []
    for column in columns:
        cell = WriteOnlyCell(ws, value=column["label"])
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        header.append(cell)
    ws.append(header)
    written = 0
    # prepared (راوند ۳۸): کوئری هسته آماده از پروسه API — ورکر
    # با آن هیچ‌وقت بهینه‌ساز را صدا نمی‌زند (openai نمی‌بیند).
    if use_streaming:
        chunks = report_builder.iter_report_rows_streaming(
            spec, chunk_size=chunk_size, prepared=prepared)
    else:
        chunks = report_builder.iter_report_rows(
            spec, chunk_size=chunk_size, prepared=prepared)
    for chunk in chunks:
        for row in chunk:
            ws.append([
                _xlsx_value(c["kind"], row.get(c["key"], ""))
                for c in columns
            ])
            written += 1
        if progress_cb is not None:
            progress_cb(written, total)
    wb.save(binary_file)
    return written
