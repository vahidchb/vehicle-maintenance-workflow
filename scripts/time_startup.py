"""زمان‌سنجی استارت بک‌اند (تشخیصی — بدون تغییر رفتار).

اجرا (در پوشه پروژه، با venv فعال):
    python scripts/time_startup.py
    python scripts/time_startup.py --db /tmp/demo-med.db
    python scripts/time_startup.py --db data/maintenance.db --port 8001

بک‌اند را مثل کاربر واقعی با uvicorn بالا می‌آورد و زمان «از اجرای
پروسه تا Application startup complete» را چاپ می‌کند؛ خط‌های
[vehicle.queries] موقع استارت را هم نشان می‌دهد تا معلوم شود کدام
کوئری استارت را کند کرده. بعد از اندازه‌گیری، سرور را می‌کشد.

راوند ۳۹: استارت روی دیتابیس واقعی ~۱۰ ثانیه بود — دو اسکن کامل
(list_vehicles روی ۵۰۰ هزار تجهیز + latest_readiness_by_plate با
GROUP BY روی ۶٫۲۵ میلیون ارزیابی) که فقط برای چک «دیتابیس خالی
است؟» در seed_demo_data اجرا می‌شدند.
"""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None,
                    help="مسیر فایل دیتابیس (پیش‌فرض: همان data/maintenance.db)")
    ap.add_argument("--port", type=int, default=8001)
    args = ap.parse_args()

    env = dict(os.environ)
    if args.db:
        env["VEHICLE_DB_PATH"] = args.db
    db_path = args.db or str(PROJECT_ROOT / "data" / "maintenance.db")
    print(f"DB: {db_path}")
    print(f"port: {args.port}")

    t0 = time.time()
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "api:app", "--port", str(args.port)],
        cwd=str(PROJECT_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1,
    )
    started_at = None
    query_lines = []
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip("\n")
            if "[vehicle.queries]" in line:
                query_lines.append(line)
            if "Application startup complete" in line:
                started_at = time.time() - t0
                break
            if time.time() - t0 > 120:
                print("TIMEOUT: استارت در ۱۲۰ ثانیه تمام نشد")
                return 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)

    if started_at is None:
        print("«Application startup complete» دیده نشد — خروجی سرور:")
        for line in query_lines:
            print("  " + line)
        return 1

    print(f"استارت بک‌اند: {started_at:.2f}s")
    for line in query_lines:
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
