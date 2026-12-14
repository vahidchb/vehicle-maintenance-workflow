"""کانتکس هر خودرو — پرامپت بر اساس پلاک (راوند ۱۵).

ایده (از وحید): پرامپت سراسری هاردکد توی chat.py می‌ماند، ولی وقتی
بحث درباره یک پلاک مشخص است، اطلاعات همان خودرو از جدول
`vehicle_context` خوانده می‌شود و به system prompt اضافه می‌شود؛
پس به‌جای تاریخچه همه خودروها، فقط پرامپت و کانتکس همین یک خودرو
فرستاده می‌شود.

دو قانون مهم:
1) این جدول «کانتکس» است، نه کپی پرامپت: کل SYSTEM_PROMPT (۱٬۷۹۵ توکن)
   به‌ازای هر خودرو کپی نمی‌شود — فقط یک بلوک کوتاه (مرحله فعلی،
   خلاصه وضعیت، موارد باز) که موقع هر پیام از اول ساخته می‌شود.
   اگر پرامپت سراسری عوض شود (مثل راوند ۱۴)، هیچ کپی کهنه‌ای نیست.
2) جدول «آخر هر دور» به‌روز می‌شود: refresh_vehicle_context() وضعیت
   را از روی رکوردهای زنده (store + workflow) از اول حساب می‌کند، نه
   از روی حرف مدل؛ پس اگر مرحله خودرو عوض شده باشد (ثبت، تایید، حکم کار)،
   ردیف جدول هم عوض می‌شود. خلاصه وضعیت هم قطعی است (شمارش رکوردها)،
   نه خلاصه مکالمه؛ برای همین همیشه تازه است و فراخوانی اضافه‌ای
   به مدل لازم ندارد.

جریان:
- شروع پیام: system_prompt_for_plate() بلوک خودروی فعال را به
  SYSTEM_PROMPT اضافه می‌کند (فقط برای همین دور؛ در تاریخچه سشن
  ذخیره نمی‌شود، چون پیام system در save_turn کنار گذاشته می‌شود).
  بلاک دو بخش است: خلاصه (مرحله + موارد باز) و بعدش تاریخچه کامل
  همان پلاک (راوند ۲۵) — هر رکورد یک خط، با سقف ردیف/توکن.
- آخر دور: chat_one_turn() و تایید مودال، refresh_vehicle_context()
  را برای پلاک فعال صدا می‌زنند.
- پلاک ناشناس (هنوز ثبت نشده) ردیفی نمی‌گیرد و بلوکی ندارد.
"""
import json
import re
from datetime import datetime, timezone

from . import db, store, workflow
from .memory import count_tokens

# سربرگ بلوک خودرو در system prompt.
BLOCK_HEADER = "[اطلاعات خودروی فعال]"

# سقف بودجه بلاک تاریخچه (راوند ۲۵): اگر ردیف‌ها یا توکن‌ها از سقف
# رد شدند، قدیمی‌ترین‌ها حذف می‌شوند و آخر بلوک گفته می‌شود چند ردیف
# قدیمی‌تر نمایش داده نشد. داده وحید نهایت ~۱۰ ارزیابی در هر پلاک
# دارد، پس «کامل» واقعاً کامل است؛ سقف فقط برای پلاک‌های بیمارگونه است.
HISTORY_MAX_ROWS = 100
HISTORY_MAX_TOKENS = 4000
HISTORY_HEADER = "[تاریخچه کامل خودروی فعال]"


def _load_open_items(raw) -> list[dict]:
    """متن JSON موارد باز را بخوان؛ اگر خراب بود، لیست خالی برگردان."""
    try:
        items = json.loads(raw or "[]")
    except (ValueError, TypeError):
        return []
    return items if isinstance(items, list) else []


def load_vehicle_context(plate: str) -> dict | None:
    """ردیف کانتکس یک پلاک را بخوان؛ اگر نبود None برگردان.

    راوند ۵۱: ردیف با equipment_id کلید خورده؛ پلاک دم در به تجهیز
    resolve و موقع خواندن با JOIN برگردانده می‌شود (DTO مثل قبل).
    """
    vehicle = store.get_vehicle(plate)
    if vehicle is None:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT vc.equipment_id AS equipment_id, e.plate AS plate,"
            " e.name AS vehicle_name,"
            " vc.stage AS stage, vc.summary AS summary,"
            " vc.open_items AS open_items,"
            " vc.prompt_override AS prompt_override,"
            " vc.updated_at AS updated_at"
            " FROM vehicle_context vc"
            " JOIN equipment e ON e.tracking = vc.equipment_id"
            " WHERE vc.equipment_id = ?",
            (vehicle["tracking"],),
        ).fetchone()
    if row is None:
        return None
    return {
        "equipment_id": row["equipment_id"],
        "plate": row["plate"],
        "vehicle_name": row["vehicle_name"] or "",
        "stage": row["stage"] or "",
        "summary": row["summary"] or "",
        "open_items": _load_open_items(row["open_items"]),
        "prompt_override": row["prompt_override"] or "",
        "updated_at": row["updated_at"] or "",
    }


