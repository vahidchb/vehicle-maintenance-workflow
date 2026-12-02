"""تنظیمات پروژه — همه کلیدها فقط از فایل .env خوانده می‌شوند.

هیچ کلیدی داخل کد نیست. تو فقط فایل .env را پر می‌کنی.
"""
import os
from dotenv import load_dotenv

load_dotenv()


def get_setting(name: str, default: str = "") -> str:
    """یک تنظیم را از محیط بخوان، اگر نبود مقدار پیش‌فرض را بده."""
    return os.getenv(name, default)


# --- LLM از توکن هاربور (سازگار با OpenAI) ---
# TOKEN_HARBOR_API_KEY: کلیدی که از پنل توکن هاربور گرفتی
# LLM_BASE_URL: آدرس API توکن هاربور، از پنل آن کپی کن
# LLM_MODEL: اسم مدلی که توکن هاربور بهت داده، مثلا gpt-4o-mini
LLM_API_KEY = get_setting("TOKEN_HARBOR_API_KEY") or get_setting("LLM_API_KEY")
LLM_BASE_URL = get_setting("LLM_BASE_URL")
LLM_MODEL = get_setting("LLM_MODEL", "gpt-4o-mini")

# --- ابزار سرچ مقاله ---
TAVILY_API_KEY = get_setting("TAVILY_API_KEY")

# --- LangSmith برای eval و مشاهده ردگیری ---
LANGSMITH_API_KEY = get_setting("LANGSMITH_API_KEY")
LANGSMITH_PROJECT = get_setting("LANGSMITH_PROJECT", "vehicle-maintenance-workflow")

# --- مدیریت توکن ---
# وقتی توکن‌های مکالمه از این عدد بیشتر شد، compaction انجام می‌شود.
# ۹۰۰۰ = پرامپت سیستم (~۴٬۴۰۰) + بلوک تاریخچه پلاک (معمولاً ~۲۰۰–۱٬۰۰۰،
# شلوغ‌ترین پلاک اندازه‌گیری‌شده ۲٬۹۰۴) + خلاصه غلتان (~۳۰۰) + ۴ پیام آخر
# (~۱٬۵۰۰) + حاشیه ~۱٬۰۰۰. بودجه قبلی (۴٬۰۰۰) از خود پرامپت (۵٬۵۱۵)
# کوچک‌تر بود، پس حلقه کوتاه‌کردن کانتکس همیشه همه پیام‌های اخیر را
# می‌انداخت و مدل هیچ سابقه لفظی نمی‌دید. اگر در .env مقدار MAX_TOKENS
# را بگذاری، همان مقدار جای این پیش‌فرض را می‌گیرد.
MAX_TOKENS = int(get_setting("MAX_TOKENS", "9000"))
# در compaction این تعداد پیام آخر دست‌نخورده می‌مانند.
KEEP_LAST_MESSAGES = int(get_setting("KEEP_LAST_MESSAGES", "4"))
# انتخاب پویای ابزار (tool_select.py): فقط ابزارهای لازم هر درخواست
# فرستاده می‌شوند. با off همه ابزارها فرستاده می‌شوند — برای مقایسه
# با/بدون انتخاب (A/B). پیش‌فرض روشن است.
TOOL_SELECTION = get_setting("TOOL_SELECTION", "on")
# بازبینی کوئری گزارش با مدل پیش از اجرا (query_optimizer.py، راوند ۳۴):
# با off مدل کوئری را بازبینی نمی‌کند و همان SQL ساخته‌شده اجرا می‌شود.
QUERY_REVIEW = get_setting("QUERY_REVIEW", "on")


def check_config() -> list[str]:
    """بررسی کن چه چیزی کم است؛ لیست پیام‌های راهنما را برگردان."""
    missing = []
    if not LLM_API_KEY:
        missing.append("TOKEN_HARBOR_API_KEY را در فایل .env بگذار.")
    if not LLM_BASE_URL:
        missing.append("LLM_BASE_URL را در فایل .env بگذار (از پنل توکن هاربور).")
    if not TAVILY_API_KEY:
        missing.append("TAVILY_API_KEY خالی است؛ سرچ مقاله کار نمی‌کند (بقیه چت کار می‌کند).")
    return missing
