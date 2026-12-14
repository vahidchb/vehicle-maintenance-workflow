"""ابزارها (Tools) — کاری که مدل خودش نمی‌تواند انجام دهد.

ابزارها فقط «درِ ورودی» مدل به workflow هستند:
خودِ قانون ترتیب قدم‌ها در workflow.py است، نه اینجا.
مدل وقتی لازم بداند، خودش این ابزارها را صدا می‌زند.

راوند ۱۶ (۲۴ ابزار): بازدید جدا حذف شد (ارزیابی همان بازدید است)،
درخواست چندخرابی شد، و یگان/بانک خرابی/تعمیرگاه/پرسنل/تعمیرکار
و قطعه حکم کار و بستن حکم کار اضافه شدند.
"""
import json
import threading

from . import config, deletion, editing, report_builder, reports, store, workflow
from .plates import normalize_plate

# معرفی ابزارها به مدل، با فرمت OpenAI function calling
# extra (در ابزارهای ثبت): دیتای اضافی که کاربر گفته ولی فیلد ندارد؛
# دیکشنری تخت رشته→رشته، مثلا {"رنگ": "سفید"}
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "register_equipment",
            "description": "یک خودرو/تجهیز جدید را با شماره پلاک وارد سیستم کن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "plate": {"type": "string", "description": "شماره پلاک، مثلا '12ب345 ایران 67'"},
                    "name": {"type": "string", "description": "نام خودرو، مثلا 'پراید'"},
                    "kind": {"type": "string", "description": "نوع تجهیز، مثلا 'سواری'"},
                    "unit": {"type": "string", "description": "نام یگان، مثلا 'یگان اصفهان' — اجباری است؛ اگر کاربر نگفت، اول ازش بپرس"},
                    "extra": {"type": "object", "description": "دیتای اضافی بدون فیلد، مثلا {'رنگ': 'سفید'}"},
                },
                "required": ["plate", "name", "unit"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_equipment_unit",
            "description": "یگان یک تجهیز ثبت‌شده را عوض کن (مثلا وقتی خودرو به یگان دیگری منتقل می‌شود). شماره رهگیری خودرو عوض نمی‌شود.",
            "parameters": {
                "type": "object",
                "properties": {
                    "plate": {"type": "string", "description": "شماره پلاک خودرو"},
                    "unit": {"type": "string", "description": "نام یگان جدید، مثلا 'یگان تهران'"},
                },
                "required": ["plate", "unit"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_equipment_plate",
            "description": "پلاک یک تجهیز ثبت‌شده را به قالب رسمی ایران عوض کن (مثلا پلاک بدفرم «123» را به «12ب345-11» تبدیل کن). پلاک واقعی را فقط کاربر می‌داند؛ اگر پلاک تازه را نگفت، اول ازش بپرس و هرگز حدس نزن. پلاک تازه باید رسمی و یکتا باشد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "old_plate": {"type": "string", "description": "پلاک فعلی خودرو، مثلا '123'"},
                    "new_plate": {"type": "string", "description": "پلاک تازه به قالب رسمی، مثلا '12ب345-11'"},
                },
                "required": ["old_plate", "new_plate"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "assign_random_official_plates",
            "description": "به همه تجهیزهایی که پلاکشان به قالب رسمی ایران نیست، یک پلاک رسمی رندوم یکتا بده (مثلا «123» می‌شود «12ب345-11»). فقط وقتی کاربر صریحاً «رندوم» خواست صدا بزن؛ پلاک واقعی را هرگز حدس نزن — پلاک‌های رندوم موقت‌اند و بعداً با update_equipment_plate به پلاک واقعی قابل اصلاح‌اند.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_vehicle",
            "description": ("یک خودرو را با پلاک یا نام جستجو کن؛ مرحله فعلی workflow آن را هم نشان می‌دهد. "
                            "اگر پلاک کامل را بدهی فقط همان خودرو برمی‌گردد."),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "پلاک یا نام خودرو"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_evaluation",
            "description": "برای یک خودرو ارزیابی ثبت کن (ارزیابی همان بازدید است). ارزیابی می‌تواند بدون خرابی باشد. خلاصه، توضیح و تاریخ همه اختیاری‌اند و نباید برایشان از کاربر بپرسی؛ «ارزیابی ثبت کن» کافی است و تاریخ پیش‌فرض امروز است.",
            "parameters": {
                "type": "object",
                "properties": {
                    "plate": {"type": "string", "description": "شماره پلاک خودرو"},
                    "subsystem": {"type": "string", "description": "زیرمجموعه، مثلا 'موتور' یا 'چرخ' — اختیاری است؛ اگر کاربر نگفت خالی بگذار"},
                    "summary": {"type": "string", "description": "خلاصه ارزیابی — اختیاری است؛ اگر کاربر نگفت خالی بگذار و نپرس"},
                    "note": {"type": "string", "description": "توضیح ارزیابی — اختیاری است"},
                    "date": {"type": "string", "description": "تاریخ شمسی «YYYY/MM/DD» — اختیاری است؛ اگر ندادی امروز می‌خورد"},
                    "extra": {"type": "object", "description": "دیتای اضافی بدون فیلد"},
                },
                "required": ["plate"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_fault",
            "description": "یک خرابی برای یک ارزیابی ثبت کن — فقط روی آخرین ارزیابی خودرو. شرح کوتاه کاربر کافی است؛ علت یا جزئیات لازم نیست. اول باید ارزیابی ثبت شده باشد. مشابه خرابی اول در بانک خرابی جستجو می‌شود؛ اگر نبود در بانک ثبت می‌شود. دسته خرابی (severity) و تاثیرش (impact) را خودت از روی شرح قضاوت کن: «عملیاتی» تاثیر ناچیز روی عملکرد (خط و خش، چراغ راهنما)، «عملیاتی مشروط» تا حدی خطرناک و با شرط قابل استفاده (نشتی کم، صدای غیرعادی)، «غیر عملیاتی» کلا غیرقابل استفاده و حتما باید رفع شود (ترمز نمی‌گیرد، موتور روشن نمی‌شود). تاثیر را از روی اینکه خرابی روی کدام جزء است تعیین کن: جزء حیاتی (ترمز، فرمان، گیربکس، موتور) تاثیر زیاد، جزء کم‌اهمیت (چراغ، بوق، بدنه) تاثیر کم.",
            "parameters": {
                "type": "object",
                "properties": {
                    "evaluation_id": {"type": "string", "description": "شماره رهگیری ارزیابی، مثلا 'EV-001'"},
                    "description": {"type": "string", "description": "شرح کوتاه خرابی، همان‌طور که کاربر گفت"},
                    "subsystem": {"type": "string", "description": "زیرمجموعه، مثلا 'موتور' — اختیاری است؛ اگر کاربر نگفت خالی بگذار"},
                    "severity": {"type": "string", "enum": ["عملیاتی", "عملیاتی مشروط", "غیر عملیاتی"], "description": "دسته خرابی از روی تاثیرش روی عملکرد — قضاوت تو، نه حرف کاربر"},
                    "impact": {"type": "integer", "minimum": 0, "maximum": 100, "description": "چند درصد از آمادگی کم شود (۰ تا ۱۰۰) — قضاوت تو از روی اهمیت جزء خراب: حیاتی زیاد، کم‌اهمیت کم"},
                    "bank_id": {"type": "string", "description": "شناسه دقیق ردیف بانک خرابی انتخاب‌شده، مثلا FB-001؛ اگر از بانک انتخاب نشده خالی بگذار"},
                    "extra": {"type": "object", "description": "دیتای اضافی بدون فیلد"},
                },
                "required": ["evaluation_id", "description", "severity", "impact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_fault_bank",
            "description": "در بانک خرابی جستجو کن: خرابی‌های ثبت‌شده یک خودرو (و زیرمجموعه‌اش) را با عنوان یا کلمه نشان می‌دهد. وقتی کاربر خرابی را می‌گوید یا می‌خواهد خرابی‌های یک خودرو را ببیند و انتخاب کند، از این استفاده کن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "کلمه یا عنوان خرابی، مثلا 'سیلندر' — خالی یعنی همه"},
                    "vehicle_name": {"type": "string", "description": "نام خودرو، مثلا 'سمند LX' — اختیاری است"},
                    "subsystem": {"type": "string", "description": "زیرمجموعه، مثلا 'موتور' — اختیاری است"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_repair_request",
            "description": "برای یک ارزیابی، درخواست تعمیراتی آماده کن. درخواست مستقیم ثبت نمی‌شود؛ اول پنجره تایید برای کاربر باز می‌شود تا تجهیز و خرابی‌ها را تایید یا رد کند. اگر خرابی‌ها را ندادی، همه خرابی‌های باز ارزیابی وصل می‌شوند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "evaluation_id": {"type": "string", "description": "شماره رهگیری ارزیابی، مثلا 'EV-001'"},
                    "fault_ids": {"type": "array", "items": {"type": "string"}, "description": "لیست شماره رهگیری خرابی‌ها، مثلا ['FLT-001', 'FLT-002'] — اختیاری است"},
                    "description": {"type": "string", "description": "شرح درخواست"},
                    "date": {"type": "string", "description": "تاریخ شمسی «YYYY/MM/DD» — اختیاری است؛ اگر ندادی امروز می‌خورد"},
                    "extra": {"type": "object", "description": "دیتای اضافی بدون فیلد"},
                },
                "required": ["evaluation_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "approve_request",
            "description": "یک درخواست تعمیراتی را تایید کن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "string", "description": "شماره رهگیری درخواست، مثلا 'REQ-001'"},
                },
                "required": ["request_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reject_request",
            "description": "یک درخواست تعمیراتی را رد کن. فقط وقتی می‌شود رد کرد که حکم کار بازی نداشته باشد؛ اگر حکم کار باز دارد اول باید آن حکم کار را لغو کرد. بعد از رد، خرابی‌هایش باز می‌مانند و می‌شود ارزیابی تازه ثبت کرد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "string", "description": "شماره رهگیری درخواست، مثلا 'REQ-001'"},
                    "reason": {"type": "string", "description": "دلیل رد کردن — اختیاری است؛ اگر کاربر گفت ذخیره‌اش کن"},
                },
                "required": ["request_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_work_order",
            "description": "یک حکم کار باز را لغو کن. حکم کار بسته‌شده را نمی‌شود لغو کرد. بعد از لغو، درخواست تاییدشده می‌ماند و می‌شود حکم کار تازه ثبت کرد یا درخواست را رد کرد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                    "reason": {"type": "string", "description": "دلیل لغو کردن — اختیاری است؛ اگر کاربر گفت ذخیره‌اش کن"},
                },
                "required": ["work_order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_work_order",
            "description": "برای یک درخواست تاییدشده یا در حال انجام، صدور حکم کار را شروع کن: مودال گروه‌بندی خرابی‌ها باز می‌شود و کاربر خودش انتخاب می‌کند هر دسته خرابی در کدام حکم کار مشترک باشد؛ صدور واقعی با دکمه «تبدیل به حکم کار» در همان مودال است. تعمیرگاه اختیاری است و اگر کاربر گفت، پیش‌فرض گروه اول مودال می‌شود؛ برای تعمیرگاه نپرس.",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "string", "description": "شماره رهگیری درخواست تاییدشده، مثلا 'REQ-001'"},
                    "garage": {"type": "string", "description": "نام تعمیرگاه، مثلا 'شهید همت' — اختیاری است؛ اگر کاربر نگفت خالی بگذار"},
                    "date": {"type": "string", "description": "تاریخ شمسی «YYYY/MM/DD» — اختیاری است؛ اگر ندادی امروز می‌خورد"},
                    "extra": {"type": "object", "description": "دیتای اضافی بدون فیلد"},
                },
                "required": ["request_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_mechanic_to_work_order",
            "description": "یک تعمیرکار را با ساعت عادی و اضافه‌کاری‌اش به حکم کار اضافه کن. فقط تعمیرکاران همان تعمیرگاه مجازند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                    "personnel": {"type": "string", "description": "کد پرسنلی (PER-001) یا نام تعمیرکار"},
                    "hours_normal": {"type": "number", "minimum": 0, "description": "ساعت عادی کار؛ عدد نامنفی"},
                    "hours_overtime": {"type": "number", "minimum": 0, "description": "ساعت اضافه‌کاری؛ عدد نامنفی"},
                },
                "required": ["work_order_id", "personnel"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_part_to_work_order",
            "description": "یک قطعه را دستی به حکم کار اضافه کن (نام + تعداد + قیمت واحد). بدون کنترل موجودی انبار.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                    "part_name": {"type": "string", "description": "نام قطعه، مثلا 'واشر سرسیلندر'"},
                    "quantity": {"type": "number", "exclusiveMinimum": 0, "description": "تعداد — باید بزرگ‌تر از صفر باشد؛ پیش‌فرض 1"},
                    "unit_price": {"type": "number", "minimum": 0, "description": "قیمت واحد؛ عدد نامنفی"},
                },
                "required": ["work_order_id", "part_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_mechanic_from_work_order",
            "description": "ردیف دستمزد یک تعمیرکار را از حکم کار حذف کن (برای ردیف تکراری یا اشتباه). خود پرسنل حذف نمی‌شود. اگر نام تکراری بود کد پرسنلی (PER-…) را بده.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                    "personnel": {"type": "string", "description": "کد پرسنلی (PER-001) یا نام تعمیرکار"},
                },
                "required": ["work_order_id", "personnel"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_part_from_work_order",
            "description": "ردیف یک قطعه را از حکم کار حذف کن (برای ردیف اشتباه). شناسه ردیف PART-<عدد> دقیقاً همان ردیف را حذف می‌کند؛ نام هم قبول است.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                    "part_name": {"type": "string", "description": "نام قطعه"},
                },
                "required": ["work_order_id", "part_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_mechanic_hours",
            "description": "ساعت‌های ردیف دستمزد یک تعمیرکار در حکم کار را ویرایش کن؛ فقط ساعتی را بفرست که کاربر گفت (عادی یا اضافه‌کاری یا هر دو) و بقیه دست نمی‌خورد. برای تغییر ساعت، ردیف را حذف و دوباره اضافه نکن. اگر نام تکراری بود کد پرسنلی (PER-…) را بده.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                    "personnel": {"type": "string", "description": "کد پرسنلی (PER-001) یا نام تعمیرکار"},
                    "normal_hours": {"type": "number", "minimum": 0, "description": "ساعت عادی تازه؛ فقط اگر کاربر گفت بفرست"},
                    "overtime_hours": {"type": "number", "minimum": 0, "description": "ساعت اضافه‌کاری تازه؛ فقط اگر کاربر گفت بفرست"},
                },
                "required": ["work_order_id", "personnel"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_part_in_work_order",
            "description": "ردیف یک قطعه در حکم کار را ویرایش کن: تعداد، قیمت واحد یا نام؛ فقط فیلدی را بفرست که کاربر گفت. برای تغییر تعداد/قیمت، ردیف را حذف و دوباره اضافه نکن. شناسه ردیف PART-<عدد> دقیقاً همان ردیف است؛ نام هم قبول است.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                    "part": {"type": "string", "description": "شناسه ردیف (PART-3) یا نام قطعه"},
                    "quantity": {"type": "number", "exclusiveMinimum": 0, "description": "تعداد تازه — بزرگ‌تر از صفر؛ فقط اگر کاربر گفت بفرست"},
                    "unit_price": {"type": "number", "minimum": 0, "description": "قیمت واحد تازه؛ فقط اگر کاربر گفت بفرست"},
                    "name": {"type": "string", "description": "نام تازه قطعه؛ فقط اگر کاربر گفت بفرست"},
                },
                "required": ["work_order_id", "part"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_work_order",
            "description": "یک حکم کار را ببند. خرابی‌هایش «رفع شده» می‌شوند و یک ارزیابی سیستمی جدید با خرابی‌های باقی‌مانده ساخته می‌شود.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                    "end_date": {"type": "string", "description": "تاریخ پایان شمسی «YYYY/MM/DD» — اختیاری است؛ اگر ندادی امروز می‌خورد"},
                },
                "required": ["work_order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_unit",
            "description": "یک یگان ثبت کن. اگر یگانی با همین نام (یا همین کد) بود، همان برمی‌گردد و دومی ساخته نمی‌شود.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "نام یگان، مثلا 'یگان اصفهان'"},
                    "code": {"type": "string", "description": "کد یگان، مثلا '01' — اختیاری است"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_unit",
            "description": "یگان‌ها را با نام یا کد جستجو کن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "نام یا کد یگان"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_garage",
            "description": "یک تعمیرگاه ثبت کن: نام، شهر، استان، یگان، مدیر و تلفن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "نام تعمیرگاه، مثلا 'شهید همت'"},
                    "city": {"type": "string", "description": "شهر"},
                    "province": {"type": "string", "description": "استان"},
                    "unit": {"type": "string", "description": "نام یگان، مثلا 'یگان اصفهان' — اختیاری است"},
                    "manager_name": {"type": "string", "description": "نام مدیر تعمیرگاه"},
                    "manager_phone": {"type": "string", "description": "تلفن مدیر"},
                    "extra": {"type": "object", "description": "دیتای اضافی بدون فیلد"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_garage",
            "description": "تعمیرگاه‌ها را با نام، شهر یا استان جستجو کن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "نام، شهر یا استان"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_personnel",
            "description": "یک پرسنل (تعمیرکار) ثبت کن: نام، نام خانوادگی و کد ملی هر سه اجباری‌اند (جلوگیری از دیتای تکراری)؛ تلفن، یگان، سمت/تخصص و نرخ ساعت عادی و اضافه‌کاری هم می‌شود داد. اگر کد ملی را نداری اول از کاربر بپرس و ثبت نکن. همان کد ملی دوباره یعنی همان پرونده به‌روز می‌شود (مثلا نرخ‌ها)، نه پرسنل تازه. کد پرسنلی خودکار می‌گیرد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "first_name": {"type": "string", "description": "نام"},
                    "last_name": {"type": "string", "description": "نام خانوادگی"},
                    "national_id": {"type": "string", "description": "کد ملی ۱۰ رقمی — اجباری است؛ اگر کاربر نداده اول بپرس. تکراری یعنی همان پرونده قبلی به‌روز می‌شود"},
                    "phone": {"type": "string", "description": "تلفن همراه"},
                    "unit": {"type": "string", "description": "نام یگان، مثلا 'یگان اصفهان' — اختیاری است"},
                    "role": {"type": "string", "description": "سمت، مثلا 'مکانیک'"},
                    "specialty": {"type": "string", "description": "تخصص، مثلا 'موتور' یا 'برق'"},
                    "hourly_rate": {"type": "number", "minimum": 0, "description": "نرخ ساعت عادی؛ عدد نامنفی"},
                    "overtime_rate": {"type": "number", "minimum": 0, "description": "نرخ ساعت اضافه‌کاری؛ عدد نامنفی"},
                    "start_date": {"type": "string", "description": "تاریخ شروع به کار شمسی «YYYY/MM/DD» — اختیاری است"},
                    "extra": {"type": "object", "description": "دیتای اضافی بدون فیلد"},
                },
                "required": ["first_name", "last_name", "national_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_personnel",
            "description": "پرسنل را با نام، کد پرسنلی، کد ملی یا تخصص جستجو کن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "نام، کد پرسنلی، کد ملی یا تخصص"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_mechanic_to_garage",
            "description": "یک پرسنل را به تعمیرکاران یک تعمیرگاه اضافه کن؛ بعد می‌شود او را به حکم کارهای همان تعمیرگاه اضافه کرد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "garage": {"type": "string", "description": "شماره رهگیری تعمیرگاه (GRG-001) یا نام آن"},
                    "personnel": {"type": "string", "description": "کد پرسنلی (PER-001) یا نام پرسنل"},
                },
                "required": ["garage", "personnel"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_equipment",
            "description": "یک تجهیز را با شماره رهگیری (EQ-…) یا پلاک حذف کن. فقط وقتی حذف می\u200cشود که به هیچ\u200cجا وصل نباشد؛ اگر وصل بود حذف نمی\u200cشود و لیست اتصال\u200cها و دلیلش برمی\u200cگردد تا به کاربر بگویی.",
            "parameters": {
                "type": "object",
                "properties": {
                    "equipment_id": {"type": "string", "description": "شماره رهگیری تجهیز (EQ-001) یا پلاک آن"},
                },
                "required": ["equipment_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_equipment",
            "description": "یک تجهیز را ویرایش کن: نام، نوع، یگان یا پلاک (پلاک تازه باید رسمی و یکتا باشد). فقط فیلدهایی را بفرست که کاربر می\u200cخواهد عوض شوند؛ بقیه دست\u200cنخورده می\u200cمانند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "equipment_id": {"type": "string", "description": "شماره رهگیری تجهیز (EQ-001) یا پلاک فعلی"},
                    "name": {"type": "string", "description": "نام تازه خودرو"},
                    "kind": {"type": "string", "description": "نوع تازه تجهیز"},
                    "unit": {"type": "string", "description": "نام یگان تازه"},
                    "plate": {"type": "string", "description": "پلاک تازه به قالب رسمی، مثلا '12ب345-11'"},
                },
                "required": ["equipment_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_evaluation",
            "description": "یک ارزیابی را با شماره رهگیری (EV-…) حذف کن. فقط وقتی حذف می\u200cشود که به هیچ\u200cجا وصل نباشد؛ اگر وصل بود حذف نمی\u200cشود و لیست اتصال\u200cها و دلیلش برمی\u200cگردد تا به کاربر بگویی.",
            "parameters": {
                "type": "object",
                "properties": {
                    "evaluation_id": {"type": "string", "description": "شماره رهگیری ارزیابی، مثلا 'EV-001'"},
                },
                "required": ["evaluation_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_evaluation",
            "description": "یک ارزیابی را ویرایش کن: خلاصه، توضیح، زیرمجموعه یا تاریخ شمسی. فقط فیلدهایی را بفرست که کاربر می\u200cخواهد عوض شوند؛ بقیه دست\u200cنخورده می\u200cمانند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "evaluation_id": {"type": "string", "description": "شماره رهگیری ارزیابی، مثلا 'EV-001'"},
                    "summary": {"type": "string", "description": "خلاصه تازه"},
                    "note": {"type": "string", "description": "توضیح تازه"},
                    "subsystem": {"type": "string", "description": "زیرمجموعه تازه"},
                    "date": {"type": "string", "description": "تاریخ شمسی تازه «YYYY/MM/DD»"},
                },
                "required": ["evaluation_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_fault",
            "description": "یک خرابی را با شماره رهگیری (FLT-…) حذف کن. خرابیِ داخل درخواست یا حکم کار حذف نمی\u200cشود. فقط وقتی حذف می\u200cشود که به هیچ\u200cجا وصل نباشد؛ اگر وصل بود حذف نمی\u200cشود و لیست اتصال\u200cها و دلیلش برمی\u200cگردد تا به کاربر بگویی.",
            "parameters": {
                "type": "object",
                "properties": {
                    "fault_id": {"type": "string", "description": "شماره رهگیری خرابی، مثلا 'FLT-001'"},
                },
                "required": ["fault_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_fault",
            "description": "یک خرابی را ویرایش کن: شرح، زیرمجموعه، دسته یا تاثیر؛ آمادگی ارزیابی مادر خودکار از اول حساب می\u200cشود. فقط فیلدهایی را بفرست که کاربر می\u200cخواهد عوض شوند؛ بقیه دست\u200cنخورده می\u200cمانند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "fault_id": {"type": "string", "description": "شماره رهگیری خرابی، مثلا 'FLT-001'"},
                    "description": {"type": "string", "description": "شرح تازه خرابی"},
                    "subsystem": {"type": "string", "description": "زیرمجموعه تازه"},
                    "severity": {"type": "string", "description": "دسته تازه: عملیاتی / عملیاتی مشروط / غیر عملیاتی"},
                    "impact": {"type": "integer", "description": "تاثیر تازه روی آمادگی، ۰ تا ۱۰۰"},
                },
                "required": ["fault_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_repair_request",
            "description": "یک درخواست تعمیراتی را با شماره رهگیری (REQ-…) حذف کن. فقط وقتی حذف می\u200cشود که به هیچ\u200cجا وصل نباشد؛ اگر وصل بود حذف نمی\u200cشود و لیست اتصال\u200cها و دلیلش برمی\u200cگردد تا به کاربر بگویی.",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "string", "description": "شماره رهگیری درخواست، مثلا 'REQ-001'"},
                },
                "required": ["request_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_repair_request",
            "description": "یک درخواست تعمیراتی را ویرایش کن: شرح یا تاریخ شمسی. وضعیت درخواست با این ابزار عوض نمی\u200cشود (تایید/رد کار خودشان است). فقط فیلدهایی را بفرست که کاربر می\u200cخواهد عوض شوند؛ بقیه دست\u200cنخورده می\u200cمانند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "string", "description": "شماره رهگیری درخواست، مثلا 'REQ-001'"},
                    "description": {"type": "string", "description": "شرح تازه درخواست"},
                    "date": {"type": "string", "description": "تاریخ شمسی تازه «YYYY/MM/DD»"},
                },
                "required": ["request_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_work_order",
            "description": "یک حکم کار را با شماره رهگیری (WO-…) حذف کن. حکم دارای تعمیرکار، قطعه یا خرابی حذف نمی\u200cشود (لغو با cancel_work_order است). فقط وقتی حذف می\u200cشود که به هیچ\u200cجا وصل نباشد؛ اگر وصل بود حذف نمی\u200cشود و لیست اتصال\u200cها و دلیلش برمی\u200cگردد تا به کاربر بگویی.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                },
                "required": ["work_order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_work_order",
            "description": "یک حکم کار را ویرایش کن: تعمیرگاه، تاریخ صدور یا تاریخ پایان. وضعیت حکم با این ابزار عوض نمی\u200cشود (بستن/لغو کار خودشان است). فقط فیلدهایی را بفرست که کاربر می\u200cخواهد عوض شوند؛ بقیه دست\u200cنخورده می\u200cمانند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "work_order_id": {"type": "string", "description": "شماره رهگیری حکم کار، مثلا 'WO-001'"},
                    "garage": {"type": "string", "description": "تعمیرگاه تازه: شماره رهگیری (GRG-001) یا نام آن"},
                    "shop": {"type": "string", "description": "نام نمایشی تعمیرگاه"},
                    "date": {"type": "string", "description": "تاریخ صدور شمسی «YYYY/MM/DD»"},
                    "end_date": {"type": "string", "description": "تاریخ پایان شمسی «YYYY/MM/DD»؛ خالی یعنی پایان ندارد"},
                },
                "required": ["work_order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_garage",
            "description": "یک تعمیرگاه را با شماره رهگیری (GRG-…) یا نام حذف کن. فقط وقتی حذف می\u200cشود که به هیچ\u200cجا وصل نباشد؛ اگر وصل بود حذف نمی\u200cشود و لیست اتصال\u200cها و دلیلش برمی\u200cگردد تا به کاربر بگویی.",
            "parameters": {
                "type": "object",
                "properties": {
                    "garage_id": {"type": "string", "description": "شماره رهگیری تعمیرگاه (GRG-001) یا نام آن"},
                },
                "required": ["garage_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_garage",
            "description": "یک تعمیرگاه را ویرایش کن: نام (یکتا)، شهر، استان، یگان، مدیر یا تلفن مدیر. فقط فیلدهایی را بفرست که کاربر می\u200cخواهد عوض شوند؛ بقیه دست\u200cنخورده می\u200cمانند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "garage_id": {"type": "string", "description": "شماره رهگیری تعمیرگاه (GRG-001) یا نام فعلی"},
                    "name": {"type": "string", "description": "نام تازه تعمیرگاه"},
                    "city": {"type": "string", "description": "شهر تازه"},
                    "province": {"type": "string", "description": "استان تازه"},
                    "unit": {"type": "string", "description": "نام یگان تازه"},
                    "manager_name": {"type": "string", "description": "نام مدیر تازه"},
                    "manager_phone": {"type": "string", "description": "تلفن مدیر تازه"},
                },
                "required": ["garage_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_personnel",
            "description": "یک پرسنل را با کد پرسنلی (PER-…) حذف کن. پرسنلِ تعمیرکار تعمیرگاه یا دارای ساعت در حکم کار حذف نمی\u200cشود. فقط وقتی حذف می\u200cشود که به هیچ\u200cجا وصل نباشد؛ اگر وصل بود حذف نمی\u200cشود و لیست اتصال\u200cها و دلیلش برمی\u200cگردد تا به کاربر بگویی.",
            "parameters": {
                "type": "object",
                "properties": {
                    "personnel_code": {"type": "string", "description": "کد پرسنلی، مثلا 'PER-001'"},
                },
                "required": ["personnel_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_personnel",
            "description": "یک پرسنل را ویرایش کن: نام، کد ملی (۱۰ رقمی و یکتا)، تلفن، یگان، سمت، تخصص، نرخ\u200cها، تاریخ شروع یا فعال/غیرفعال. فقط فیلدهایی را بفرست که کاربر می\u200cخواهد عوض شوند؛ بقیه دست\u200cنخورده می\u200cمانند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "personnel_code": {"type": "string", "description": "کد پرسنلی، مثلا 'PER-001'"},
                    "first_name": {"type": "string", "description": "نام تازه"},
                    "last_name": {"type": "string", "description": "نام خانوادگی تازه"},
                    "national_id": {"type": "string", "description": "کد ملی تازه، ۱۰ رقم"},
                    "phone": {"type": "string", "description": "تلفن تازه"},
                    "unit": {"type": "string", "description": "نام یگان تازه"},
                    "role": {"type": "string", "description": "سمت تازه"},
                    "specialty": {"type": "string", "description": "تخصص تازه"},
                    "hourly_rate": {"type": "number", "description": "نرخ ساعت عادی تازه"},
                    "overtime_rate": {"type": "number", "description": "نرخ اضافه‌کاری تازه"},
                    "start_date": {"type": "string", "description": "تاریخ شروع شمسی «YYYY/MM/DD»"},
                    "active": {"type": "boolean", "description": "فعال باشد یا نه"},
                },
                "required": ["personnel_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_unit",
            "description": "یک یگان را با کد (U-…) یا نام حذف کن. فقط وقتی حذف می\u200cشود که به هیچ\u200cجا وصل نباشد؛ اگر وصل بود حذف نمی\u200cشود و لیست اتصال\u200cها و دلیلش برمی\u200cگردد تا به کاربر بگویی.",
            "parameters": {
                "type": "object",
                "properties": {
                    "unit_code": {"type": "string", "description": "کد یگان (U-001) یا نام آن"},
                },
                "required": ["unit_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_unit",
            "description": "یک یگان را ویرایش کن: نام (یکتا) یا کد (یکتا؛ ارجاع تجهیز/پرسنل/تعمیرگاه همراهش به\u200cروز می\u200cشود). فقط فیلدهایی را بفرست که کاربر می\u200cخواهد عوض شوند؛ بقیه دست\u200cنخورده می\u200cمانند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "unit_code": {"type": "string", "description": "کد فعلی یگان (U-001) یا نام فعلی"},
                    "name": {"type": "string", "description": "نام تازه یگان"},
                    "code": {"type": "string", "description": "کد تازه یگان"},
                },
                "required": ["unit_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_fault_bank_row",
            "description": "یک ردیف بانک خرابی را با شماره رهگیری (FB-…) حذف کن. فقط وقتی حذف می\u200cشود که به هیچ\u200cجا وصل نباشد؛ اگر وصل بود حذف نمی\u200cشود و لیست اتصال\u200cها و دلیلش برمی\u200cگردد تا به کاربر بگویی.",
            "parameters": {
                "type": "object",
                "properties": {
                    "fault_bank_id": {"type": "string", "description": "شماره رهگیری ردیف بانک خرابی، مثلا 'FB-001'"},
                },
                "required": ["fault_bank_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_repair_request",
            "description": "درخواست‌های تعمیراتی را با شماره رهگیری، پلاک یا کلمه جستجو کن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "شماره رهگیری، پلاک یا کلمه"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_evaluation",
            "description": "ارزیابی‌ها را با شماره رهگیری، پلاک یا کلمه جستجو کن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "شماره رهگیری، پلاک یا کلمه"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_work_order",
            "description": "حکم‌های کار را با شماره رهگیری، پلاک یا کلمه جستجو کن.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "شماره رهگیری، پلاک یا کلمه"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_report",
            "description": "گزارش یا آمار از دیتابیس بگیر. اول یک گزارش آماده را با report انتخاب کن؛ فقط وقتی هیچ گزارش آماده‌ای جواب نمی‌دهد، با sql یک کوئری SELECT بنویس (فقط خواندنی).",
            "parameters": {
                "type": "object",
                "properties": {
                    "report": {"type": "string", "description": "نام گزارش آماده: pending_approvals ،faults_by_vehicle ،faults_by_subsystem ،work_orders_by_shop ،vehicle_history ،work_order_cost ،equipment_readiness"},
                    "plate": {"type": "string", "description": "پلاک خودرو (برای vehicle_history لازم است، برای faults_by_vehicle اختیاری است)"},
                    "work_order": {"type": "string", "description": "شماره رهگیری حکم کار (برای work_order_cost لازم است)"},
                    "sql": {"type": "string", "description": "کوئری SQL آزاد، فقط SELECT — وقتی هیچ گزارش آماده‌ای جواب نمی‌دهد"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_report",
            "description": "گزارش‌ساز — تنها راه گرفتن لیست/فهرست/گرید: هر وقت کاربر لیست چیزی را خواست («لیست بده»، «لیست کن»، «بده»، «بیار») این ابزار را صدا بزن — مثلا تجهیزهای یگان اصفهان با آمادگی زیر ۵۰٪، یا حکم کارهای یک تعمیرگاه با جمع هزینه بالای فلان. فقط یک خط برمی‌گرداند: نام لیست + تعداد واقعی ردیف (مثلا «تجهیزها — 63,000 ردیف»)؛ هیچ ردیفی در چت نمی‌آید — لیست کامل فقط در PDF گزارش است و دکمه دانلود زیر پیام می‌آید. فیلترها با AND ترکیب می‌شوند؛ تاریخ شمسی YYYY/MM/DD و آمادگی و هزینه عدد هستند. نما و فیلدهایش: equipment (تجهیزها: plate پلاک، name نام خودرو، unit یگان، readiness آمادگی ٪، status وضعیت، eval_date تاریخ ارزیابی، open_faults خرابی باز)، evaluations (ارزیابی‌ها: tracking شماره، plate، vehicle خودرو، date تاریخ، subsystem زیرمجموعه، readiness، status، created_by ثبت‌کننده، faults تعداد خرابی)، faults (خرابی‌ها: tracking، plate، vehicle، description شرح خرابی، subsystem، severity دسته، impact تاثیر، status، eval_date)، requests (درخواست‌ها: tracking شماره درخواست، plate، vehicle، date تاریخ، created_by، status، faults خرابی‌ها، evaluation_id)، work_orders (حکم کارها: tracking شماره حکم کار، request_id درخواست، plate، vehicle، garage تعمیرگاه، date تاریخ صدور، end_date تاریخ پایان، status، total_cost جمع هزینه). عملگرها: eq مساوی، ne غیر از، lt کمتر از، le حداکثر، gt بیشتر از، ge حداقل، contains شامل، starts_with شروع با.",
            "parameters": {
                "type": "object",
                "properties": {
                    "entity": {"type": "string", "description": "نام نما: equipment ،evaluations ،faults ،requests ،work_orders"},
                    "filters": {"type": "array", "description": "فیلترها، هر کدام {field, op, value}؛ خالی یعنی همه ردیف‌ها", "items": {"type": "object", "properties": {"field": {"type": "string"}, "op": {"type": "string"}, "value": {}}, "required": ["field", "op", "value"]}},
                    "sort_by": {"type": "string", "description": "فیلد مرتب‌سازی (یکی از فیلدهای همان نما)؛ خالی یعنی ترتیب ثبت"},
                    "sort_dir": {"type": "string", "description": "asc صعودی یا desc نزولی (پیش‌فرض asc)"},
                },
                "required": ["entity"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_articles",
            "description": "در وب مقاله پیدا کن. وقتی کاربر درباره یک قطعه یا جزء خودرو سوال دارد از این استفاده کن. اگر کاربر خرابی‌های یک خودرو را نمی‌داند و می‌خواهد اول ببیند تا انتخاب کند، اجزای زیرمجموعه و خرابی‌های احتمالی‌اش را با این سرچ کن، مرتب نشان بده و بگذار انتخاب کند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "موضوع سرچ، مثلا 'اجزای موتور سمند و خرابی‌های احتمالی آن'"},
                    "max_results": {"type": "integer", "description": "چند نتیجه برگردان (پیش‌فرض 3)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_article",
            "description": "متن کامل یک مقاله را از روی لینکش بخوان تا محتوایش را نشان بدهی، نه فقط لینک را.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "لینک کامل مقاله"},
                },
                "required": ["url"],
            },
        },
    },
]


def _matches(record: dict, query: str, fields: list[str]) -> bool:
    """آیا پرسمان در یکی از فیلدهای رکورد هست؟ (بدون حساسیت به حروف)"""
    query = query.strip().lower()
    if not query:
        return True
    for field in fields:
        if query in str(record.get(field, "") or "").lower():
            return True
    return False


# ارقام فارسی/عربی → لاتین، برای مقایسه پلاک‌ها
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _normalize_plate(text: str) -> str:
    """پلاک را یکدست کن: ارقام فارسی/عربی به لاتین، ي/ك به ی/ک، بدون فاصله."""
    return (text or "").strip().translate(_FA_DIGITS).replace("ي", "ی").replace("ك", "ک").replace(" ", "")


# سقف نتیجه جستجو در چت (راوند ۲۹): مدل با لیست بلند گم می‌شود و
# توکن کانتکس هم بالا می‌رود. جستجوی دقیق یک پلاک سقف بالاتری دارد
# (ردیف‌های یک پلاک ذاتاً کم‌اند).
SEARCH_RESULT_LIMIT = 10
EXACT_PLATE_LIMIT = 50


def _exact_plate_candidates(query: str) -> list[str]:
    """کاندیدهای پلاک برای جستجوی دقیق: خام، نرمال، بی‌خط.

    همان ترتیب get_vehicle (راوند ۲۷/۲۸): خام اول تا همتای کانونی
    (مثلاً «12ب34511» و «12ب345-11» هر دو ثبت شده باشند) خودروی
    اشتباهی برنگردد. نرمال‌سازی خط‌تیره جامانده را هم درست می‌کند،
    پس «12ب34511» حالا پلاک «12ب345-11» را پیدا می‌کند (قبلاً نه).
    """
    raw = _normalize_plate(query)
    if not raw:
        return []
    candidates = [raw]
    for cand in (normalize_plate(query), normalize_plate(query).replace("-", "")):
        if cand and cand not in candidates:
            candidates.append(cand)
    return candidates


def _exact_plate_records(table: str, query: str) -> list[dict]:
    """ردیف‌های پلاک دقیق در یک جدول (ایندکس پلاک)؛ اگر پرسمان پلاک نبود، []."""
    for cand in _exact_plate_candidates(query):
        found = store.records_by_plate(table, cand)
        if found:
            return found
    return []


def _cap(found: list, limit: int) -> tuple[list, bool]:
    """اگر نتیجه از سقف بیشتر بود، اضافه‌ها را ببر و بگو بریده شد."""
    if len(found) <= limit:
        return found, False
    return found[:limit], True


def _truncated_note() -> str:
    return "… و موارد بیشتری هم هست؛ پرسمان را دقیق‌تر کن (مثلاً پلاک کامل)."


# --- ابزارهای ثبت: فقط پیام workflow را برمی‌گردانند ---
def register_equipment(plate: str, name: str, kind: str = "", unit: str = "",
                       extra: dict | None = None) -> str:
    """قدم 1 workflow: تجهیز را با پلاک ثبت کن (یگان اجباری است)."""
    return workflow.register_equipment_step(plate, name, kind, unit=unit, extra=extra)["message"]


def set_equipment_unit(plate: str, unit: str) -> str:
    """یگان یک تجهیز ثبت‌شده را عوض کن."""
    return workflow.set_equipment_unit_step(plate, unit)["message"]


def update_equipment_plate(old_plate: str, new_plate: str) -> str:
    """پلاک یک تجهیز را در همه جدول‌ها به قالب رسمی عوض کن."""
    return store.update_equipment_plate(old_plate, new_plate)["message"]


def assign_random_official_plates() -> str:
    """به همه پلاک‌های بدفرم، پلاک رسمی رندوم یکتا بده (راوند ۲۸)."""
    return store.assign_random_official_plates()["message"]


def register_evaluation(plate: str, subsystem: str = "", summary: str = "", note: str = "",
                        date: str | None = None, extra: dict | None = None) -> str:
    """قدم 2 workflow: ارزیابی ثبت کن (همان بازدید). زیرمجموعه اختیاری است."""
    return workflow.register_evaluation_step(
        plate, subsystem, summary, note=note, date=date, extra=extra)["message"]


def register_fault(evaluation_id: str, description: str, subsystem: str = "",
                   severity: str | None = None, impact=None, bank_id: str = "",
                   extra: dict | None = None) -> str:
    """قدم 3 workflow: خرابی ثبت کن. شرح کوتاه کافی است؛ علت نمی‌پرسیم. دسته و تاثیر را مدل قضاوت می‌کند."""
    return workflow.register_fault_step(
        evaluation_id, description, subsystem, severity=severity, impact=impact,
        bank_id=bank_id, extra=extra)["message"]


def search_fault_bank(query: str = "", vehicle_name: str = "", subsystem: str = "") -> str:
    """در بانک خرابی جستجو کن و لیستش را نشان بده."""
    if not (query or "").strip() and not (vehicle_name or "").strip() \
            and not (subsystem or "").strip():
        total = len(store.list_fault_bank())
        return (f"بانک خرابی {total} مورد دارد؛ برای جستجو کلمه کلیدی "
                "خرابی یا نام خودرو یا زیرمجموعه را بگو تا بهترین "
                "گزینه‌ها را نشان بدهم.")
    found = store.search_fault_bank(query, vehicle_name, subsystem)
    if not found:
        return "در بانک خرابی چیزی پیدا نشد."
    lines = []
    for entry in found:
        line = f"- {entry['tracking']} | {entry['title']}"
        if entry.get("vehicle_name"):
            line += f" | خودرو: {entry['vehicle_name']}"
        if entry.get("subsystem"):
            line += f" | زیرمجموعه: {entry['subsystem']}"
        lines.append(line)
    return "\n".join(lines)


def register_repair_request(evaluation_id: str, fault_ids=None, description: str = "",
                            date: str | None = None, extra: dict | None = None) -> str:
    """قدم 4 workflow: درخواست تعمیراتی آماده کن (ثبت واقعی بعد از تایید کاربر)."""
    return workflow.register_repair_request_step(
        evaluation_id, fault_ids, description, date=date, extra=extra)["message"]


def approve_request(request_id: str) -> str:
    """قدم 5 workflow: درخواست را تایید کن."""
    return workflow.approve_request_step(request_id)["message"]


def reject_request(request_id: str, reason: str = "") -> str:
    """قدم 5 (جایگزین تایید) workflow: درخواست را رد کن؛ اگر حکم کار باز دارد اول باید لغو شود."""
    return workflow.reject_request_step(request_id, reason)["message"]


def cancel_work_order(work_order_id: str, reason: str = "") -> str:
    """قدم 6 (جایگزین بستن) workflow: حکم کار باز را لغو کن."""
    return workflow.cancel_work_order_step(work_order_id, reason)["message"]


def register_work_order(request_id: str, garage: str = "", date: str | None = None,
                        extra: dict | None = None) -> str:
    """قدم 6 workflow (چت): مودال گروه‌بندی خرابی‌ها را باز کن (راوند ۵۴).

    صدور واقعی حکم کارها با انتخاب کاربر در مودال است؛ payload
    گروه‌بندی در کانال thread-local می‌رود تا chat.py آن را به
    فرانت‌اند بدهد (مثل spec گزارش‌ساز).
    """
    result = workflow.prepare_work_order_grouping_step(request_id, garage)
    if result.get("needs_grouping"):
        _note_work_order_grouping(result["pending_work_order_grouping"])
    return result["message"]


def add_mechanic_to_work_order(work_order_id: str, personnel: str,
                               hours_normal: float = 0, hours_overtime: float = 0) -> str:
    """تعمیرکار را با ساعت‌هایش به حکم کار اضافه کن."""
    return workflow.add_mechanic_to_work_order_step(
        work_order_id, personnel, hours_normal, hours_overtime)["message"]


def add_part_to_work_order(work_order_id: str, part_name: str,
                           quantity: float = 1, unit_price: float = 0) -> str:
    """قطعه را دستی به حکم کار اضافه کن."""
    return workflow.add_part_to_work_order_step(
        work_order_id, part_name, quantity, unit_price)["message"]


def remove_mechanic_from_work_order(work_order_id: str, personnel: str) -> str:
    """ردیف دستمزد تعمیرکار را از حکم کار حذف کن."""
    return workflow.remove_mechanic_from_work_order_step(
        work_order_id, personnel)["message"]


def remove_part_from_work_order(work_order_id: str, part_name: str) -> str:
    """ردیف قطعه را از حکم کار حذف کن."""
    return workflow.remove_part_from_work_order_step(
        work_order_id, part_name)["message"]


def edit_mechanic_hours(work_order_id: str, personnel: str,
                        normal_hours=None, overtime_hours=None) -> str:
    """ساعت‌های ردیف دستمزد را ویرایش کن؛ فقط فیلد داده‌شده عوض می‌شود."""
    return workflow.edit_mechanic_hours_step(
        work_order_id, personnel, normal_hours, overtime_hours)["message"]


def edit_part_in_work_order(work_order_id: str, part: str, quantity=None,
                            unit_price=None, name: str | None = None) -> str:
    """ردیف قطعه را ویرایش کن؛ فقط فیلد داده‌شده عوض می‌شود."""
    return workflow.edit_part_in_work_order_step(
        work_order_id, part, quantity, unit_price, name)["message"]


def complete_work_order(work_order_id: str, end_date: str | None = None) -> str:
    """حکم کار را ببند؛ ارزیابی سیستمی جدید ساخته می‌شود."""
    return workflow.complete_work_order_step(work_order_id, end_date)["message"]


def register_unit(name: str, code: str = "") -> str:
    """یگان را ثبت کن (اگر بود، همان برمی‌گردد)."""
    record = store.get_or_create_unit(name, code)
    return f"یگان ثبت شد: {record['name']} | کد: {record['code']}"


def search_unit(query: str) -> str:
    """یگان‌ها را جستجو کن."""
    found = [u for u in store.list_units()
             if _matches(u, query, ["code", "name"])]
    if not found:
        return "یگانی پیدا نشد."
    return "\n".join(f"- {u['code']} | {u['name']}" for u in found)


def register_garage(name: str, city: str = "", province: str = "", unit: str = "",
                    manager_name: str = "", manager_phone: str = "",
                    extra: dict | None = None) -> str:
    """تعمیرگاه را ثبت کن."""
    record = store.add_garage(name, city, province, unit, manager_name, manager_phone, extra=extra)
    return (f"تعمیرگاه ثبت شد. شماره رهگیری: {record['tracking']} | {record['name']}"
            + (f" | شهر: {city}" if city else "")
            + (f" | یگان: {unit}" if unit else ""))


def search_garage(query: str) -> str:
    """تعمیرگاه‌ها را جستجو کن."""
    found = [g for g in store.list_garages()
             if _matches(g, query, ["tracking", "name", "city", "province", "manager_name"])]
    if not found:
        return "تعمیرگاهی پیدا نشد."
    lines = []
    for g in found:
        mechanics = store.list_garage_mechanics(g["tracking"])
        line = f"- {g['tracking']} | {g['name']}"
        if g.get("city"):
            line += f" | {g['city']}"
        if mechanics:
            line += f" | تعمیرکاران: {len(mechanics)} نفر"
        lines.append(line)
    return "\n".join(lines)


def register_personnel(first_name: str, last_name: str, national_id: str = "",
                       phone: str = "", unit: str = "", role: str = "",
                       specialty: str = "", hourly_rate: float = 0,
                       overtime_rate: float = 0, start_date: str | None = None,
                       extra: dict | None = None) -> str:
    """پرسنل را ثبت کن؛ کد ملی اجباری است (قانون وحید ۲۰۲۶-۱۲-۱۴).

    بدون کد ملی معتبر (۱۰ رقم) هیچ ثبتی نمی‌شود و از کاربر خواسته
    می‌شود. همان کد ملی دوباره یعنی پرونده قبلی به‌روز می‌شود
    (نرخ‌ها و بقیه فیلدهای داده‌شده) و پیام «به‌روز شد» می‌آید.
    """
    if not (first_name or "").strip() or not (last_name or "").strip():
        return "نام و نام خانوادگی پرسنل را کامل بگو؛ بدون آن‌ها ثبت نمی‌کنم."
    national = store.normalize_national_id(national_id)
    if national is None:
        return ("کد ملی پرسنل را هم بگو (۱۰ رقم)؛ ثبت پرسنل بدون کد ملی "
                "نمی‌شود تا دیتای تکراری ساخته نشود.")
    record = store.add_personnel(first_name, last_name, national, phone, unit,
                                 role, specialty, hourly_rate, overtime_rate,
                                 start_date, extra=extra)
    verb = "به‌روز شد" if record.get("_updated") else "ثبت شد"
    return (f"پرسنل {verb}. کد پرسنلی: {record['code']} | "
            f"{record['first_name']} {record['last_name']}"
            + (f" | تخصص: {record['specialty']}" if record.get("specialty") else "")
            + (f" | نرخ عادی: {record['hourly_rate']:,.0f}"
               if record.get("hourly_rate") else "")
            + (f" | نرخ اضافه‌کاری: {record['overtime_rate']:,.0f}"
               if record.get("overtime_rate") else ""))


def search_personnel(query: str) -> str:
    """پرسنل را جستجو کن."""
    found = store.search_personnel(query)
    if not found:
        return "پرسنلی پیدا نشد."
    lines = []
    for person in found:
        line = (f"- {person['code']} | {person['first_name']} {person['last_name']}")
        if person.get("specialty"):
            line += f" | تخصص: {person['specialty']}"
        if person.get("unit_code"):
            line += f" | یگان: {person['unit_code']}"
        if person.get("hourly_rate"):
            line += f" | نرخ عادی: {person['hourly_rate']:,.0f}"
        lines.append(line)
    return "\n".join(lines)


def add_mechanic_to_garage(garage: str, personnel: str) -> str:
    """پرسنل را به تعمیرکاران یک تعمیرگاه اضافه کن."""
    return workflow.assign_mechanic_to_garage_step(garage, personnel)["message"]


# --- حذف و ویرایش (راوند ۶۱): کنار هر ابزار ثبت، حذف و ویرایشش ---
# حذف از deletion.py می‌آید (فقط رکورد بی‌اتصال؛ وصل یعنی لیست
# اتصال‌ها و دلیل، مثل مودال فرم‌ها) و ویرایش از editing.py (فقط
# فیلد داده‌شده، با همان اعتبارسنجی ثبت).
def _delete_message(entity: str, record_id: str) -> str:
    """حذف یک رکورد؛ وصل بود، اتصال‌ها و دلیلشان را خط‌به‌خط بگو."""
    result = deletion.delete_record(entity, record_id)
    if result["deleted"] or result["not_found"]:
        return result["message_fa"]
    lines = [result["message_fa"]]
    for blocker in result["blockers"]:
        samples = "، ".join(blocker["samples"])
        lines.append(
            f"- مسیر: {blocker['path_fa']} — {blocker['label_fa']}: "
            f"{blocker['count']} رکورد"
            + (f" (نمونه: {samples})" if samples else "")
            + f"؛ دلیل: {blocker['reason_fa']}")
    lines.append("اول رکوردهای وصل را تعیین تکلیف کن؛ حذف آبشاری نداریم.")
    return "\n".join(lines)


def delete_equipment(equipment_id: str) -> str:
    """تجهیز را با EQ-… یا پلاک حذف کن (فقط بی‌اتصال)."""
    record = store.get_record("equipment", equipment_id or "") \
        or store.get_vehicle(equipment_id or "")
    if record is None:
        return f"تجهیز با شناسه «{equipment_id}» پیدا نشد."
    return _delete_message("equipment", record["tracking"])


def delete_evaluation(evaluation_id: str) -> str:
    """ارزیابی را حذف کن (فقط بی‌اتصال)."""
    return _delete_message("evaluations", evaluation_id)


def delete_fault(fault_id: str) -> str:
    """خرابی را حذف کن (فقط بی‌اتصال؛ داخل درخواست/حکم کار حذف نمی‌شود)."""
    return _delete_message("faults", fault_id)


def delete_repair_request(request_id: str) -> str:
    """درخواست تعمیراتی را حذف کن (فقط بی‌اتصال)."""
    return _delete_message("requests", request_id)


def delete_work_order(work_order_id: str) -> str:
    """حکم کار را حذف کن (فقط بی‌اتصال)."""
    return _delete_message("work_orders", work_order_id)


def delete_garage(garage_id: str) -> str:
    """تعمیرگاه را با GRG-… یا نام حذف کن (فقط بی‌اتصال)."""
    record = store.get_garage(garage_id or "") \
        or store.get_garage_by_name(garage_id or "")
    if record is None:
        return f"تعمیرگاه با شناسه «{garage_id}» پیدا نشد."
    return _delete_message("garages", record["tracking"])


def delete_personnel(personnel_code: str) -> str:
    """پرسنل را با کد پرسنلی حذف کن (فقط بی‌اتصال)."""
    return _delete_message("personnel", personnel_code)


def delete_unit(unit_code: str) -> str:
    """یگان را با کد یا نام حذف کن (فقط بی‌اتصال)."""
    record = store.get_unit(unit_code or "") \
        or store.get_unit_by_name(unit_code or "")
    if record is None:
        return f"یگان با شناسه «{unit_code}» پیدا نشد."
    return _delete_message("units", record["code"])


def delete_fault_bank_row(fault_bank_id: str) -> str:
    """ردیف بانک خرابی را حذف کن (فقط بی‌اتصال)."""
    return _delete_message("fault_bank", fault_bank_id)


def edit_equipment(equipment_id: str, **fields) -> str:
    """تجهیز را ویرایش کن (نام/نوع/یگان/پلاک)."""
    return editing.edit_equipment(equipment_id, **fields)["message"]


def edit_evaluation(evaluation_id: str, **fields) -> str:
    """ارزیابی را ویرایش کن (خلاصه/توضیح/زیرمجموعه/تاریخ)."""
    return editing.edit_evaluation(evaluation_id, **fields)["message"]


def edit_fault(fault_id: str, **fields) -> str:
    """خرابی را ویرایش کن؛ آمادگی ارزیابی مادر از اول حساب می‌شود."""
    return editing.edit_fault(fault_id, **fields)["message"]


def edit_repair_request(request_id: str, **fields) -> str:
    """درخواست تعمیراتی را ویرایش کن (شرح/تاریخ؛ نه وضعیت)."""
    return editing.edit_repair_request(request_id, **fields)["message"]


def edit_work_order(work_order_id: str, **fields) -> str:
    """حکم کار را ویرایش کن (تعمیرگاه/تاریخ‌ها؛ نه وضعیت)."""
    return editing.edit_work_order(work_order_id, **fields)["message"]


def edit_garage(garage_id: str, **fields) -> str:
    """تعمیرگاه را ویرایش کن."""
    return editing.edit_garage(garage_id, **fields)["message"]


def edit_personnel(personnel_code: str, **fields) -> str:
    """پرسنل را ویرایش کن."""
    return editing.edit_personnel(personnel_code, **fields)["message"]


def edit_unit(unit_code: str, **fields) -> str:
    """یگان را ویرایش کن (نام/کد)."""
    return editing.edit_unit(unit_code, **fields)["message"]



# --- ابزار گزارش‌گیری ---
# کانال spec+total گزارش‌ساز برای دکمه PDF (راوند ۳۲): ابزار build_report
# فقط متن خلاصه را به مدل برمی‌گرداند، ولی chat.py برای دکمه دانلود به
# spec نرمال‌شده + تعداد واقعی نیاز دارد تا PDF بدون COUNT دوباره ساخته
# شود (کار چت: یک COUNT؛ کار PDF: یک اسکن کامل ردیف‌ها — نه دو اسکن).
# thread-local است چون بک‌اند درخواست‌ها را در نخ‌های جدا اجرا می‌کند؛
# chat_one_turn در شروع هر دور آن را پاک می‌کند تا مقدار دور قبلِ همان
# نخ نشت نکند.
_report_context = threading.local()


def _note_build_report(spec: dict, total: int) -> None:
    entries = getattr(_report_context, "entries", None)
    if entries is None:
        entries = _report_context.entries = []
    entries.append({"spec": spec, "total": total})


def last_build_report_entries() -> list[dict]:
    """گزارش‌های موفق این دور (به ترتیب اجرا) — برای chat.py."""
    return list(getattr(_report_context, "entries", []) or [])


def clear_build_report_entries() -> None:
    _report_context.entries = []


# کانال payload مودال گروه‌بندی حکم کار (راوند ۵۴): ابزار
# register_work_order فقط متن را به مدل برمی‌گرداند، ولی chat.py
# برای باز کردن مودال به لیست خرابی‌های درخواست نیاز دارد.
# thread-local است و chat_one_turn در شروع هر دور پاکش می‌کند.
_grouping_context = threading.local()


def _note_work_order_grouping(payload: dict) -> None:
    _grouping_context.payload = payload


def last_work_order_grouping() -> dict | None:
    """payload گروه‌بندی این دور (اگر ابزار صدور حکم کار صدا زده شد)."""
    return getattr(_grouping_context, "payload", None)


def clear_work_order_grouping() -> None:
    _grouping_context.payload = None


# لیست‌های بی‌قیدِ بزرگ که از گزارش آماده می‌آیند — راوند ۳۳ به‌جای
# اجرای SQL گزارش آماده، همان لیست از گزارش‌ساز (build_report) می‌آید
# تا برچسب یک‌خطی + دکمه PDF بچسبد. تجمیع‌ها و جواب‌های محدود
# (یک پلاک، یک حکم کار) دست نمی‌خورند.
_LIST_REPORTS_TO_BUILD_REPORT = {
    "pending_approvals": {"entity": "requests",
                          "filters": [{"field": "status", "op": "eq",
                                       "value": "در انتظار تایید"}]},
    "equipment_readiness": {"entity": "equipment"},
}


def run_report(report: str = "", plate: str = "", work_order: str = "", sql: str = "") -> str:
    """گزارش از دیتابیس بگیر: یا یک گزارش آماده، یا یک کوئری SELECT آزاد.

    اگر report داده شد، همان گزارش آماده اجرا می‌شود (plate برای
    گزارش‌های خودرویی، work_order برای هزینه حکم کار). اگر sql داده شد،
    کوئری آزاد با گاردریل اجرا می‌شود. SQL فقط در reports.py زندگی
    می‌کند، نه اینجا.

    استثنا (راوند ۳۳): لیست‌های بی‌قیدِ بزرگ (درخواست‌های در انتظار تایید،
    خرابی همه خودروها، آمادگی همه تجهیزها) اصلا SQL گزارش آماده را اجرا
    نمی‌کنند — همان لیست از build_report می‌آید تا فقط یک خط (نام لیست +
    تعداد واقعی) در چت بیاید و لیست کامل فقط در PDF باشد.
    """
    if sql:
        return reports.format_result(reports.run_sql(sql))
    if report:
        name = (report or "").strip()
        if name == "faults_by_vehicle" and not (plate or "").strip():
            return build_report(entity="faults")
        mapped = _LIST_REPORTS_TO_BUILD_REPORT.get(name)
        if mapped is not None:
            return build_report(entity=mapped["entity"],
                                filters=mapped.get("filters"))
        params = {}
        if plate:
            params["plate"] = plate
        if work_order:
            params["work_order"] = work_order
        return reports.format_result(reports.run_report(report, params))
    names = "، ".join(reports.REPORTS)
    return f"نام گزارش یا کوئری را بده. گزارش‌های آماده: {names}"


def build_report(entity: str = "", filters=None, sort_by: str = "",
                 sort_dir: str = "asc") -> str:
    """گزارش فیلتردار بساز (گزارش‌ساز)؛ خطا با پیشوند ERROR_PREFIX برمی‌گردد
    تا chat.py بفهمد گزارش ساخته نشده و دکمه PDF را نشان ندهد.

    همیشه فقط یک خط برمی‌گرداند: نام لیست + تعداد واقعی ردیف — هیچ
    ردیفی در چت نمی‌آید (راوند ۳۳؛ show_rows راوند ۳۲ حذف شد: «لیست را
    نشان بده» هم یعنی PDF، نه چت). لیست کامل فقط در PDF است. spec
    نرمال‌شده + total در کانال thread-local می‌رود تا chat.py آن را روی
    دکمه PDF بگذارد.
    """
    try:
        spec = {"entity": entity, "filters": filters,
                "sort_by": sort_by, "sort_dir": sort_dir}
        result = report_builder.build_report_summary(spec)
        text = report_builder.format_report_summary(result)
    except report_builder.ReportError as exc:
        return f"{report_builder.ERROR_PREFIX} {exc}"
    _note_build_report(result["spec"], result["total"])
    return text


# --- ابزارهای جستجو در حافظه (راوند ۲۹: SQL + سقف نتیجه) ---
# قبلاً هر چهار جستجو کل جدول را با list_* می‌خواندند و در پایتون فیلتر
# می‌کردند. حالا اول پلاک دقیق با lookup ایندکس‌دار چک می‌شود، بعد
# جستجوی زیررشته‌ای در SQL با LIMIT. نتیجه بریده‌شده با یادداشت می‌آید.
def search_vehicle(query: str) -> str:
    """خودرو را با پلاک یا نام پیدا کن و مرحله فعلی‌اش را هم بگو.

    اگر پرسمان دقیقاً یک پلاک باشد (مثلا «10») فقط همان خودرو برمی‌گردد،
    نه لیستی از پلاک‌های شامل آن عدد (۱۰ نباید «100» و «101» را بیاورد).
    """
    found = []
    truncated = False
    record = store.get_record("equipment", query)
    if record is not None:
        found = [record]
    else:
        for cand in _exact_plate_candidates(query):
            vehicle = store.get_vehicle(cand)
            if vehicle is not None:
                found = [vehicle]
                break
    if not found:
        rows = store.search_vehicles_like(query, SEARCH_RESULT_LIMIT)
        found, truncated = _cap(rows, SEARCH_RESULT_LIMIT)
    if not found:
        return "خودرویی پیدا نشد. اگر جدید است، اول با شماره پلاک ثبتش کن."
    lines = []
    for v in found:
        stage = workflow.current_stage(v["plate"])
        unit_name = v.get("unit_name") or "ثبت نشده"
        # وضعیت آخرین ارزیابی + آخرین مرحله چرخه تا کاربر هم وضعیت
        # عملیاتی/آمادگی را ببیند هم ویزارد چرخه زیر پیام بیاید
        # (فرانت‌اند از «آخرین مرحله چرخه» مرحله ویزارد را می‌خواند).
        latest_eval = store.latest_evaluation_for_plate(v["plate"])
        if latest_eval is not None:
            status_line = (f"  وضعیت ارزیابی {latest_eval['tracking']}: "
                           f"{latest_eval['status']} · آمادگی: {latest_eval['readiness']}٪\n")
        else:
            status_line = "  وضعیت ارزیابی: هنوز ارزیابی ثبت نشده است\n"
        cycle = workflow.last_completed_stage(v["plate"])
        cycle_name = workflow.CYCLE_STAGE_NAMES[cycle] if cycle >= 0 else "ثبت تجهیز"
        # راوند ۵۴ (پیگیری): حکم کارهای باز تجهیز با وضعیتشان.
        open_orders = store.open_work_orders_for_plate(v["plate"])
        if open_orders:
            orders_text = "، ".join(
                f"{w['tracking']} ({w['status']})" for w in open_orders)
            orders_line = f"  حکم کارهای باز: {orders_text}\n"
        else:
            orders_line = "  حکم کار باز: ندارد\n"
        lines.append(
            f"- {v['tracking']} | پلاک: {v['plate']} | {v['name']} | یگان: {unit_name}\n"
            f"{status_line}"
            f"{orders_line}"
            f"  آخرین مرحله چرخه: {cycle_name}\n"
            f"  مرحله فعلی: {stage['stage_name']} — {stage['next_step']}"
        )
    if truncated:
        lines.append(_truncated_note())
    return "\n".join(lines)


def search_repair_request(query: str) -> str:
    """درخواست‌های تعمیراتی را جستجو کن."""
    found = []
    truncated = False
    record = store.get_request(query)
    if record is not None:
        found = [record]
    else:
        found = _exact_plate_records("requests", query)
        if found:
            found, truncated = _cap(found, EXACT_PLATE_LIMIT)
        else:
            rows = store.search_requests_like(query, SEARCH_RESULT_LIMIT)
            found, truncated = _cap(rows, SEARCH_RESULT_LIMIT)
    if not found:
        return "درخواست تعمیراتی‌ای پیدا نشد."
    lines = []
    for r in found:
        faults = store.faults_for_request(r["tracking"])
        fault_text = "، ".join(f["description"] for f in faults) if faults else "—"
        # راوند ۵۴ (پیگیری): حکم کارهای درخواست با وضعیت هر کدام.
        orders = store.work_orders_for_request(r["tracking"])
        orders_text = ("، ".join(f"{w['tracking']} ({w['status']})" for w in orders)
                       if orders else "ندارد")
        lines.append(f"- {r['tracking']} | پلاک: {r['plate']} | وضعیت: {r['status']} | "
                     f"تاریخ: {r.get('date') or '—'} | خرابی‌ها: {fault_text} | "
                     f"حکم کارها: {orders_text} | {r['description']}")
    if truncated:
        lines.append(_truncated_note())
    return "\n".join(lines)


def search_evaluation(query: str) -> str:
    """ارزیابی‌ها را جستجو کن."""
    found = []
    truncated = False
    record = store.get_evaluation(query)
    if record is not None:
        found = [record]
    else:
        found = _exact_plate_records("evaluations", query)
        if found:
            found, truncated = _cap(found, EXACT_PLATE_LIMIT)
        else:
            rows = store.search_evaluations_like(query, SEARCH_RESULT_LIMIT)
            found, truncated = _cap(rows, SEARCH_RESULT_LIMIT)
    if not found:
        return "ارزیابی‌ای پیدا نشد."
    lines = [f"- {e['tracking']} | پلاک: {e['plate']} | زیرمجموعه: {e.get('subsystem') or '—'} | "
             f"تاریخ: {e.get('date') or '—'} | {e['summary']}"
             for e in found]
    if truncated:
        lines.append(_truncated_note())
    return "\n".join(lines)


def search_work_order(query: str) -> str:
    """حکم‌های کار را جستجو کن.

    راوند ۲۹: مثل بقیه جستجوها، پلاک دقیق اول چک می‌شود (قبلاً فقط
    زیررشته‌ای بود و «10» حکم کارهای پلاک «100» را هم می‌آورد).
    """
    found = []
    truncated = False
    record = store.get_work_order(query)
    if record is not None:
        found = [record]
    else:
        found = _exact_plate_records("work_orders", query)
        if found:
            found, truncated = _cap(found, EXACT_PLATE_LIMIT)
        else:
            rows = store.search_work_orders_like(query, SEARCH_RESULT_LIMIT)
            found, truncated = _cap(rows, SEARCH_RESULT_LIMIT)
    if not found:
        return "حکم کاری پیدا نشد."
    lines = []
    for w in found:
        cost = store.work_order_cost(w["tracking"])
        lines.append(f"- {w['tracking']} | پلاک: {w['plate']} | تعمیرگاه: {w['shop']} | "
                     f"وضعیت: {w['status']} | تاریخ: {w.get('date') or '—'} | هزینه: {cost['total']:,.0f}")
    if truncated:
        lines.append(_truncated_note())
    return "\n".join(lines)


# --- ابزارهای مقاله (Tavily) ---
def search_articles(query: str, max_results: int = 3) -> str:
    """با Tavily در وب مقاله سرچ کن و نتیجه را به صورت متن ساده بده."""
    if not config.TAVILY_API_KEY:
        return "کلید Tavily تنظیم نشده است؛ نمی‌توانم مقاله سرچ کنم."

    from tavily import TavilyClient

    client = TavilyClient(api_key=config.TAVILY_API_KEY)
    result = client.search(query=query, max_results=max_results, search_depth="basic")

    lines = []
    for item in result.get("results", []):
        lines.append(f"- {item.get('title')}\n  {item.get('url')}\n  {item.get('content', '')[:300]}")
    if not lines:
        return "مقاله‌ای پیدا نشد."
    return "\n".join(lines)


def read_article(url: str, max_chars: int = 3000) -> str:
    """متن یک مقاله را از روی لینکش بخوان.

    max_chars برای مدیریت توکن است: متن کامل مقاله ممکن است خیلی طولانی
    باشد، پس فقط اولش را برمی‌گردانیم.
    """
    if not config.TAVILY_API_KEY:
        return "کلید Tavily تنظیم نشده است؛ نمی‌توانم مقاله را بخوانم."

    from tavily import TavilyClient

    client = TavilyClient(api_key=config.TAVILY_API_KEY)
    result = client.extract(urls=[url])

    items = result.get("results", [])
    if not items:
        return "نتوانستم متن مقاله را بخوانم."
    text = items[0].get("raw_content", "")[:max_chars]
    if not text.strip():
        return "نتوانستم متن مقاله را بخوانم."
    return text


def run_tool(name: str, arguments: str) -> str:
    """ابزار را با آرگومان‌های مدل اجرا کن."""
    args = json.loads(arguments or "{}")
    if name == "register_equipment":
        return register_equipment(args.get("plate", ""), args.get("name", ""), args.get("kind", ""), args.get("unit", ""), args.get("extra"))
    if name == "set_equipment_unit":
        return set_equipment_unit(args.get("plate", ""), args.get("unit", ""))
    if name == "update_equipment_plate":
        return update_equipment_plate(args.get("old_plate", ""), args.get("new_plate", ""))
    if name == "assign_random_official_plates":
        return assign_random_official_plates()
    if name == "search_vehicle":
        return search_vehicle(args.get("query", ""))
    if name == "register_evaluation":
        return register_evaluation(args.get("plate", ""), args.get("subsystem", ""), args.get("summary", ""), args.get("note", ""), args.get("date"), args.get("extra"))
    if name == "register_fault":
        return register_fault(args.get("evaluation_id", ""), args.get("description", ""), args.get("subsystem", ""), args.get("severity"), args.get("impact"), args.get("bank_id", ""), args.get("extra"))
    if name == "search_fault_bank":
        return search_fault_bank(args.get("query", ""), args.get("vehicle_name", ""), args.get("subsystem", ""))
    if name == "register_repair_request":
        return register_repair_request(args.get("evaluation_id", ""), args.get("fault_ids"), args.get("description", ""), args.get("date"), args.get("extra"))
    if name == "approve_request":
        return approve_request(args.get("request_id", ""))
    if name == "reject_request":
        return reject_request(args.get("request_id", ""), args.get("reason", ""))
    if name == "cancel_work_order":
        return cancel_work_order(args.get("work_order_id", ""), args.get("reason", ""))
    if name == "register_work_order":
        return register_work_order(args.get("request_id", ""), args.get("garage", ""), args.get("date"), args.get("extra"))
    if name == "add_mechanic_to_work_order":
        return add_mechanic_to_work_order(args.get("work_order_id", ""), args.get("personnel", ""), args.get("hours_normal", 0), args.get("hours_overtime", 0))
    if name == "add_part_to_work_order":
        return add_part_to_work_order(args.get("work_order_id", ""), args.get("part_name", ""), args.get("quantity", 1), args.get("unit_price", 0))
    if name == "remove_mechanic_from_work_order":
        return remove_mechanic_from_work_order(args.get("work_order_id", ""), args.get("personnel", ""))
    if name == "remove_part_from_work_order":
        return remove_part_from_work_order(args.get("work_order_id", ""), args.get("part_name", ""))
    if name == "edit_mechanic_hours":
        return edit_mechanic_hours(args.get("work_order_id", ""), args.get("personnel", ""), args.get("normal_hours"), args.get("overtime_hours"))
    if name == "edit_part_in_work_order":
        return edit_part_in_work_order(args.get("work_order_id", ""), args.get("part", ""), args.get("quantity"), args.get("unit_price"), args.get("name"))
    if name == "complete_work_order":
        return complete_work_order(args.get("work_order_id", ""), args.get("end_date"))
    if name == "register_unit":
        return register_unit(args.get("name", ""), args.get("code", ""))
    if name == "search_unit":
        return search_unit(args.get("query", ""))
    if name == "register_garage":
        return register_garage(args.get("name", ""), args.get("city", ""), args.get("province", ""), args.get("unit", ""), args.get("manager_name", ""), args.get("manager_phone", ""), args.get("extra"))
    if name == "search_garage":
        return search_garage(args.get("query", ""))
    if name == "register_personnel":
        return register_personnel(args.get("first_name", ""), args.get("last_name", ""), args.get("national_id", ""), args.get("phone", ""), args.get("unit", ""), args.get("role", ""), args.get("specialty", ""), args.get("hourly_rate", 0), args.get("overtime_rate", 0), args.get("start_date"), args.get("extra"))
    if name == "search_personnel":
        return search_personnel(args.get("query", ""))
    if name == "add_mechanic_to_garage":
        return add_mechanic_to_garage(args.get("garage", ""), args.get("personnel", ""))
    if name in ("delete_equipment", "edit_equipment"):
        fields = {k: args[k] for k in ("name", "kind", "unit", "plate") if k in args}
        return (delete_equipment(args.get("equipment_id", ""))
                if name == "delete_equipment"
                else edit_equipment(args.get("equipment_id", ""), **fields))
    if name in ("delete_evaluation", "edit_evaluation"):
        fields = {k: args[k] for k in ("summary", "note", "subsystem", "date") if k in args}
        return (delete_evaluation(args.get("evaluation_id", ""))
                if name == "delete_evaluation"
                else edit_evaluation(args.get("evaluation_id", ""), **fields))
    if name in ("delete_fault", "edit_fault"):
        fields = {k: args[k] for k in ("description", "subsystem", "severity", "impact") if k in args}
        return (delete_fault(args.get("fault_id", ""))
                if name == "delete_fault"
                else edit_fault(args.get("fault_id", ""), **fields))
    if name in ("delete_repair_request", "edit_repair_request"):
        fields = {k: args[k] for k in ("description", "date") if k in args}
        return (delete_repair_request(args.get("request_id", ""))
                if name == "delete_repair_request"
                else edit_repair_request(args.get("request_id", ""), **fields))
    if name in ("delete_work_order", "edit_work_order"):
        fields = {k: args[k] for k in ("shop", "garage", "date", "end_date") if k in args}
        return (delete_work_order(args.get("work_order_id", ""))
                if name == "delete_work_order"
                else edit_work_order(args.get("work_order_id", ""), **fields))
    if name in ("delete_garage", "edit_garage"):
        fields = {k: args[k] for k in ("name", "city", "province", "unit", "manager_name", "manager_phone") if k in args}
        return (delete_garage(args.get("garage_id", ""))
                if name == "delete_garage"
                else edit_garage(args.get("garage_id", ""), **fields))
    if name in ("delete_personnel", "edit_personnel"):
        fields = {k: args[k] for k in ("first_name", "last_name", "national_id", "phone", "unit", "role", "specialty", "hourly_rate", "overtime_rate", "start_date", "active") if k in args}
        return (delete_personnel(args.get("personnel_code", ""))
                if name == "delete_personnel"
                else edit_personnel(args.get("personnel_code", ""), **fields))
    if name in ("delete_unit", "edit_unit"):
        fields = {k: args[k] for k in ("name", "code") if k in args}
        return (delete_unit(args.get("unit_code", ""))
                if name == "delete_unit"
                else edit_unit(args.get("unit_code", ""), **fields))
    if name == "delete_fault_bank_row":
        return delete_fault_bank_row(args.get("fault_bank_id", ""))
    if name == "run_report":
        return run_report(report=args.get("report", ""), plate=args.get("plate", ""), work_order=args.get("work_order", ""), sql=args.get("sql", ""))
    if name == "build_report":
        return build_report(entity=args.get("entity", ""), filters=args.get("filters"), sort_by=args.get("sort_by", ""), sort_dir=args.get("sort_dir", "asc"))
    if name == "search_repair_request":
        return search_repair_request(args.get("query", ""))
    if name == "search_evaluation":
        return search_evaluation(args.get("query", ""))
    if name == "search_work_order":
        return search_work_order(args.get("query", ""))
    if name == "search_articles":
        return search_articles(query=args.get("query", ""), max_results=args.get("max_results", 3))
    if name == "read_article":
        return read_article(url=args.get("url", ""))
    return f"ابزار ناشناخته: {name}"
