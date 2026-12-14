"""حافظه سشن چت — دو لایه، روی دیتابیس.

قبلاً تاریخچه چت فقط در حافظه (RAM) بود و با ری‌استارت بک‌اند پاک می‌شد.
حالا هر جلسه چت در جدول `session_memory` ذخیره می‌شود و بعد از ری‌استارت
هم برمی‌گردد. API دیگر حافظه ندارد (stateless): هر بار حافظه را از دیتابیس
می‌خواند، کانتکس را می‌سازد، جواب می‌دهد و دوباره ذخیره می‌کند.

دو لایه حافظه — چرا دو لایه؟
1. چند پیام آخر «عیناً» (verbatim): جزئیات دقیق حرف‌های تازه.
2. خلاصه غلتان (rolling summary): همه حرف‌های قبل از آن چند پیام،
   فشرده‌شده در چند خط. هر بار که پیامی از پنجره بیرون می‌افتد،
   به خلاصه اضافه می‌شود — پس هیچی گم نمی‌شود، ولی کانتکس هم
   هیچ‌وقت بزرگ نمی‌شود.

پنجره عیناً کوچک است: KEEP_LAST_MESSAGES (۴ پیام، از config) —
خلاصه کار سنگین را می‌کند. برای اینکه بعداً بشود فهمید خلاصه‌سازی
چقدر مؤثر است، پنجره عمداً کوچک نگه داشته شده.

نکته مهم — توالی tool-call را نصف نکن:
یک پیام tool همیشه بعد از پیام assistantای می‌آید که آن ابزار را صدا زده.
اگر پنجره از وسط این توالی بریده شود (پیام tool بماند ولی پیام assistant
بیرون بیفتد)، API مدل خطا می‌دهد. پس موقع بریدن پنجره، پیام‌های tool
اولِ پنجره کنار گذاشته می‌شوند (و به خلاصه می‌روند).

هنوز لاگین نداریم؛ سشن فقط با session_id شناخته می‌شود.
وقتی لاگین آمد، user_id هم به این جدول اضافه می‌شود.
"""
import json
import threading
from datetime import datetime, timezone

from . import config, db
from .memory import count_messages_tokens, summarize_text

# جلسه نسخه ترمینالی (main.py) — یک سشن ثابت، تا تاریخچه ترمینال هم بماند.
CLI_SESSION_ID = "cli"

# ابتدای پیام خلاصه در کانتکس.
SUMMARY_PREFIX = "خلاصه مکالمه قبلی:"


def load_session(session_id: str) -> dict:
    """حافظه یک سشن را از دیتابیس بخوان.

    برمی‌گرداند: {"summary": خلاصه غلتان، "recent": [چند پیام آخر],
    "active_plate": پلاک خودروی فعلی سشن ("" اگر هنوز نیست)}
    اگر سشن نبود، حافظه خالی برگردان (خطا نمی‌دهد).
    """
    with db.connect() as conn:
        row = conn.execute(
            "SELECT summary, recent_messages, active_plate, pending_summary"
            " FROM session_memory WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    if row is None:
        return {"summary": "", "recent": [], "active_plate": "", "pending": []}
    try:
        recent = json.loads(row["recent_messages"])
    except (ValueError, TypeError):
        recent = []
    try:
        pending = json.loads(row["pending_summary"] or "[]")
    except (ValueError, TypeError, IndexError):
        pending = []
    return {
        "summary": row["summary"] or "",
        "recent": recent if isinstance(recent, list) else [],
        "active_plate": row["active_plate"] or "",
        # پیام‌های بیرون‌افتاده از پنجره که خلاصه‌ساز پس‌زمینه هنوز
        # به خلاصه نرسانده (راوند ۶۶)؛ تا آن وقت خام در کانتکس می‌آیند.
        "pending": pending if isinstance(pending, list) else [],
    }


def save_session(session_id: str, summary: str, recent: list[dict],
                 active_plate: str | None = None,
                 pending: list[dict] | None = None) -> None:
    """حافظه یک سشن را در دیتابیس بنویس (اگر بود، جایگزین کن).

    اگر active_plate داده نشد (None)، پلاک قبلی همان سشن حفظ می‌شود؛
    برای پاک کردنش، رشته خالی "" بده. pending (منتظر خلاصه‌سازی،
    راوند ۶۶) هم همین‌طور: None یعنی مقدار قبلی بماند.
    """
    if active_plate is None or pending is None:
        current = load_session(session_id)
        if active_plate is None:
            active_plate = current["active_plate"]
        if pending is None:
            pending = current["pending"]
    with db.lock:
        with db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO session_memory"
                " (session_id, summary, recent_messages, active_plate,"
                " pending_summary, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    summary or "",
                    json.dumps(list(recent), ensure_ascii=False),
                    active_plate or "",
                    json.dumps(list(pending), ensure_ascii=False),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )


