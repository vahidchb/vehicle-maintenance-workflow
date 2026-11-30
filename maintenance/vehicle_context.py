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
- آخر دور: chat_one_turn() و تایید مودال، refresh_vehicle_context()
  را برای پلاک فعال صدا می‌زنند.
- پلاک ناشناس (هنوز ثبت نشده) ردیفی نمی‌گیرد و بلوکی ندارد.
"""
import json
from datetime import datetime, timezone

from . import db, store, workflow

# سربرگ بلوک خودرو در system prompt.
BLOCK_HEADER = "[اطلاعات خودروی فعال]"


def _load_open_items(raw) -> list[dict]:
    """متن JSON موارد باز را بخوان؛ اگر خراب بود، لیست خالی برگردان."""
    try:
        items = json.loads(raw or "[]")
    except (ValueError, TypeError):
        return []
    return items if isinstance(items, list) else []


def load_vehicle_context(plate: str) -> dict | None:
    """ردیف کانتکس یک پلاک را بخوان؛ اگر نبود None برگردان."""
    plate = (plate or "").strip()
    if not plate:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT plate, stage, summary, open_items, prompt_override, updated_at"
            " FROM vehicle_context WHERE plate = ?",
            (plate,),
        ).fetchone()
    if row is None:
        return None
    return {
        "plate": row["plate"],
        "stage": row["stage"] or "",
        "summary": row["summary"] or "",
        "open_items": _load_open_items(row["open_items"]),
        "prompt_override": row["prompt_override"] or "",
        "updated_at": row["updated_at"] or "",
    }


def _open_items_for_plate(plate: str) -> list[dict]:
    """چیزهای «باز» یک خودرو را از روی رکوردهای زنده حساب کن.

    - خرابی بدون درخواست و بدون تاییدیه در انتظار → باز است.
    - درخواست با وضعیت «در انتظار تایید» → باز است.
    - تاییدیه در انتظار (مودال تایید باز است) → باز است.
    ترتیب: اول خرابی‌ها، بعد درخواست‌ها، بعد تاییدیه‌ها.
    """
    requests = [r for r in store.list_requests() if r["plate"] == plate]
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
    for fault in store.list_faults():
        if fault["plate"] != plate:
            continue
        # فقط خرابی‌های باز، «باز» حساب می‌شوند؛ «رفع شده» و
        # «منتقل شده» تاریخچه‌اند، نه کار باز.
        if fault.get("status", "باز") != "باز":
            continue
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
    """
    evaluations = [e for e in store.list_evaluations() if e["plate"] == plate]
    faults = [f for f in store.list_faults() if f["plate"] == plate]
    requests = [r for r in store.list_requests() if r["plate"] == plate]
    orders = [w for w in store.list_work_orders() if w["plate"] == plate]
    pending_count = sum(1 for r in requests if r["status"] == "در انتظار تایید")
    unit_name = (vehicle.get("unit_name") or "").strip()
    # نام یگان خودش «یگان اصفهان» است؛ پیشوند دوباره نگذار («یگان یگان اصفهان» نشود).
    unit_text = unit_name if unit_name else "بدون یگان"
    latest = store.latest_readiness_by_plate().get(plate, {})
    if latest:
        readiness_text = (f"آمادگی فعلی: {latest['readiness']}٪ · "
                          f"{latest['status']}؛ ")
    else:
        readiness_text = "بدون ارزیابی؛ آمادگی مشخص نیست؛ "
    return (
        f"{vehicle['name']}؛ {unit_text}؛ {readiness_text}"
        f"{len(evaluations)} ارزیابی، "
        f"{len(faults)} خرابی، {len(requests)} درخواست"
        + (f" ({pending_count} در انتظار تایید)" if pending_count else "")
        + f"، {len(orders)} حکم کار."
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
    stage_info = workflow.current_stage(plate)
    existing = load_vehicle_context(plate)
    row = {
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
                " (plate, stage, summary, open_items, prompt_override, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    row["plate"],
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
    plate = (plate or "").strip()
    if store.get_vehicle(plate) is None:
        return False
    refresh_vehicle_context(plate)
    with db.lock:
        with db.connect() as conn:
            conn.execute(
                "UPDATE vehicle_context SET prompt_override = ?, updated_at = ?"
                " WHERE plate = ?",
                (
                    (text or "").strip(),
                    datetime.now(timezone.utc).isoformat(),
                    plate,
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
    vehicle = store.get_vehicle(context["plate"])
    name = vehicle["name"] if vehicle else ""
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


def system_prompt_for_plate(base_prompt: str, plate: str | None) -> str:
    """پرامپت سراسری + بلوک خودروی فعال (فقط برای همین دور).

    اگر پلاک نبود یا ردیف کانتکس نداشت، همان پرامپت سراسری برمی‌گردد؛
    پس برای بحث‌های غیرخودرویی هیچ توکن اضافه‌ای فرستاده نمی‌شود.
    """
    block = build_vehicle_block(plate or "")
    if not block:
        return base_prompt
    return f"{base_prompt}\n\n{block}\n"
