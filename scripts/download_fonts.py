"""فونت وزیرمتن را برای PDF گزارش‌ساز دانلود کن.

اجرا (یک بار):
    python scripts/download_fonts.py

فونت در ریپو نیست (فایل باینری است و روی گیت نمی‌رود)؛ این اسکریپت
دو فایل لازم (Regular و Bold، نسخه v33.003) را از ریلیز رسمی وزیرمتن
در گیت‌هاب می‌گیرد و در data/fonts/ می‌گذارد. بدون این دو فایل،
دانلود PDF با خطای فارسی «فونت پیدا نشد» رد می‌شود.
"""

import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "v33.003"
URL = ("https://github.com/rastikerdar/vazirmatn/releases/download/"
       f"{VERSION}/vazirmatn-{VERSION}.zip")
WANTED = {
    "fonts/ttf/Vazirmatn-Regular.ttf": "Vazirmatn-Regular.ttf",
    "fonts/ttf/Vazirmatn-Bold.ttf": "Vazirmatn-Bold.ttf",
}

ROOT = Path(__file__).resolve().parent.parent
FONTS_DIR = ROOT / "data" / "fonts"


def main() -> int:
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    already = [name for name in WANTED.values() if (FONTS_DIR / name).is_file()]
    if len(already) == len(WANTED):
        print(f"فونت‌ها از قبل در {FONTS_DIR} هستند؛ کاری نیست.")
        return 0
    print(f"دانلود وزیرمتن {VERSION} از گیت‌هاب ...")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "vazirmatn.zip"
            urllib.request.urlretrieve(URL, zip_path)
            with zipfile.ZipFile(zip_path) as archive:
                names = set(archive.namelist())
                for inner, outer in WANTED.items():
                    if inner not in names:
                        print(f"خطا: «{inner}» در فایل زیپ پیدا نشد.")
                        return 1
                    archive.extract(inner, tmp)
                    data = (Path(tmp) / inner).read_bytes()
                    (FONTS_DIR / outer).write_bytes(data)
                    print(f"  {outer}: {len(data) // 1024} KB")
    except Exception as exc:  # noqa: BLE001 — خطا را فارسی و خوانا نشان بده
        print(f"دانلود فونت ناموفق بود: {exc}")
        print("اینترنت را چک کن و دوباره اجرا کن: python scripts/download_fonts.py")
        return 1
    print(f"تمام شد — فونت‌ها در {FONTS_DIR} هستند.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
