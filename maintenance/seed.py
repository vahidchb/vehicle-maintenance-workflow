"""داده نمایشی (seed) — برای اولین اجرا.

وقتی برنامه اجرا می‌شود (API یا ترمینال)، این داده‌ها یک بار در دیتابیس
ساخته می‌شوند تا گاراژ و گریدها خالی نباشند و کاربر بتواند سیستم را ببیند.

نکته مهم: داده‌ها با همان قدم‌های workflow ساخته می‌شوند
(ثبت تجهیز، ارزیابی، خرابی، درخواست، تایید، حکم کار، بستن حکم کار)،
نه با نوشتن مستقیم در جدول‌های store؛ پس ترتیب و شماره رهگیری‌ها
درست می‌مانند و درخواست‌ها REQ واقعی هستند (نه تاییدیه در انتظار).

راوند ۱۶: بازدید جدا حذف شد (ارزیابی همان بازدید است)؛ یگان،
تعمیرگاه، پرسنل و چرخه کامل بستن حکم کار → ارزیابی سیستمی هم
در seed هست تا بشود همه‌اش را دید.
"""
from . import store, vehicle_context, workflow


def _check(result: dict, step: str) -> str:
    """اگر قدم workflow موفق نبود، خطا بده؛ وگرنه شماره رهگیری را برگردان."""
    if not result.get("ok"):
        raise RuntimeError(f"seed خراب شد در قدم «{step}»: {result.get('message')}")
    return result["tracking"]


def _register_repair_request(evaluation_id: str, fault_id: str, description: str = "") -> str:
    """درخواست تعمیراتی را مثل کاربر واقعی بساز: اول تاییدیه، بعد تایید آن.

    register_repair_request_step فقط تاییدیه در انتظار می‌سازد؛
    confirm_repair_request_step آن را تایید می‌کند تا درخواست واقعی (REQ) ثبت شود.
    """
    pending = workflow.register_repair_request_step(evaluation_id, fault_id, description)
    if not pending.get("ok"):
        raise RuntimeError(f"seed خراب شد در ساخت تاییدیه درخواست: {pending.get('message')}")
    confirmed = workflow.confirm_repair_request_step(pending["confirmation_id"], True)
    return _check(confirmed, "تایید درخواست تعمیراتی")