def append_system_note(session_id: str, content: str) -> None:
    """یک یادداشت سیستمی به حافظه سشن اضافه کن (بدون خلاصه‌سازی).

    برای نتیجه تایید درخواست تعمیراتی استفاده می‌شود: مودال تایید
    خارج از چت است، ولی نتیجه‌اش باید در مکالمه بیاید تا مدل بداند چه شد.
    خلاصه‌سازی اینجا انجام نمی‌شود (نیازی به فراخوانی مدل نیست)؛
    اگر پنجره پر شود، در دور بعدی چت (save_turn) غلت می‌خورد.
    """
    memory = load_session(session_id)
    memory["recent"].append({"role": "system", "content": content})
    save_session(session_id, memory["summary"], memory["recent"])


def _drop_leading_tools(messages: list[dict]) -> list[dict]:
    """پیام‌های tool اول لیست را کنار بگذار.

    پیام tool بدون پیام assistantای که آن را صدا زده معتبر نیست؛
    اگر پنجره از وسط توالی بریده شده باشد، این‌ها را حذف می‌کنیم
    (به خلاصه می‌روند، گم نمی‌شوند).
    """
    kept = list(messages)
    while kept and kept[0].get("role") == "tool":
        kept.pop(0)
    return kept


def _trim_to_window(messages: list[dict], size: int) -> list[dict]:
    """آخرین size پیام را برگردان، با مرز امن (نصف نکردن توالی tool-call)."""
    if size <= 0:
        return []
    return _drop_leading_tools(messages[-size:])


def build_context(system_prompt: str, memory: dict, user_text: str) -> tuple[list[dict], int]:
    """کانتکس یک دور چت را بساز.

    ترتیب پیام‌ها: [system prompt] + [خلاصه غلتان، اگر بود]
    + [چند پیام آخر، عیناً] + [پیام جدید کاربر].

    اگر توکن‌ها از حد بگذرند، پیام‌های آخر را از قدیمی‌ترین کم می‌کند
    (خلاصه سر جایش می‌ماند، چون همان فشرده حرف‌های قدیمی است).

    برمی‌گرداند: (لیست پیام‌ها برای مدل، تعداد پیام‌های ذخیره‌شده‌ای
    که عیناً در کانتکس آمدند) — عدد دوم را save_turn لازم دارد تا
    بداند کدام پیام‌ها «جدید» این دور بوده‌اند.
    """
    messages = [{"role": "system", "content": system_prompt}]
    if memory["summary"]:
        messages.append(
            {"role": "user", "content": f"{SUMMARY_PREFIX}\n{memory['summary']}"}
        )
    # راوند ۶۶: خلاصه‌ساز پس‌زمینه هنوز نرسیده — پیام‌های منتظر خام
    # (سقف‌دار) می‌آیند تا حافظه دور بعدی چیزی را گم نکند.
    pending = memory.get("pending") or []
    if pending:
        raw = "\n".join(
            f"{m.get('role')}: {m.get('content') or ''}" for m in pending)
        messages.append({"role": "user", "content":
                         f"ادامه مکالمه قبلی (هنوز خلاصه نشده):\n{raw[:2000]}"})

    recent = _trim_to_window(memory["recent"], config.KEEP_LAST_MESSAGES)
    user_msg = {"role": "user", "content": user_text}
    # اگر جا نشد، از قدیمی‌ترین پیام آخر کم کن (پیام کاربر همیشه می‌ماند).
    while recent and count_messages_tokens(messages + recent + [user_msg]) > config.MAX_TOKENS:
        recent = _drop_leading_tools(recent[1:])

    messages.extend(recent)
    messages.append(user_msg)
    return messages, len(recent)