def _open_items_for_plate(plate: str) -> list[dict]:
    """چیزهای «باز» یک خودرو را از روی رکوردهای زنده حساب کن.

    - خرابی بدون درخواست و بدون تاییدیه در انتظار → باز است.
    - درخواست «در انتظار تایید» (قدیمی) یا «تایید شده» بدون حکم کار
      → باز است (تایید مودال درخواست را تایید می‌کند؛ قدم بعدی حکم کار).
    - تاییدیه در انتظار (مودال تایید باز است) → باز است.
    ترتیب: اول خرابی‌ها، بعد درخواست‌ها، بعد تاییدیه‌ها.

    همه خواندن‌ها برای همین یک پلاک‌اند (ایندکس پلاک + جدول کوچک
    تاییدیه‌ها)؛ قبلاً سه جدول کامل خوانده می‌شدند (راوند ۲۹).
    """
    requests = store.requests_for_plate(plate)
    pending = [p for p in store.list_pending_confirmations() if p["plate"] == plate]
    requested_faults: set[str] = set()
    for request in requests:
        requested_faults.update(store.fault_ids_for_request(request["tracking"]))
    pending_faults: set[str] = set()
    for confirmation in pending:
        pending_faults.update(confirmation.get("fault_ids") or [])
        if confirmation.get("fault_id"):
            pending_faults.add(confirmation["fault_id"])

    items: list[dict] = []
    for fault in store.open_faults_for_plate(plate):
        if fault["tracking"] in requested_faults or fault["tracking"] in pending_faults:
            continue
        items.append({
            "kind": "fault",
            "tracking": fault["tracking"],
            "text": f"{fault['description']} (بدون درخواست تعمیراتی)",
        })
    for request in requests:
        if request["status"] == "در انتظار تایید":
            items.append({
                "kind": "request",
                "tracking": request["tracking"],
                "text": "در انتظار تایید است",
            })
        elif request["status"] == "تایید شده":
            orders = [w for w in store.work_orders_for_request(request["tracking"])
                      if w.get("status") != "لغو شده"]
            if not orders:
                items.append({
                    "kind": "request",
                    "tracking": request["tracking"],
                    "text": "تایید شده؛ در انتظار حکم کار است",
                })
        elif request["status"] == "در حال انجام":
            # راوند ۵۴: تا اتمام همه حکم‌هایش باز است.
            open_orders = [w for w in store.work_orders_for_request(request["tracking"])
                           if w.get("status") not in ("بسته شده", "لغو شده")]
            unassigned = store.unassigned_faults_for_request(request["tracking"])
            parts = []
            if open_orders:
                parts.append("حکم کارهای باز: "
                             + "، ".join(w["tracking"] for w in open_orders))
            if unassigned:
                parts.append("خرابی بدون حکم کار: "
                             + "، ".join(f["tracking"] for f in unassigned))
            items.append({
                "kind": "request",
                "tracking": request["tracking"],
                "text": "در حال انجام است"
                        + ("؛ " + "؛ ".join(parts) if parts else ""),
            })
    for confirmation in pending:
        label = confirmation["fault"] or confirmation["description"] or "خرابی"
        items.append({
            "kind": "confirmation",
            "tracking": confirmation["confirmation_id"],
            "text": f"تاییدیه در انتظار برای {label} (مودال تایید باز است)",
        })
    return items


