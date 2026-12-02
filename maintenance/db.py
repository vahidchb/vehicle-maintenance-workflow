"""اتصال و ساختار دیتابیس SQLite — فقط همین فایل با فایل .db حرف می‌زند.

دیتابیس یک فایل ساده است:
    data/maintenance.db

با کتابخانه استاندارد پایتون (sqlite3) کار می‌کنیم؛
هیچ پکیج جدیدی لازم نیست و requirements.txt عوض نمی‌شود.

چند نکته مهم:
1) هر عملیات، اتصال «تازه» خودش را باز می‌کند و بعد می‌بندد؛
   پس اگر FastAPI چند نخ (thread) داشته باشد، خطای
   «SQLite objects created in a thread» پیش نمی‌آید.
2) همه عملیات زیر یک قفل (lock) انجام می‌شوند تا دو عملیات
   هم‌زمان با هم قاطی نشوند (مثلا دو شماره رهگیری تکراری نسازند).
3) روی هر اتصال، `PRAGMA foreign_keys = ON` اجرا می‌شود تا
   کلیدهای خارجی واقعا اعمال شوند (پیش‌فرض SQLite خاموش است).
4) موقع اولین اتصال به یک فایل، تابع migrate() اجرا می‌شود:
   اگر دیتابیس قدیمی باشد (قبل از ایندکس‌ها و ستون extra_data)،
   ستون‌ها و ایندکس‌ها را اضافه می‌کند بدون اینکه داده‌ها پاک شوند.
   فقط قید FOREIGN KEY به دیتابیس قدیمی اضافه نمی‌شود (SQLite با
   ALTER TABLE نمی‌تواند قید اضافه کند)؛ برای اسکیمای کامل، فایل
   data/maintenance.db را پاک کن و برنامه را دوباره اجرا کن
   (داده نمایشی دوباره seed می‌شود).
"""
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from . import query_log

# ریشه پروژه = پوشه‌ای که maintenance/ داخل آن است.
# با pathlib حساب می‌کنیم تا روی ویندوز هم درست کار کند.
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# مسیر پیش‌فرض فایل دیتابیس.
# با متغیر محیطی VEHICLE_DB_PATH می‌شود عوضش کرد (تست‌ها همین کار را می‌کنند).
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "maintenance.db"

