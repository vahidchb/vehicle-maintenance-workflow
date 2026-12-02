"""زمان‌سنجی مرحله‌به‌مرحله یک دور چت (تشخیصی — بدون تغییر رفتار).

اجرا (در پوشه پروژه، با venv فعال):
    python scripts\\time_chat_path.py سلام
    python scripts\\time_chat_path.py سلام --plate 123

همان قدم‌های api.chat را با زمان هر قدم چاپ می‌کند: حافظه سشن،
تشخیص پلاک، پرامپت پلاک، ساخت کانتکس، انتخاب ابزار، تماس با مدل،
ذخیره دور، شمارش توکن، به‌روزرسانی کانتکس خودرو. با سشن تازه کار
می‌کند (یک ردیف سشن می‌سازد) و چیزی در جدول‌های کاری تغییر نمی‌دهد.
اگر قدم مدل (ask) چند ثانیه بود ولی جمع دور یک دقیقه شد، گلوگاه
داخل برنامه است؛ اگر ask خودش کند بود، گلوگاه مدل/شبکه است.
"""

import argparse
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from maintenance import chat as chat_mod
from maintenance import session_memory, store, tool_select, vehicle_context
from maintenance.chat import SYSTEM_PROMPT
from maintenance.memory import count_messages_tokens


def timed(label, fn):
    t0 = time.time()
    out = fn()
    print(f"  {label:<28} {time.time() - t0:6.2f}s")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("message", nargs="?", default="سلام")
    ap.add_argument("--plate", default=None)
    args = ap.parse_args()

    print("R29 code (no _registered_plates):",
          not hasattr(tool_select, "_registered_plates"))
    session_id = "timing-" + uuid.uuid4().hex[:8]
    memory = timed("load_session",
                   lambda: session_memory.load_session(session_id))
    if args.plate:
        memory["active_plate"] = args.plate
    plate = timed("detect_plate", lambda: (
        tool_select.detect_plate(args.message) or memory["active_plate"]))
    prompt = timed("system_prompt_for_plate", lambda: (
        vehicle_context.system_prompt_for_plate(SYSTEM_PROMPT, plate)))
    messages, included = timed(
        "build_context",
        lambda: session_memory.build_context(prompt, memory, args.message))
    print(f"  messages: {len(messages)} (included recent: {included})")
    tools = timed("select_tools", lambda: tool_select.select_tools(
        messages, active_plate=memory["active_plate"]))
    print(f"  tools: {len(tools)}")
    t0 = time.time()
    result = chat_mod.chat_one_turn(messages,
                                    active_plate=memory["active_plate"])
    print(f"  {'chat_one_turn (incl. ask)':<28} {time.time() - t0:6.2f}s")
    print("  reply:", (result["reply"] or "")[:120])
    timed("save_turn", lambda: session_memory.save_turn(
        session_id, memory, messages, included,
        active_plate=result["active_plate"]))
    timed("count_tokens", lambda: count_messages_tokens(messages))
    if result["active_plate"]:
        timed("refresh_vehicle_context", lambda: (
            vehicle_context.refresh_vehicle_context(
                result["active_plate"])))


if __name__ == "__main__":
    main()