def _summary_for_plate(plate: str, vehicle: dict) -> str:
    """خلاصه وضعیت خودرو در یک خط — قطعی، از شمارش رکوردها.

    مثال: «سمند LX؛ یگان اصفهان؛ آمادگی فعلی: ۲۹٪ · غیر عملیاتی؛ ۲ ارزیابی، ۲ خرابی، ۱ درخواست
    (۱ در انتظار تایید)، ۰ حکم کار.»
    مرحله اینجا تکرار نمی‌شود (خط جدای خودش را در بلوک دارد).
    راوند ۱۶: بازدید جدا حذف شد — شمارش بازدید دیگر نیست.
    راوند ۱۷: یگان فعلی خودرو هم در خلاصه می‌آید (یا «بدون یگان»).
    راوند ۱۹: آمادگی فعلی (درصد و وضعیت آخرین ارزیابی) هم در خلاصه می‌آید.
    راوند ۲۹: شمارش‌ها با COUNT(*) ایندکس‌دار همان پلاک‌اند؛ قبلاً چهار
    جدول کامل خوانده می‌شدند.
    """
    counts = store.plate_counts(plate)
    evaluations = counts["evaluations"]
    faults = counts["faults"]
    requests = counts["requests"]
    orders = counts["work_orders"]
    pending_count = counts["pending_requests"]
    unit_name = (vehicle.get("unit_name") or "").strip()
    # نام یگان خودش «یگان اصفهان» است؛ پیشوند دوباره نگذار («یگان یگان اصفهان» نشود).
    unit_text = unit_name if unit_name else "بدون یگان"
    latest = store.latest_readiness_for_plate(plate)
    if latest:
        readiness_text = (f"آمادگی فعلی: {latest['readiness']}٪ · "
                          f"{latest['status']}؛ ")
    else:
        readiness_text = "بدون ارزیابی؛ آمادگی مشخص نیست؛ "
    return (
        f"{vehicle['name']}؛ {unit_text}؛ {readiness_text}"
        f"{evaluations} ارزیابی، "
        f"{faults} خرابی، {requests} درخواست"
        + (f" ({pending_count} در انتظار تایید)" if pending_count else "")
        + f"، {orders} حکم کار."
    )


def refresh_vehicle_context(plate: str) -> dict | None:
    """کانتکس یک خودرو را از روی رکوردهای زنده از اول بساز و ذخیره کن.

    آخر هر دور صدا زده می‌شود؛ اگر مرحله خودرو عوض شده باشد، ردیف
    جدول هم عوض می‌شود. prompt_override قبلی حفظ می‌شود (پاک نمی‌شود).
    پلاک ناشناس (تجهیز ثبت نشده) ردیفی نمی‌گیرد و None برمی‌گرداند.
    صدا زدن دوباره‌اش بی‌ضرر است (همان مقدار را دوباره می‌نویسد).
    """
    plate = (plate or "").strip()
    if not plate:
        return None
    vehicle = store.get_vehicle(plate)
    if vehicle is None:
        return None
    plate = vehicle["plate"]
    stage_info = workflow.current_stage(plate)
    existing = load_vehicle_context(plate)
    row = {
        "equipment_id": vehicle["tracking"],
        "plate": plate,
        "stage": stage_info["stage_name"],
        "summary": _summary_for_plate(plate, vehicle),
        "open_items": _open_items_for_plate(plate),
        "prompt_override": existing["prompt_override"] if existing else "",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    with db.lock:
        with db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO vehicle_context"
                " (equipment_id, stage, summary, open_items,"
                "  prompt_override, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    row["equipment_id"],
                    row["stage"],
                    row["summary"],
                    json.dumps(row["open_items"], ensure_ascii=False),
                    row["prompt_override"],
                    row["updated_at"],
                ),
            )
    return row


def set_prompt_override(plate: str, text: str) -> bool:
    """دستور اضافه مخصوص یک خودرو را بگذار (خالی یعنی حذف).

    اول refresh می‌کند تا ردیف باشد، بعد فقط همین ستون را عوض می‌کند.
    اگر خودرو ثبت نشده باشد، False برمی‌گرداند.
    """
    vehicle = store.get_vehicle(plate)
    if vehicle is None:
        return False
    refresh_vehicle_context(vehicle["plate"])
    with db.lock:
        with db.connect() as conn:
            conn.execute(
                "UPDATE vehicle_context SET prompt_override = ?, updated_at = ?"
                " WHERE equipment_id = ?",
                (
                    (text or "").strip(),
                    datetime.now(timezone.utc).isoformat(),
                    vehicle["tracking"],
                ),
            )
    return True


def build_vehicle_block(plate: str) -> str:
    """بلوک کوتاه کانتکس یک خودرو را بساز؛ اگر ردیفی نبود، رشته خالی.

    بلوک فقط از ردیف جدول خوانده می‌شود (به‌علاوه نام خودرو از equipment)؛
    چیزی از تاریخچه سشن داخلش نیست.
    """
    context = load_vehicle_context(plate)
    if context is None:
        return ""
    name = context.get("vehicle_name") or ""
    lines = [BLOCK_HEADER]
    lines.append(f"خودرو: {name} (پلاک {context['plate']})" if name
                 else f"خودرو: پلاک {context['plate']}")
    if context["stage"]:
        lines.append(f"مرحله فعلی: {context['stage']}")
    if context["summary"]:
        lines.append(f"وضعیت: {context['summary']}")
    if context["open_items"]:
        lines.append("موارد باز:")
        for item in context["open_items"]:
            lines.append(f"- {item.get('tracking', '')} {item.get('text', '')}".strip())
    if context["prompt_override"]:
        lines.append(f"دستور اضافه مخصوص این خودرو: {context['prompt_override']}")
    return "\n".join(lines)