# ساختار جدول‌ها — یک جدول برای هر ماژول.
# شماره رهگیری (EQ-001 و...) کلید اصلی هر جدول است؛
# برای تجهیز، پلاک هم یکتا (UNIQUE) است چون جستجو با پلاک انجام می‌شود.
#
# رابطه‌ها (کلید خارجی): هر جدول به جدول «قبل از خودش» در workflow
# وصل است؛ مثلا خرابی بدون ارزیابی نمی‌تواند وجود داشته باشد.
# دو ستون «عمدا» کلید خارجی ندارند:
# - fault_id در repair_requests و pending_confirmations: ممکن است خالی ('')
#   باشد، چون درخواست می‌تواند بدون خرابی هم باشد.
# - plate در همه جدول‌ها: برای جستجو کنار رکورد نگه داشته شده
#   (denormalized) و مرجع سفت و سخت نیست.
#
# extra_data: دیتای اضافی‌ای که کاربر موقع ثبت گفته ولی فیلد مشخصی
# ندارد (مثلا «سطح روغن کم بود»)، به‌صورت JSON اینجا می‌رود؛
# ستون‌های ثابت برای گزارش سریع و ایندکس‌دار می‌مانند.
#
# session_memory: حافظه هر جلسه چت — دو لایه (session_memory.py):
# summary = خلاصه غلتان همه حرف‌های قبل از چند پیام آخر،
# recent_messages = چند پیام آخر، عیناً به‌صورت JSON،
# active_plate = پلاک خودرویی که سشن با آن کار می‌کند (برای انتخاب
# پویای ابزار؛ اگر خالی باشد یعنی هنوز خودروی فعالی نیست).
# جدول با اولین اتصال ساخته می‌شود؛ ستون active_plate روی دیتابیس
# قدیمی با migrate() اضافه می‌شود.
SCHEMA = """
CREATE TABLE IF NOT EXISTS equipment (
    tracking TEXT PRIMARY KEY,
    plate TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    unit_code TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL DEFAULT '',
    extra_data TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS inspections (
    tracking TEXT PRIMARY KEY,
    plate TEXT NOT NULL,
    subsystem TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    extra_data TEXT NOT NULL DEFAULT '{}'
);
-- evaluations: راوند ۱۶ — بازدید جدا حذف شد؛ ارزیابی مستقیم بعد از
-- تجهیز می‌آید و زیرمجموعه/توضیح را خودش دارد. inspection_id دیگر
-- لازم نیست (NULL یعنی بدون بازدید جدا)؛ برای داده‌های قدیمی که بازدید
-- داشتند، همان مقدار قبلی می‌ماند. date تاریخ شمسی «YYYY/MM/DD» است و
-- created_by ثبت‌کننده است (پیش‌فرض «شما» تا وقتی لاگین بیاید).
CREATE TABLE IF NOT EXISTS evaluations (
    tracking TEXT PRIMARY KEY,
    plate TEXT NOT NULL,
    inspection_id TEXT REFERENCES inspections(tracking),
    subsystem TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'شما',
    readiness INTEGER NOT NULL DEFAULT 100,
    status TEXT NOT NULL DEFAULT 'عملیاتی',
    summary TEXT NOT NULL,
    extra_data TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS faults (
    tracking TEXT PRIMARY KEY,
    evaluation_id TEXT NOT NULL REFERENCES evaluations(tracking),
    plate TEXT NOT NULL,
    description TEXT NOT NULL,
    subsystem TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'باز',
    severity TEXT NOT NULL DEFAULT 'عملیاتی',
    impact INTEGER NOT NULL DEFAULT 5,
    bank_id TEXT NOT NULL DEFAULT '',
    extra_data TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS repair_requests (
    tracking TEXT PRIMARY KEY,
    evaluation_id TEXT NOT NULL REFERENCES evaluations(tracking),
    fault_id TEXT NOT NULL DEFAULT '',
    plate TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL,
    date TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'شما',
    extra_data TEXT NOT NULL DEFAULT '{}'
);
-- work_orders: راوند ۱۶ — garage_id به‌جای متن آزاد shop (shop برای
-- داده‌های قدیمی و نمایش می‌ماند)، date تاریخ ثبت شمسی، end_date
-- تاریخ بسته شدن شمسی (خالی یعنی هنوز باز است)، parts متن آزاد قدیمی
-- می‌ماند ولی قطعات جدید در work_order_parts خط‌به‌خط ثبت می‌شوند.
CREATE TABLE IF NOT EXISTS work_orders (
    tracking TEXT PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES repair_requests(tracking),
    plate TEXT NOT NULL,
    shop TEXT NOT NULL,
    parts TEXT NOT NULL,
    status TEXT NOT NULL,
    garage_id TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'شما',
    extra_data TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS pending_confirmations (
    confirmation_id TEXT PRIMARY KEY,
    plate TEXT NOT NULL,
    equipment TEXT NOT NULL,
    evaluation_id TEXT NOT NULL REFERENCES evaluations(tracking),
    fault_id TEXT NOT NULL DEFAULT '',
    fault TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    inspection_json TEXT,
    fault_ids TEXT NOT NULL DEFAULT '[]',
    extra_data TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS session_memory (
    session_id TEXT PRIMARY KEY,
    summary TEXT NOT NULL DEFAULT '',
    recent_messages TEXT NOT NULL DEFAULT '[]',
    active_plate TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
-- last_report_spec (راوند ۳۸): آخرین spec گزارش هر سشن — دکمه دانلود
-- گزارش را کد می‌چسباند، نه پرامپت. هر سشن یک ردیف دارد (INSERT OR
-- REPLACE)؛ spec کامل (entity + filters + sort + total) به‌صورت JSON
-- می‌ماند تا بعد از ری‌استارت بک‌اند هم پیگیری «گزارشش کن» دکمه داشته
-- باشد. جدول جدا از session_memory است تا ردیف سشن (که هر دور بازنویسی
-- می‌شود) با spec باد نکند.
CREATE TABLE IF NOT EXISTS last_report_spec (
    session_id TEXT PRIMARY KEY,
    spec_json TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT ''
);
-- vehicle_context: کانتکس هر خودرو، با کلید پلاک (vehicle_context.py).
-- پرامپت سراسری هاردکد توی chat.py می‌ماند؛ وقتی بحث درباره یک پلاک
-- مشخص است، فقط ردیف همان پلاک خوانده می‌شود و بلوک کوتاهش به
-- system prompt اضافه می‌شود؛ پس به‌جای تاریخچه همه خودروها، فقط
-- کانتکس همین یک خودرو فرستاده می‌شود.
-- stage: مرحله فعلی خودرو (از workflow.current_stage، قطعی و زنده).
-- summary: خلاصه وضعیت خودرو در یک خط، قطعی و از روی رکوردها ساخته
--   می‌شود (نه خلاصه مکالمه)؛ برای همین با هر refresh تازه است.
-- open_items: چیزهای باز خودرو (خرابی بدون درخواست، درخواست در انتظار
--   تایید) به‌صورت JSON.
-- prompt_override: دستور اضافه مخصوص همین خودرو؛ خالی یعنی پرامپت
--   سراسری کافی است (فقط وقتی پر می‌شود که یک خودرو واقعاً دستور
--   متفاوتی بخواهد).
-- ستون plate عمداً کلید خارجی ندارد (مثل plate در جدول‌های دیگر):
-- ردیف کانتکس فقط برای پلاک ثبت‌شده ساخته می‌شود، ولی حذف تجهیز
-- نباید کانتکس را قفل کند. refresh() هم پلاک ناشناس را رد می‌کند.
CREATE TABLE IF NOT EXISTS vehicle_context (
    plate TEXT PRIMARY KEY,
    stage TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    open_items TEXT NOT NULL DEFAULT '[]',
    prompt_override TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

-- === راوند ۱۶: بانک خرابی، یگان، تعمیرگاه، پرسنل و جزئیات حکم کار ===
-- fault_bank: چک‌لیست خرابی هر خودرو؛ گزارش‌گیری از آن بدون پلاک هم
-- ممکن است. یونیک روی (vehicle_name, subsystem, title) جلوی
-- تکراری شدن مشابه‌ها را می‌گیرد.
CREATE TABLE IF NOT EXISTS fault_bank (
    tracking TEXT PRIMARY KEY,
    vehicle_name TEXT NOT NULL DEFAULT '',
    vehicle_kind TEXT NOT NULL DEFAULT '',
    subsystem TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    severity TEXT,
    impact INTEGER,
    extra_data TEXT NOT NULL DEFAULT '{}',
    UNIQUE(vehicle_name, subsystem, title)
);
-- units: یگان؛ code کلید اصلی است و name هم یکتاست — اگر یگان با اسم
-- آمد و کدش بعداً آمد، همان ردیف به‌روز می‌شود نه اینکه دومی ساخته شود.
CREATE TABLE IF NOT EXISTS units (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    extra_data TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS garages (
    tracking TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT '',
    province TEXT NOT NULL DEFAULT '',
    unit_code TEXT NOT NULL DEFAULT '',
    manager_name TEXT NOT NULL DEFAULT '',
    manager_phone TEXT NOT NULL DEFAULT '',
    extra_data TEXT NOT NULL DEFAULT '{}'
);
-- personnel: پرسنل نت؛ national_id یکتاست (NULL یعنی داده نشده — چون
-- SQLite روی NULLها یکتا بودن را چک نمی‌کند، چند ردیف بدون کد ملی
-- مشکلی ندارند). code کد پرسنلی یکتاست.
CREATE TABLE IF NOT EXISTS personnel (
    code TEXT PRIMARY KEY,
    national_id TEXT UNIQUE,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    unit_code TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '',
    specialty TEXT NOT NULL DEFAULT '',
    hourly_rate REAL NOT NULL DEFAULT 0,
    overtime_rate REAL NOT NULL DEFAULT 0,
    start_date TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    extra_data TEXT NOT NULL DEFAULT '{}'
);
-- garage_mechanics: تعمیرکاران هر تعمیرگاه (پرسنل اول ثبت می‌شوند،
-- بعد به تعمیرگاه وصل می‌شوند). حکم کار فقط تعمیرکار همین جدول را
-- می‌پذیرد.
CREATE TABLE IF NOT EXISTS garage_mechanics (
    garage_id TEXT NOT NULL,
    personnel_code TEXT NOT NULL,
    PRIMARY KEY (garage_id, personnel_code)
);
-- request_faults: یک درخواست چند خرابی دارد (واسط درخواست–خرابی).
CREATE TABLE IF NOT EXISTS request_faults (
    request_id TEXT NOT NULL,
    fault_id TEXT NOT NULL,
    PRIMARY KEY (request_id, fault_id)
);
-- work_order_mechanics: تعمیرکاران یک حکم کار + ساعت عادی و اضافه‌کاری.
CREATE TABLE IF NOT EXISTS work_order_mechanics (
    work_order_id TEXT NOT NULL,
    personnel_code TEXT NOT NULL,
    hours_normal REAL NOT NULL DEFAULT 0,
    hours_overtime REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (work_order_id, personnel_code)
);
-- work_order_parts: قطعات حکم کار، دستی (نام + تعداد + قیمت واحد) —
-- بدون کنترل موجودی انبار (انبار داستان جداست و فعلاً رد شده).
CREATE TABLE IF NOT EXISTS work_order_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    work_order_id TEXT NOT NULL,
    part_name TEXT NOT NULL,
    quantity REAL NOT NULL DEFAULT 1,
    unit_price REAL NOT NULL DEFAULT 0
);
"""