def seed_demo_data() -> bool:
    """داده نمایشی را بساز و True برگردان.

    اگر قبلاً تجهیز ثبت شده باشد (یعنی داده هست)، چیزی نمی‌سازد و False
    برمی‌گرداند؛ پس صدا زدن دوباره‌اش هیچ رکورد تکراری نمی‌سازد.
    """
    # اگر تجهیز ثبت شده، یعنی داده هست؛ seed نکن.
    # راوند ۳۹: چک خالی‌بودن فقط با has_equipment (SELECT 1 ... LIMIT 1،
    # ~۰ میلی‌ثانیه) — قبلاً list_vehicles() صدا زده می‌شد که همه تجهیزها
    # + GROUP BY روی همه ارزیابی‌ها را می‌خواند و هر استارت بک‌اند روی
    # دیتابیس واقعی ~۱۰ ثانیه طول می‌کشید.
    if store.has_equipment():
        return False

    # --- راه‌اندازی: یگان، تعمیرگاه و پرسنل (پرسنل نت اول ثبت می‌شوند) ---
    store.get_or_create_unit("یگان اصفهان", "01")
    garage = store.add_garage("شهید همت", city="مشهد", province="خراسان رضوی",
                              unit="یگان اصفهان")
    mechanic_motor = store.add_personnel(
        "علی", "رضایی", phone="09150000000", unit="یگان اصفهان",
        role="مکانیک", specialty="موتور",
        hourly_rate=200000, overtime_rate=300000)
    mechanic_wheel = store.add_personnel(
        "حسن", "محمدی", phone="09150000001", unit="یگان اصفهان",
        role="مکانیک", specialty="چرخ",
        hourly_rate=180000, overtime_rate=270000)
    workflow.assign_mechanic_to_garage_step(garage["tracking"], mechanic_motor["code"])
    workflow.assign_mechanic_to_garage_step(garage["tracking"], mechanic_wheel["code"])

    # --- خودروی ۱: سمند LX با پلاک 123 ---
    _check(workflow.register_equipment_step("123", "سمند LX", "سواری", unit="یگان اصفهان"),
           "ثبت تجهیز سمند")

    # ارزیابی ۱ (موتور) → خرابی سیلندر (در بانک خرابی ثبت می‌شود)
    ev1 = _check(
        workflow.register_evaluation_step("123", "موتور", "سیلندر آسیب دیده است",
                                          note="بازدید دوره‌ای موتور"),
        "ارزیابی اول سمند",
    )
    _check(workflow.register_fault_step(ev1, "خرابی سیلندر", "موتور",
                                        severity="عملیاتی مشروط",
                                        impact=20), "خرابی سیلندر")

    # ارزیابی ۲ (موتور) → خرابی موتور
    ev2 = _check(
        workflow.register_evaluation_step("123", "موتور", "موتور خراب است",
                                          note="بازدید دوم موتور"),
        "ارزیابی دوم سمند",
    )
    flt2 = _check(
        workflow.register_fault_step(ev2, "خرابی موتور", "موتور",
                                     severity="غیر عملیاتی",
                                     impact=50), "خرابی موتور"
    )
    # درخواست تعمیراتی برای خرابی دوم (موتور)؛ تایید نمی‌شود
    # (وضعیت «در انتظار تایید» می‌ماند)
    _register_repair_request(ev2, flt2, "خرابی موتور")

    # --- خودروی ۲: پژو با پلاک 456 ---
    _check(workflow.register_equipment_step("456", "پژو", "سواری", unit="یگان اصفهان"),
           "ثبت تجهیز پژو")

    # ارزیابی ۱ (موتور) بدون خرابی (ارزیابی می‌تواند بدون خرابی باشد)
    _check(
        workflow.register_evaluation_step("456", "موتور", "خرابی مشاهده نشد",
                                          note="بازدید دوره‌ای"),
        "ارزیابی اول پژو",
    )

    # ارزیابی ۲ (چرخ) → خرابی لاستیک
    ev4 = _check(
        workflow.register_evaluation_step("456", "چرخ", "لاستیک آسیب دیده است",
                                          note="بازدید چرخ"),
        "ارزیابی دوم پژو",
    )
    flt4 = _check(
        workflow.register_fault_step(ev4, "خرابی لاستیک", "چرخ",
                                     severity="غیر عملیاتی",
                                     impact=50), "خرابی لاستیک"
    )
    # درخواست تعمیراتی برای خرابی لاستیک، بعد تایید و حکم کار
    # (حکم کار فقط بعد از تایید درخواست ممکن است)
    req2 = _register_repair_request(ev4, flt4, "خرابی لاستیک")
    _check(workflow.approve_request_step(req2), "تایید درخواست پژو")
    wo2 = _check(
        workflow.register_work_order_step(req2, "شهید همت"),
        "حکم کار پژو",
    )
    _check(workflow.add_mechanic_to_work_order_step(
        wo2, mechanic_wheel["code"], hours_normal=2, hours_overtime=0),
        "تعمیرکار حکم کار پژو")
    _check(workflow.add_part_to_work_order_step(
        wo2, "لاستیک بارز", quantity=1, unit_price=1500000),
        "قطعه حکم کار پژو")
    # بستن حکم کار: خرابی لاستیک «رفع شده» می‌شود و یک ارزیابی سیستمی
    # بدون خرابی ساخته می‌شود (چرخه کامل).
    _check(workflow.complete_work_order_step(wo2), "بستن حکم کار پژو")

    # --- خودروی ۳: پراید با پلاک 789 — فقط تجهیز، بدون هیچ سابقه‌ای ---
    _check(workflow.register_equipment_step("789", "پراید", "سواری", unit="یگان اصفهان"),
           "ثبت تجهیز پراید")

    # کانتکس هر خودرو را هم از اول بساز تا با اولین پیام، بلوک پلاک آماده باشد.
    for plate in ("123", "456", "789"):
        vehicle_context.refresh_vehicle_context(plate)
    return True