def _short(text, limit: int = 60) -> str:
    """شرح را کوتاه کن تا هر رکورد یک خط بماند."""
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def _evaluation_note(ev: dict) -> str:
    """یادداشت ارزیابی را برگردان — بدون متن‌های خودکار تکراری.

    خلاصه‌های خودکار («ارزیابی <تاریخ>؛ N خرابی»، «ارزیابی بدون خرابی»)
    چیزی جز شمارش خرابی‌ها نمی‌گویند و خرابی‌ها همین پایین فهرست
    شده‌اند؛ پس حذف می‌شوند. خلاصه سیستمی فقط لینک حکم کارش را نگه
    می‌دارد («سیستمی (WO-...)»). یادداشت کاربر و خلاصه‌های دستی می‌مانند.
    """
    note = _short(ev.get("note"), 40)
    if note:
        return note
    summary = str(ev.get("summary") or "")
    system = re.search(r"ارزیابی سیستمی پس از بسته شدن حکم کار (WO-\S+)", summary)
    if system:
        return f"سیستمی ({system.group(1)})"
    if re.match(r"^ارزیابی \d{4}/\d{2}/\d{2}؛ \d+ خرابی$", summary):
        return ""
    if summary.strip() == "ارزیابی بدون خرابی":
        return ""
    return _short(summary, 40)


def _evaluation_line(ev: dict) -> str:
    note = _evaluation_note(ev)
    line = (f"{ev.get('tracking', '')} | {ev.get('date', '')} | "
            f"{ev.get('subsystem', '')} | آمادگی {ev.get('readiness')}٪ | "
            f"{ev.get('status', '')}")
    return line + (f" | {note}" if note else "")


def _fault_line(fault: dict) -> str:
    line = (f"{fault.get('tracking', '')} | {fault.get('evaluation_id', '')} | "
            f"{fault.get('subsystem', '')} | {_short(fault.get('description'))} | "
            f"{fault.get('severity', '')} | تاثیر {fault.get('impact')} | "
            f"{fault.get('status', '')}")
    return line


def _request_line(req: dict) -> str:
    line = (f"{req.get('tracking', '')} | {req.get('evaluation_id', '')} | "
            f"{req.get('status', '')} | {req.get('date', '')}")
    description = _short(req.get("description"))
    return line + (f" | {description}" if description else "")


def _work_order_line(wo: dict) -> str:
    dates = str(wo.get("date", "") or "")
    if wo.get("end_date"):
        dates += f" تا {wo['end_date']}"
    return (f"{wo.get('tracking', '')} | {wo.get('request_id', '')} | "
            f"{wo.get('shop', '')} | {wo.get('status', '')} | {dates}")


def _inspection_line(insp: dict) -> str:
    line = f"{insp.get('tracking', '')} | {insp.get('subsystem', '')}"
    note = _short(insp.get("note"))
    return line + (f" | {note}" if note else "")