def _summarize_history(old_summary: str, overflow: list[dict]) -> str:
    """خلاصه غلتان جدید را بساز: خلاصه قبلی + پیام‌هایی که از پنجره افتادند.

    از همان یک فراخوانی خلاصه‌سازی compaction استفاده می‌کند
    (memory.summarize_text) — فراخوانی اضافه‌ای به مدل نیست.
    """
    parts = []
    if old_summary:
        parts.append(f"خلاصه قبلی:\n{old_summary}")
    parts.append(
        "\n".join(f"{m.get('role')}: {m.get('content') or ''}" for m in overflow)
    )
    return summarize_text("\n\n".join(parts))


# --- خلاصه‌سازی پس‌زمینه (راوند ۶۶) ---
# قبلاً save_turn قبل از برگشتن جواب HTTP، یک فراخوانی مدل برای خلاصه
# می‌زد (عملاً هر پیام از دور دوم به بعد) و جواب ~۱۹ ثانیه طول می‌کشید.
# حالا پیام‌ها همان لحظه ذخیره می‌شوند و پیام‌های بیرون‌افتاده از پنجره
# در pending_summary می‌نشینند؛ یک نخ پس‌زمینه خلاصه را می‌سازد و
# pending را خالی می‌کند. اگر برنامه وسط کار بسته شود، pending در
# دیتابیس مانده و دور بعدی خام در کانتکس می‌آید و دوباره خلاصه می‌شود.
_summary_locks: dict[str, threading.Lock] = {}
_summary_threads: dict[str, threading.Thread] = {}
_summary_registry_lock = threading.Lock()


def _session_lock(session_id: str) -> threading.Lock:
    with _summary_registry_lock:
        return _summary_locks.setdefault(session_id, threading.Lock())


def _summarize_pending(session_id: str, db_path) -> None:
    """نخ پس‌زمینه: pending را به خلاصه غلتان برسان، دور به دور.

    هر دور: عکس pending+summary گرفته می‌شود، خلاصه بیرون از قفل ساخته
    می‌شود، و فقط اگر pending همان عکس باشد (پیام تازه‌ای وسط کار
    نیامده) نتیجه نوشته می‌شود؛ وگرنه فقط بخش خلاصه‌شده از ابتدای
    pending کم و دور بعد ادامه پیدا می‌کند. مسیر دیتابیس از لحظه شروع
    گرفته می‌شود تا تست‌ها (دیتابیس موقت) قاطی نشوند.
    """
    try:
        while True:
            if db.get_db_path() != db_path or not db_path.exists():
                return
            memory = load_session(session_id)
            pending = memory["pending"]
            if not pending:
                return
            summary = _summarize_history(memory["summary"], pending)
            with _session_lock(session_id):
                if db.get_db_path() != db_path or not db_path.exists():
                    return
                current = load_session(session_id)
                cur_pending = current["pending"]
                if cur_pending[:len(pending)] != pending:
                    continue  # کسی دیگر جلو افتاده؛ از اول بخوان
                save_session(session_id, summary, current["recent"],
                             current["active_plate"],
                             pending=cur_pending[len(pending):])
    except Exception as exc:  # خلاصه‌ساز نباید نخ را با خطا بکشد
        print(f"[summarize] خلاصه‌سازی پس‌زمینه شکست: {exc}")


