"""لاگ کوئری‌ها — دیدن SQLهایی که بک‌اند اجرا می‌کند (راوند ۳۴).

سؤال وحید: «کویری ها رو چجوری میشه ببینم؟» — تا حالا SQL گزارش‌ساز
داخل report_builder.py ساخته می‌شد و هیچ‌جا نشان داده نمی‌شد.
حالا هر SQLای که از `db.connect()` می‌گذرد اینجا ثبت می‌شود:
متن SQL، پارامترها، زمان اجرا (میلی‌ثانیه)، تعداد ردیف برگشتی و
نقشه اجرا (EXPLAIN QUERY PLAN) — هم در کنسول بک‌اند (لاگ Python)
و هم در یک بافر حلقه‌ای در حافظه (آخرین ۱۰۰ کوئری) که با
GET /api/debug/queries خوانده می‌شود.

نحوه کار: `db.connect()` به‌جای اتصال خام، یک اتصال «ردیابی‌شده»
می‌دهد — یک پروکسی که `execute` را می‌گیرد و قبل از اجرا EXPLAIN
می‌زند، زمان execute+fetch را می‌سنجد و ردیف‌ها را می‌شمارد. برای
SELECT زمانِ execute تا پایان اولین fetch حساب می‌شود (در SQLite
اسکن واقعی موقع fetch اتفاق می‌افتد، نه موقع execute)؛ برای
INSERT/UPDATE/DELETE همان execute زمان است و ردیف‌ها rowcount است.

نکته‌ها:
- EXPLAIN و PRAGMA ثبت نمی‌شوند (خودشان فراکوئری‌اند، نه کوئری داده).
- کوئری‌های migrate/scaffold اول اتصال ثبت نمی‌شوند — اتصال فقط بعد
  از ساخته‌شدن جدول‌ها ردیابی می‌شود.
- هزینه ردیابی کم است: یک EXPLAIN (زیر میلی‌ثانیه برای کوئری‌های
  کوچک) + یک خط لاگ در هر کوئری.
"""

import inspect
import logging
import threading
import time
from collections import deque
from datetime import datetime