def build_plate_history_block(plate: str, max_rows: int = HISTORY_MAX_ROWS,
                              max_tokens: int = HISTORY_MAX_TOKENS) -> str:
    """بلوک فشرده تاریخچه کامل یک پلاک؛ اگر پلاک ناشناس بود، رشته خالی.

    سربرگ تعدادهای کل تاریخچه را دارد و بعد هر بخش (ارزیابی‌ها،
    خرابی‌ها، درخواست‌ها، حکم‌کارها، بازدیدها) با یک خط برای هر رکورد
    و فقط فیلدهای کلیدی می‌آید — بدون extra_data. اگر ردیف‌ها یا
    توکن‌ها از سقف رد شدند، قدیمی‌ترین‌ها حذف می‌شوند و آخر بلوک
    گفته می‌شود چند ردیف قدیمی‌تر نمایش داده نشد.
    """
    history = store.vehicle_history(plate)
    if history is None:
        return ""
    plate = history["vehicle"]["plate"]
    sections = [
        ("ارزیابی‌ها:", [_evaluation_line(r) for r in history.get("evaluations", [])]),
        ("خرابی‌ها:", [_fault_line(r) for r in history.get("faults", [])]),
        ("درخواست‌ها:", [_request_line(r) for r in history.get("requests", [])]),
        ("حکم‌کارها:", [_work_order_line(r) for r in history.get("work_orders", [])]),
        ("بازدیدها:", [_inspection_line(r) for r in history.get("inspections", [])]),
    ]
    total_rows = sum(len(lines) for _, lines in sections)
    # خط‌ها به ترتیب نمایش (قدیمی به جدید در هر بخش)؛ برای سقف،
    # قدیمی‌ترین‌ها از اول حذف می‌شوند تا جدیدترین‌ها بمانند.
    flat: list[tuple[str, str]] = [(title, line) for title, lines in sections for line in lines]
    dropped = 0
    if len(flat) > max_rows:
        dropped = len(flat) - max_rows
        flat = flat[dropped:]
    header = (f"{HISTORY_HEADER}\nتاریخچه کامل پلاک {plate} — "
              f"{len(history.get('evaluations', []))} ارزیابی، "
              f"{len(history.get('faults', []))} خرابی، "
              f"{len(history.get('requests', []))} درخواست، "
              f"{len(history.get('work_orders', []))} حکم کار")
    while flat and count_tokens(_render_history(header, flat, dropped)) > max_tokens:
        # هر بار یک‌چهارم خط‌های باقی‌مانده (دست‌کم یکی) را از اول بردار.
        chunk = max(1, len(flat) // 4)
        dropped += chunk
        flat = flat[chunk:]
    return _render_history(header, flat, dropped)


def _render_history(header: str, flat: list[tuple[str, str]], dropped: int) -> str:
    """خط‌های (عنوان بخش، خط) را با سربرگ بخش‌ها به متن بلوک تبدیل کن."""
    lines = [header]
    current_title = None
    for title, line in flat:
        if title != current_title:
            lines.append(title)
            current_title = title
        lines.append(f"- {line}")
    if dropped:
        lines.append(f"… و {dropped} ردیف قدیمی‌تر نمایش داده نشد.")
    return "\n".join(lines)


# قانون بلوک تاریخچه (راوند ۶۳): پیام «نشان بده» درباره یک رکورد مشخص
# (شماره رهگیری + فعل دیدن/جستجو/گزارش، بدون فعل ثبت/تغییر) تاریخچه
# کامل خودرو را لازم ندارد — خود رکورد با ابزار خوانده می‌شود و بلوک
# خلاصه کانتکس می‌ماند. پیام ثبت/روال مثل قبل تاریخچه کامل را می‌گیرد.
_SHOW_VERBS = ("نشان", "نشون", "نمایش", "ببین", "بیار", "بده", "بگو",
               "جستجو", "پیدا", "گزارش")
_MUTATION_VERBS = ("ثبت", "اضافه", "حذف", "پاک", "ویرایش", "اصلاح",
                   "تغییر", "عوض", "تایید", "رد", "ببند", "لغو", "صادر",
                   "ادامه", "بساز", "ایجاد")
_TRACKING_CODE_RE = re.compile(
    r"\b(?:EQ|EV|FLT|REQ|WO|FB|GRG|PER)-\d+\b", re.IGNORECASE)


def wants_history_block(user_text: str | None) -> bool:
    """آیا این پیام بلوک تاریخچه کامل خودرو را لازم دارد؟ (راوند ۶۳)"""
    text = (user_text or "").replace("\u200c", "")
    if not _TRACKING_CODE_RE.search(text):
        return True
    if any(verb in text for verb in _MUTATION_VERBS):
        return True
    return not any(verb in text for verb in _SHOW_VERBS)


def system_prompt_for_plate(base_prompt: str, plate: str | None,
                            user_text: str | None = None) -> str:
    """پرامپت سراسری + بلوک خودروی فعال (فقط برای همین دور).

    اگر پلاک نبود یا ردیف کانتکس نداشت، همان پرامپت سراسری برمی‌گردد؛
    پس برای بحث‌های غیرخودرویی هیچ توکن اضافه‌ای فرستاده نمی‌شود.
    تاریخچه کامل فقط برای همان پلاکی می‌آید که بلاک خلاصه برایش
    ساخته شده (راوند ۲۵) و بعد از بلاک خلاصه قرار می‌گیرد.
    """
    block = build_vehicle_block(plate or "")
    if not block:
        return base_prompt
    if not wants_history_block(user_text):
        return f"{base_prompt}\n\n{block}\n"
    history = build_plate_history_block(plate or "")
    if history:
        return f"{base_prompt}\n\n{block}\n\n{history}\n"
    return f"{base_prompt}\n\n{block}\n"