def _start_summary_worker(session_id: str) -> None:
    """اگر برای این سشن نخ خلاصه‌سازی زنده نیست، یکی راه بینداز."""
    with _summary_registry_lock:
        thread = _summary_threads.get(session_id)
        if thread is not None and thread.is_alive():
            return
        thread = threading.Thread(
            target=_summarize_pending,
            args=(session_id, db.get_db_path()),
            daemon=True, name=f"summary-{session_id}")
        _summary_threads[session_id] = thread
        thread.start()


def flush_pending_summaries(timeout: float = 10.0) -> bool:
    """منتظر تمام‌شدن خلاصه‌سازهای پس‌زمینه بمان (برای تست و خاموشی).

    True یعنی همه تمام شدند. در مسیر جواب چت صدا زده نمی‌شود.
    """
    with _summary_registry_lock:
        threads = list(_summary_threads.values())
    for thread in threads:
        thread.join(timeout)
    return all(not t.is_alive() for t in threads)


def save_turn(session_id: str, old_memory: dict, messages: list[dict],
              included_count: int, active_plate: str | None = None,
              summarize_async: bool = True) -> dict:
    """بعد از یک دور چت، حافظه سشن را به‌روز کن و ذخیره کن.

    messages: همان لیستی که build_context ساخت و chat_one_turn
    جواب و نتیجه ابزارها را به آن اضافه کرد (درجا عوض شده).
    included_count: عددی که build_context برگرداند.
    active_plate: پلاک خودروی فعلی این دور (از chat_one_turn)؛
    اگر None باشد، پلاک قبلی سشن حفظ می‌شود.

    منطق: تاریخچه کامل = پیام‌های ذخیره‌شده قبلی + پیام‌های جدید این دور.
    از این تاریخچه، چند پیام آخر عیناً می‌مانند و بقیه به خلاصه غلتان
    می‌روند. راوند ۶۶: خلاصه‌سازی پیش‌فرض پس‌زمینه است — پیام‌های
    بیرون‌افتاده در pending ذخیره و نخ خلاصه‌ساز راه می‌افتد تا جواب
    منتظر مدل نماند؛ summarize_async=False (ترمینال) همان رفتار
    همزمان قدیمی است. برمی‌گرداند حافظه ذخیره‌شده را (در حالت
    پس‌زمینه، خلاصه هنوز قبلی است و pending پر است).
    """
    # پیام‌های جدید این دور = همه پیام‌ها به‌جز [system] + [خلاصه؟]
    # + [pending خام؟] + [پنجره قبلی]
    prefix = (1 + (1 if old_memory["summary"] else 0)
              + (1 if old_memory.get("pending") else 0) + included_count)
    new_messages = messages[prefix:]

    full = list(old_memory["recent"]) + list(new_messages)
    recent_new = _trim_to_window(full, config.KEEP_LAST_MESSAGES)
    overflow = full[:len(full) - len(recent_new)] if recent_new else full
    pending = list(old_memory.get("pending") or []) + list(overflow)

    if active_plate is None:
        active_plate = old_memory.get("active_plate", "")

    if pending and not summarize_async:
        summary = _summarize_history(old_memory["summary"], pending)
        save_session(session_id, summary, recent_new, active_plate, pending=[])
        return {"summary": summary, "recent": recent_new,
                "active_plate": active_plate, "pending": []}

    # ذخیره فوری بدون فراخوانی مدل؛ خلاصه در پس‌زمینه به‌روز می‌شود.
    save_session(session_id, old_memory["summary"], recent_new,
                 active_plate, pending=pending)
    if pending:
        _start_summary_worker(session_id)
    return {"summary": old_memory["summary"], "recent": recent_new,
            "active_plate": active_plate, "pending": pending}
