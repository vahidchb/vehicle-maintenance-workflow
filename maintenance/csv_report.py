"""خروجی CSV گزارش‌ها (راوند ۳۷) — مسیر سریع برای گزارش‌های بزرگ.

چرا CSV: رندر PDF حتی بعد از بهینه‌سازی راند ۳۶ حدود ۱٫۳ میلی‌ثانیه
در ردیف می‌خواهد (۵۰۰ هزار ردیف ≈ ۱۱ دقیقه)؛ CSV فقط متن می‌نویسد
(~۰٫۰۱ میلی‌ثانیه/ردیف) — همان گزارش ۵۰۰ هزار ردیفی در چند ثانیه
آماده است. PDF سر جایش می‌ماند (وحید: «فایل پی دی اف فعلا میخواما»)؛
CSV فقط یک فرمت اضافه برای همان spec است، نه جایگزین.

نکته‌های مهم:
- BOM اول فایل (utf-8-sig): بدون آن، اکسل متن فارسی را خراب
  (mojibake) نشان می‌دهد. با BOM، اکسل UTF-8 را می‌فهمد. تست
  سه بایت اول (EF BB BF) را پین می‌کند.
- بدون reshape فارسی: در CSV متن خام می‌رود (اکسل خودش راست‌به‌چپ
  را درست نشان می‌دهد)؛ برخلاف PDF که reshape + bidi لازم دارد.
- عددها عدد می‌مانند (نه رشته با جداکننده هزارگان یا «٪»): اکسل
  بتواند جمع و میانگین بگیرد. None/خالی → سلول خالی.
- استریم: ردیف‌ها دسته‌دسته از کرسر باز می‌آیند
  (report_builder.iter_report_rows_streaming) و همان‌جا نوشته
  می‌شوند — هیچ‌وقت همه ردیف‌ها در حافظه نیستند. مسیر همگام فقط
  تا سقف INSTANT_MAX_ROWS ردیف (fetchall، مثل PDF فوری) و بالای آن
  جاب پس‌زمینه در ورکر جدا استریم می‌کند (همان RLock که در
  iter_report_rows_streaming توضیح داده شده).
"""

import csv
import io
from datetime import datetime

from . import report_builder

# سه بایت BOM برای UTF-8 — اکسل با دیدنش فایل را UTF-8 می‌خواند.
BOM = b"\xef\xbb\xbf"


def csv_filename(spec: dict) -> str:
    """اسم فایل CSV: report-<entity>-<YYYYMMDD-HHMMSS>.csv.

    لاتین است (نه فارسی مثل PDF) تا Content-Disposition و IDM با
    اسم فایل مشکلی نداشته باشند؛ entity از فهرست سفید report_builder
    می‌آید، پس در اسم فایل چیزی از ورودی کاربر نیست.
    """
    entity = str(spec.get("entity", "report")).strip() or "report"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"report-{entity}-{stamp}.csv"


def _csv_value(kind: str, value):
    """مقدار یک سلول برای CSV — عدد، عدد می‌ماند تا اکسل جمع بگیرد."""
    if value in ("", None):
        return ""
    if kind in ("money", "number", "percent"):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        return int(number) if number.is_integer() else number
    return str(value)


def write_csv(spec: dict, total: int, binary_file,
              progress_cb=None, chunk_size: int = 1000,
              use_streaming: bool = True, prepared: dict | None = None) -> int:
    """یک گزارش کامل را به‌صورت CSV در فایل باینری بنویس (استریم).

    اول BOM، بعد سطر سرستون (برچسب‌های فارسی، همان PDF)، بعد
    ردیف‌ها دسته‌دسته. progress_cb بعد از هر دسته با
    (ردیف‌های نوشته‌شده، total) صدا زده می‌شود (ورکر جاب با آن
    sidecar را به‌روز می‌کند). تعداد ردیف‌های نوشته‌شده را برمی‌گرداند.
    """
    columns = report_builder.view_info(spec["entity"])["columns"]
    text_file = io.TextIOWrapper(binary_file, encoding="utf-8",
                                 newline="")
    try:
        text_file.write("\ufeff")  # BOM — اکسل UTF-8 را بفهمد
        writer = csv.writer(text_file)
        writer.writerow([c["label"] for c in columns])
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
                writer.writerow([
                    _csv_value(c["kind"], row.get(c["key"], ""))
                    for c in columns
                ])
                written += 1
            if progress_cb is not None:
                progress_cb(written, total)
        text_file.flush()
        return written
    finally:
        # wrapper را جدا کن تا بستنش فایل خام را نبندد — بستن فایل
        # با صدا زننده است (ورکر بعد از os.replace؛ مسیر همگام بعد
        # از خواندن BytesIO).
        try:
            text_file.detach()
        except Exception:
            pass