# ایندکس‌ها — روی ستون‌هایی که در JOIN و WHERE استفاده می‌شوند.
# بدون ایندکس، هر JOIN یعنی اسکن کامل جدول (با بزرگ شدن داده کند می‌شود)؛
# با ایندکس، JOIN یک جستجوی سریع است. با EXPLAIN QUERY PLAN می‌شود
# دید که دیتابیس از ایندکس استفاده می‌کند (SEARCH) یا اسکن می‌کند (SCAN).
INDEXES = """
CREATE INDEX IF NOT EXISTS idx_inspections_plate ON inspections(plate);
CREATE INDEX IF NOT EXISTS idx_evaluations_plate ON evaluations(plate);
CREATE INDEX IF NOT EXISTS idx_evaluations_inspection ON evaluations(inspection_id);
CREATE INDEX IF NOT EXISTS idx_faults_plate ON faults(plate);
CREATE INDEX IF NOT EXISTS idx_faults_evaluation ON faults(evaluation_id);
CREATE INDEX IF NOT EXISTS idx_requests_plate ON repair_requests(plate);
CREATE INDEX IF NOT EXISTS idx_requests_evaluation ON repair_requests(evaluation_id);
CREATE INDEX IF NOT EXISTS idx_requests_fault ON repair_requests(fault_id);
CREATE INDEX IF NOT EXISTS idx_requests_status ON repair_requests(status);
CREATE INDEX IF NOT EXISTS idx_work_orders_plate ON work_orders(plate);
CREATE INDEX IF NOT EXISTS idx_work_orders_request ON work_orders(request_id);
CREATE INDEX IF NOT EXISTS idx_work_orders_status ON work_orders(status);
CREATE INDEX IF NOT EXISTS idx_work_orders_garage ON work_orders(garage_id);
CREATE INDEX IF NOT EXISTS idx_faults_status ON faults(status);
CREATE INDEX IF NOT EXISTS idx_fault_bank_vehicle ON fault_bank(vehicle_name, subsystem);
CREATE INDEX IF NOT EXISTS idx_garages_unit ON garages(unit_code);
CREATE INDEX IF NOT EXISTS idx_garages_name ON garages(name);
CREATE INDEX IF NOT EXISTS idx_personnel_unit ON personnel(unit_code);
CREATE INDEX IF NOT EXISTS idx_personnel_national ON personnel(national_id);
CREATE INDEX IF NOT EXISTS idx_garage_mechanics_garage ON garage_mechanics(garage_id);
CREATE INDEX IF NOT EXISTS idx_garage_mechanics_personnel ON garage_mechanics(personnel_code);
CREATE INDEX IF NOT EXISTS idx_request_faults_request ON request_faults(request_id);
CREATE INDEX IF NOT EXISTS idx_request_faults_fault ON request_faults(fault_id);
CREATE INDEX IF NOT EXISTS idx_wo_mechanics_wo ON work_order_mechanics(work_order_id);
CREATE INDEX IF NOT EXISTS idx_wo_parts_wo ON work_order_parts(work_order_id);
CREATE INDEX IF NOT EXISTS idx_equipment_unit ON equipment(unit_code);
"""