logger = logging.getLogger("vehicle.queries")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("[%(name)s] %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

# آخرین کوئری‌ها در حافظه — بافر حلقه‌ای؛ قدیمی‌ها خودشان می‌روند.
MAX_ENTRIES = 100
_entries: deque = deque(maxlen=MAX_ENTRIES)
_lock = threading.Lock()

# در خط کنسول، SQL را کوتاه نشان می‌دهیم؛ متن کامل در بافر می‌ماند.
_CONSOLE_SQL_LEN = 300


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _log_entry(entry: dict) -> None:
    """یک خط کنسول برای یک ورودی لاگ."""
    if entry.get("kind") == "optimization":
        logger.info(
            "[optimize] changed=%s review=%.1fs fallback=%s\n"
            "  original: %s\n"
            "  optimized: %s\n"
            "  plan before: %s\n"
            "  plan after: %s",
            entry.get("changed"), entry.get("review_ms", 0),
            entry.get("fallback"),
            (entry.get("original_sql") or "")[:_CONSOLE_SQL_LEN],
            (entry.get("optimized_sql") or "")[:_CONSOLE_SQL_LEN],
            " / ".join(entry.get("original_plan") or []),
            " / ".join(entry.get("optimized_plan") or []),
        )
        return
    sql = " ".join((entry.get("sql") or "").split())
    logger.info(
        "[query] %.2fms rows=%s %s | %s",
        entry.get("ms") or 0, entry.get("rows"),
        entry.get("source") or "",
        sql[:_CONSOLE_SQL_LEN],
    )


def record(sql: str, params=(), ms: float | None = None, rows=None,
           plan: list[str] | None = None, source: str = "",
           kind: str = "sql", extra: dict | None = None,
           log: bool = True) -> dict:
    """یک ورودی به بافر اضافه کن و (اگر log درست باشد) خط کنسولش را بنویس.

    برای SELECT ورودی موقع execute ساخته می‌شود (log=False) و خط کنسول
    وقتی چاپ می‌شود که fetch تمام شد و ms/rows معلوم‌اند — وگرنه هر
    کوئری دو خط (یکی ناقص، یکی کامل) در کنسول می‌داشت.
    """
    entry = {
        "ts": _now_iso(),
        "kind": kind,
        "source": source,
        "sql": sql,
        "params": list(params) if params is not None else [],
        "ms": ms,
        "rows": rows,
        "plan": plan,
    }
    if extra:
        entry.update(extra)
    with _lock:
        _entries.append(entry)
    if log:
        _log_entry(entry)
    return entry


def recent(limit: int = 50) -> list[dict]:
    """آخرین کوئری‌ها — تازه‌ترین اول (کپی؛ ورودی‌های بافر دست نمی‌خورند)."""
    limit = max(1, min(int(limit), MAX_ENTRIES))
    with _lock:
        items = list(_entries)[-limit:]
    return list(reversed(items))


def clear() -> None:
    """بافر را خالی کن (برای تست)."""
    with _lock:
        _entries.clear()


def explain_plan(conn, sql: str, params=()) -> list[str] | None:
    """نقشه اجرای یک SELECT را برگردان؛ اگر نشد None."""
    try:
        rows = conn.execute(
            f"EXPLAIN QUERY PLAN {sql}", tuple(params)).fetchall()
        return [row[3] for row in rows]
    except Exception:
        return None


def _is_select(sql: str) -> bool:
    """آیا این دستور یک SELECT (یا WITH...SELECT) است؟"""
    head = sql.lstrip()
    while head.startswith("--"):
        head = head.split("\n", 1)[1].lstrip() if "\n" in head else ""
    upper = head[:6].upper()
    return upper.startswith("SELECT") or upper.startswith("WITH")


def _caller_source() -> str:
    """نام تابعی که کوئری را صدا زده — اولین فریم بیرون از
    query_log و db (یعنی همان تابع store/report_builder که SQL را نوشته).
    به شکل ماژول.تابع، مثل maintenance.report_builder._run_count."""
    frame = inspect.currentframe()
    try:
        caller = frame.f_back if frame is not None else None
        while caller is not None:
            filename = caller.f_code.co_filename
            if "query_log" not in filename and "maintenance/db.py" not in filename:
                module = caller.f_globals.get("__name__", "")
                return f"{module}.{caller.f_code.co_name}"
            caller = caller.f_back
        return ""
    finally:
        del frame


class _TracedCursor:
    """کرسر ردیابی‌شده: fetch را می‌سنجد و تمام‌شدن را ثبت می‌کند.

    برای SELECT زمانِ execute تا پایان اولین fetch حساب می‌شود؛
    اگر کرسر هیچ‌وقت fetch نشد، close آن را با rows=None ثبت می‌کند.
    """

    def __init__(self, cursor, entry: dict, conn, t0: float | None = None):
        self._cursor = cursor
        self._entry = entry
        self._conn = conn
        # t0 را فراخوان می‌دهد: زمان از لحظه execute حساب می‌شود، نه از
        # لحظه ساخت کرسر — چون sqlite3 موقع execute اولین step را می‌زند
        # و برای کوئری تک‌ردیفی (مثل COUNT) کل اسکن همان‌جا انجام می‌شود؛
        # اگر t0 بعد از execute می‌بود، زمان اسکن گم می‌شد.
        self._t0 = t0 if t0 is not None else time.monotonic()
        self._done = False
        self._fetched = 0

    def _finish(self, rows) -> None:
        if self._done:
            return
        self._done = True
        self._entry["ms"] = round((time.monotonic() - self._t0) * 1000, 2)
        self._entry["rows"] = rows
        _log_entry(self._entry)

    def fetchone(self):
        row = self._cursor.fetchone()
        self._finish(1 if row is not None else 0)
        return row

    def fetchall(self):
        rows = self._cursor.fetchall()
        self._finish(len(rows))
        return rows

    def fetchmany(self, size=-1):
        rows = self._cursor.fetchmany(size)
        self._finish(self._fetched + len(rows))
        return rows

    def __iter__(self):
        for row in self._cursor:
            self._fetched += 1
            yield row
        self._finish(self._fetched)

    def close(self):
        if not self._done:
            self._finish(None)
        self._cursor.close()

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class _TracedConnection:
    """اتصال ردیابی‌شده: `execute` را می‌گیرد و ثبت می‌کند.

    EXPLAIN و PRAGMA ثبت نمی‌شوند. INSERT/UPDATE/DELETE همان موقع
    execute ثبت می‌شوند (rowcount)؛ SELECT موقع اولین fetch ثبت
    می‌شود تا زمان اسکن واقعی حساب شود.
    """

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=()):
        params = tuple(params) if params is not None else ()
        head = sql.lstrip().upper()
        if head.startswith("EXPLAIN") or head.startswith("PRAGMA"):
            return self._conn.execute(sql, params)
        plan = None
        if _is_select(sql):
            plan = explain_plan(self._conn, sql, params)
        entry = record(sql, params, source=_caller_source(), plan=plan,
                       kind="select" if _is_select(sql) else "write",
                       log=False)
        if _is_select(sql):
            # t0 پیش از execute: برای کوئری تک‌ردیفی کل اسکن داخل
            # execute اتفاق می‌افتد (اولین step همان‌جاست).
            t0 = time.monotonic()
            return _TracedCursor(self._conn.execute(sql, params), entry,
                                 self._conn, t0)
        t0 = time.monotonic()
        cursor = self._conn.execute(sql, params)
        entry["ms"] = round((time.monotonic() - t0) * 1000, 2)
        entry["rows"] = cursor.rowcount
        _log_entry(entry)
        return cursor

    def executemany(self, sql, seq):
        t0 = time.monotonic()
        cursor = self._conn.executemany(sql, seq)
        entry = record(sql, (), source=_caller_source(), kind="write")
        entry["ms"] = round((time.monotonic() - t0) * 1000, 2)
        entry["rows"] = cursor.rowcount
        _log_entry(entry)
        return cursor

    def executescript(self, sql):
        return self._conn.executescript(sql)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def traced_connection(conn):
    """یک اتصال خام SQLite را به اتصال ردیابی‌شده تبدیل کن."""
    return _TracedConnection(conn)