# جدول‌هایی که ستون extra_data دارند (برای migrate).
_TABLES_WITH_EXTRA = [
    "equipment",
    "inspections",
    "evaluations",
    "faults",
    "repair_requests",
    "work_orders",
    "pending_confirmations",
    "fault_bank",
    "units",
    "garages",
    "personnel",
]

# قفل سراسری (RLock تا توابع بتوانند همدیگر را صدا بزنند).
lock = threading.RLock()

# مسیر فعلی فایل دیتابیس (با set_db_path عوض می‌شود).
_db_path: Path = Path(os.environ.get("VEHICLE_DB_PATH") or DEFAULT_DB_PATH)

# مسیرهایی که جدول‌هایشان ساخته شده؛ هر مسیر فقط یک بار ساخته می‌شود.
_initialized: set[str] = set()


def get_db_path() -> Path:
    """مسیر فعلی فایل دیتابیس را برگردان."""
    return _db_path


def set_db_path(path: str | Path) -> None:
    """مسیر فایل دیتابیس را عوض کن (برای تست؛ تست‌ها فایل موقت می‌دهند)."""
    global _db_path
    _db_path = Path(path)


def migrate(conn: sqlite3.Connection) -> None:
    """دیتابیس قدیمی را به اسکیمای جدید برسان؛ داده‌ها دست نمی‌خورند.

    - اگر ستون extra_data نباشد، اضافه‌اش می‌کند (ALTER TABLE).
    - اگر ستون active_plate در session_memory نباشد، اضافه‌اش می‌کند.
    - جدول‌های جدید راوند ۱۶ را می‌سازد و ستون‌های جدید جدول‌های
      قدیمی را اضافه می‌کند (تاریخ شمسی، ثبت‌کننده، وضعیت خرابی و...).
    - جدول evaluations را بازسازی می‌کند تا inspection_id دیگر NOT NULL
      نباشد (راوند ۱۶: بازدید جدا حذف شد) — با روش استاندارد ۱۲مرحله‌ای
      SQLite و با foreign_keys خاموش در حین بازسازی؛ داده‌ها کپی می‌شوند.
    صدا زدن دوباره‌اش بی‌ضرر است (اول چک می‌کند، بعد اضافه می‌کند).
    """
    for table in _TABLES_WITH_EXTRA:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if "extra_data" not in columns:
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN extra_data TEXT NOT NULL DEFAULT '{{}}'"
            )
    sm_columns = {row[1] for row in conn.execute("PRAGMA table_info(session_memory)")}
    if "active_plate" not in sm_columns:
        conn.execute(
            "ALTER TABLE session_memory ADD COLUMN active_plate TEXT NOT NULL DEFAULT ''"
        )
    # جدول vehicle_context (راوند ۱۵): اگر دیتابیس قدیمی است و این جدول
    # را ندارد، بسازش (داده‌های دیگر دست نمی‌خورند).
    conn.execute(
        "CREATE TABLE IF NOT EXISTS vehicle_context ("
        " plate TEXT PRIMARY KEY,"
        " stage TEXT NOT NULL DEFAULT '',"
        " summary TEXT NOT NULL DEFAULT '',"
        " open_items TEXT NOT NULL DEFAULT '[]',"
        " prompt_override TEXT NOT NULL DEFAULT '',"
        " updated_at TEXT NOT NULL DEFAULT ''"
        ")"
    )
    # جدول last_report_spec (راوند ۳۸): روی دیتابیس قدیمی هم بسازش.
    conn.execute(
        "CREATE TABLE IF NOT EXISTS last_report_spec ("
        " session_id TEXT PRIMARY KEY,"
        " spec_json TEXT NOT NULL,"
        " updated_at TEXT NOT NULL DEFAULT ''"
        ")"
    )
    # --- راوند ۱۶: ستون‌های جدید جدول‌های قدیمی ---
    _new_columns: dict[str, list[tuple[str, str]]] = {
        "equipment": [("unit_code", "TEXT NOT NULL DEFAULT ''"),
                      ("date", "TEXT NOT NULL DEFAULT ''")],
        "evaluations": [("inspection_id", "TEXT REFERENCES inspections(tracking)"),
                        ("subsystem", "TEXT NOT NULL DEFAULT ''"),
                        ("note", "TEXT NOT NULL DEFAULT ''"),
                        ("date", "TEXT NOT NULL DEFAULT ''"),
                        ("created_by", "TEXT NOT NULL DEFAULT 'شما'"),
                        ("readiness", "INTEGER NOT NULL DEFAULT 100"),
                        ("status", "TEXT NOT NULL DEFAULT 'عملیاتی'")],
        "faults": [("status", "TEXT NOT NULL DEFAULT 'باز'"),
                   ("severity", "TEXT NOT NULL DEFAULT 'عملیاتی'"),
                   ("impact", "INTEGER NOT NULL DEFAULT 5"),
                   ("bank_id", "TEXT NOT NULL DEFAULT ''")],
        "repair_requests": [("date", "TEXT NOT NULL DEFAULT ''"),
                            ("created_by", "TEXT NOT NULL DEFAULT 'شما'")],
        "work_orders": [("garage_id", "TEXT NOT NULL DEFAULT ''"),
                        ("date", "TEXT NOT NULL DEFAULT ''"),
                        ("end_date", "TEXT NOT NULL DEFAULT ''"),
                        ("created_by", "TEXT NOT NULL DEFAULT 'شما'")],
        "pending_confirmations": [("fault_ids", "TEXT NOT NULL DEFAULT '[]'")],
        "fault_bank": [("severity", "TEXT"), ("impact", "INTEGER")],
    }
    for table, columns in _new_columns.items():
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, ddl in columns:
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
    # --- راوند ۱۶: جدول‌های جدید (اگر نیستند) ---
    conn.execute(
        "CREATE TABLE IF NOT EXISTS fault_bank ("
        " tracking TEXT PRIMARY KEY,"
        " vehicle_name TEXT NOT NULL DEFAULT '',"
        " vehicle_kind TEXT NOT NULL DEFAULT '',"
        " subsystem TEXT NOT NULL DEFAULT '',"
        " title TEXT NOT NULL,"
        " description TEXT NOT NULL DEFAULT '',"
        " severity TEXT,"
        " impact INTEGER,"
        " extra_data TEXT NOT NULL DEFAULT '{}',"
        " UNIQUE(vehicle_name, subsystem, title)"
        ")"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS units ("
        " code TEXT PRIMARY KEY,"
        " name TEXT NOT NULL UNIQUE,"
        " extra_data TEXT NOT NULL DEFAULT '{}'"
        ")"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS garages ("
        " tracking TEXT PRIMARY KEY,"
        " name TEXT NOT NULL,"
        " city TEXT NOT NULL DEFAULT '',"
        " province TEXT NOT NULL DEFAULT '',"
        " unit_code TEXT NOT NULL DEFAULT '',"
        " manager_name TEXT NOT NULL DEFAULT '',"
        " manager_phone TEXT NOT NULL DEFAULT '',"
        " extra_data TEXT NOT NULL DEFAULT '{}'"
        ")"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS personnel ("
        " code TEXT PRIMARY KEY,"
        " national_id TEXT UNIQUE,"
        " first_name TEXT NOT NULL,"
        " last_name TEXT NOT NULL,"
        " phone TEXT NOT NULL DEFAULT '',"
        " unit_code TEXT NOT NULL DEFAULT '',"
        " role TEXT NOT NULL DEFAULT '',"
        " specialty TEXT NOT NULL DEFAULT '',"
        " hourly_rate REAL NOT NULL DEFAULT 0,"
        " overtime_rate REAL NOT NULL DEFAULT 0,"
        " start_date TEXT NOT NULL DEFAULT '',"
        " active INTEGER NOT NULL DEFAULT 1,"
        " extra_data TEXT NOT NULL DEFAULT '{}'"
        ")"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS garage_mechanics ("
        " garage_id TEXT NOT NULL,"
        " personnel_code TEXT NOT NULL,"
        " PRIMARY KEY (garage_id, personnel_code)"
        ")"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS request_faults ("
        " request_id TEXT NOT NULL,"
        " fault_id TEXT NOT NULL,"
        " PRIMARY KEY (request_id, fault_id)"
        ")"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS work_order_mechanics ("
        " work_order_id TEXT NOT NULL,"
        " personnel_code TEXT NOT NULL,"
        " hours_normal REAL NOT NULL DEFAULT 0,"
        " hours_overtime REAL NOT NULL DEFAULT 0,"
        " PRIMARY KEY (work_order_id, personnel_code)"
        ")"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS work_order_parts ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " work_order_id TEXT NOT NULL,"
        " part_name TEXT NOT NULL,"
        " quantity REAL NOT NULL DEFAULT 1,"
        " unit_price REAL NOT NULL DEFAULT 0"
        ")"
    )
    # --- راوند ۱۶: بازسازی evaluations برای nullable شدن inspection_id ---
    # PRAGMA table_info ستون‌ها را (cid, name, type, notnull, dflt, pk)
    # می‌دهد؛ notnull=1 یعنی ستون NOT NULL است (اسکیمای قدیمی).
    ev_columns = conn.execute("PRAGMA table_info(evaluations)").fetchall()
    ev_info = {row[1]: row for row in ev_columns}
    if ev_info.get("inspection_id") is not None and ev_info["inspection_id"][3] == 1:
        try:
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute(
                "CREATE TABLE evaluations_new ("
                " tracking TEXT PRIMARY KEY,"
                " plate TEXT NOT NULL,"
                " inspection_id TEXT REFERENCES inspections(tracking),"
                " subsystem TEXT NOT NULL DEFAULT '',"
                " note TEXT NOT NULL DEFAULT '',"
                " date TEXT NOT NULL DEFAULT '',"
                " created_by TEXT NOT NULL DEFAULT 'شما',"
                " readiness INTEGER NOT NULL DEFAULT 100,"
                " status TEXT NOT NULL DEFAULT 'عملیاتی',"
                " summary TEXT NOT NULL,"
                " extra_data TEXT NOT NULL DEFAULT '{}'"
                ")"
            )
            conn.execute(
                "INSERT INTO evaluations_new"
                " (tracking, plate, inspection_id, subsystem, note, date,"
                "  created_by, readiness, status, summary, extra_data)"
                " SELECT tracking, plate, inspection_id, '', '', '', 'شما',"
                "  100, 'عملیاتی', summary, extra_data FROM evaluations"
            )
            conn.execute("DROP TABLE evaluations")
            conn.execute("ALTER TABLE evaluations_new RENAME TO evaluations")
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(INDEXES)


def init_db() -> Path:
    """جدول‌ها را بساز (اگر نیستند) و مسیر فایل دیتابیس را برگردان.

    موقع بالا آمدن برنامه صدا زده می‌شود (api.py و main.py).
    صدا زدن دوباره‌اش بی‌ضرر است (CREATE TABLE IF NOT EXISTS).
    """
    with lock:
        with connect():
            pass
    return _db_path


@contextmanager
def connect():
    """یک اتصال تازه بده؛ همه عمر اتصال زیر قفل سراسری است.

    قفل در این لایه اعمال می‌شود تا خواندن‌ها و نوشتن‌ها همگی از
    نخ‌های مختلف به‌صورت سریالی وارد SQLite شوند. RLock اجازه می‌دهد
    توابع store در یک عملیات بزرگ‌تر دوباره connect را صدا بزنند.
    """
    with lock:
        path = _db_path
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            if str(path) not in _initialized:
                conn.executescript(SCHEMA)
                migrate(conn)
                conn.commit()
                _initialized.add(str(path))
            # بعد از ساخته‌شدن جدول‌ها، اتصال ردیابی‌شده بده تا هر SQL
            # (متن، پارامتر، زمان، ردیف، نقشه اجرا) در query_log ثبت
            # شود (راوند ۳۴). migrate/scaffold همین اتصال، قبل از yield
            # روی اتصال خام اجرا شد و ثبت نمی‌شود.
            yield query_log.traced_connection(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
