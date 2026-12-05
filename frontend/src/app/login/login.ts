// صفحه لاگین (راوند ۶۲، دور چهارم) — ورودی اپ.
// پس‌زمینه صحنه زنده «OTP Blue Glass» از dev3.tech (ریل DggsAzGJYt8)
// است؛ کارت مرکزی شیشه‌ای با برش مورب؛ فیلد نام کاربری/رمز عبور
// ندارد — فقط یک دکمه «ورود به نت خودرویی». موقع زدن دکمه، سیل سبز
// موفقیت (~۱ ثانیه) روی پس‌زمینه می‌آید و بعد اسپلش پخش می‌شود.
// لاگین فعلاً نمایشی است: هیچ بک‌اند احراز هویتی نیست؛ وصل کردن
// احراز هویت واقعی یک قدم جداست — نه اینجا ساخته شده و نه وانمود
// می‌شود که امن است.
import { Component, EventEmitter, OnDestroy, Output, signal } from '@angular/core';
import { OtpBgComponent } from './otp-bg/otp-bg';

// یک دسته‌بندی — عکس در frontend/public/login/ است؛ اگر فایل عکس
// نبود، کارت همان گرادیان آبی + آیکن پشتیبان را نشان می‌دهد.
export interface LoginCategory {
  key: string;
  label: string;
  image: string;
  icon: string;
}

// هندسه یک کارت در رديف — جای عمودی (top)، مقیاس، شفافیت، چرخش.
// کارت‌ها از جلو به عقب چیده می‌شوند و هیچ دو کارتی هم‌پوشانی
// ندارند: کارت ۱۷۰ پیکسل است و فاصله بصری بین کارت‌های پی‌درپی
// ۲۲ پیکسل حساب شده (با مقیاس هر کارت و مرکز چرخش وسط کارت)؛
// هاور هم فقط ~۷ پیکسل از هر طرف اضافه می‌کند و در همین فاصله
// جا می‌شود. پس عددهای top را دست نزن مگر با همین حساب.
// رديف راست — کارت نزدیک (i=0) پایین‌ترین و بزرگ‌ترین است؛ هر کارت
// بعدی بالاتر، کوچک‌تر، شفاف‌تر و عقب‌تر می‌رود (پلکان بالا-به‌عقب).
const RIGHT_TRAIL: { top: number; s: number; o: number; ry: number }[] = [
  { top: 520, s: 1, o: 1, ry: -12 },
  { top: 338, s: 0.88, o: 0.85, ry: -14 },
  { top: 175, s: 0.78, o: 0.68, ry: -16 },
  { top: 27, s: 0.7, o: 0.52, ry: -18 },
];

// رديف چپ — کارت نزدیک (i=0) بالاترین و بزرگ‌ترین است؛ هر کارت بعدی
// پایین‌تر، کوچک‌تر، شفاف‌تر و عقب‌تر می‌رود (از جلو به عقب).
const LEFT_TRAIL: { top: number; s: number; o: number; ry: number }[] = [
  { top: 30, s: 1, o: 1, ry: 12 },
  { top: 212, s: 0.88, o: 0.85, ry: 14 },
  { top: 375, s: 0.78, o: 0.68, ry: 16 },
];

@Component({
  selector: 'app-login',
  imports: [OtpBgComponent],
  templateUrl: './login.html',
  styleUrl: './login.css',
})
export class LoginComponent implements OnDestroy {
  @Output() login = new EventEmitter<void>();

  // ۷ دسته‌بندی — ترتیب همان دور اول است؛ فقط تقسیمشان عوض شد
  readonly categories: LoginCategory[] = [
    { key: 'vehicle', label: 'خودرویی', image: 'login/vehicle.webp', icon: '🚙' },
    { key: 'naval', label: 'شناوری', image: 'login/naval.webp', icon: '🚢' },
    { key: 'aviation', label: 'هواپیمایی', image: 'login/aviation.webp', icon: '✈️' },
    { key: 'armored', label: 'زرهی', image: 'login/armored.webp', icon: '🛡️' },
    { key: 'airdefense', label: 'پدافندی', image: 'login/airdefense.webp', icon: '🎯' },
    { key: 'parts', label: 'قطعات', image: 'login/parts.webp', icon: '⚙️' },
    { key: 'weapons', label: 'سلاح', image: 'login/weapons.webp', icon: '🔫' },
  ];

  // راست ۴ کارت اول، چپ ۳ کارت آخر — فقط ۷ دسته هست؛ کارت هشتمی نیست
  readonly rightTrail = this.categories.slice(0, 4);
  readonly leftTrail = this.categories.slice(4);

  // سیل سبز موفقیت — موقع زدن دکمه true می‌شود؛ پس‌زمینه سبز
  // می‌شود و بعد از ~۱ ثانیه ورود فرستاده می‌شود
  readonly success = signal(false);
  private successTimer: ReturnType<typeof setTimeout> | null = null;

  // پارالاکس موس روی کارت لاگین — زاویه‌های کوچک (درجه)
  tiltX = signal(0);
  tiltY = signal(0);

  ngOnDestroy(): void {
    if (this.successTimer) clearTimeout(this.successTimer);
  }

  // جای عمودی یک کارت در رديف (top بر حسب پیکسل)
  trailTop(side: 'right' | 'left', i: number): number {
    return (side === 'right' ? RIGHT_TRAIL : LEFT_TRAIL)[i].top;
  }

  // چرخش و مقیاس همان کارت — عمق فقط با مقیاس + شفافیت + چرخش است؛
  // translateZ ندارد تا جای محاسبه‌شده جابه‌جا نشود
  trailTransform(side: 'right' | 'left', i: number): string {
    const g = (side === 'right' ? RIGHT_TRAIL : LEFT_TRAIL)[i];
    return `rotateY(${g.ry}deg) scale(${g.s})`;
  }

  // شفافیت همان کارت — کارت‌های عقب‌تر کم‌رنگ‌ترند
  trailOpacity(side: 'right' | 'left', i: number): number {
    return (side === 'right' ? RIGHT_TRAIL : LEFT_TRAIL)[i].o;
  }

  // پارالاکس موس روی کارت لاگین — حداکثر ‎±۶ درجه
  onPointerMove(event: PointerEvent) {
    const el = event.currentTarget as HTMLElement;
    const rect = el.getBoundingClientRect();
    const px = (event.clientX - rect.left) / rect.width - 0.5;
    const py = (event.clientY - rect.top) / rect.height - 0.5;
    this.tiltY.set(px * 12);
    this.tiltX.set(-py * 10);
  }

  resetTilt() {
    this.tiltX.set(0);
    this.tiltY.set(0);
  }

  // شیب کارت از پارالاکس موس
  cardTilt(): string {
    return `rotateX(${this.tiltX()}deg) rotateY(${this.tiltY()}deg)`;
  }

  // اگر عکس کارت لود نشد، عکس مخفی می‌شود و گرادیان + آیکن پشتیبان
  // (که زیر عکس است) دیده می‌شود — صفحه هیچ‌وقت تصویر خراب ندارد
  onCategoryImageError(event: Event) {
    const img = event.target as HTMLImageElement;
    img.style.display = 'none';
  }

  // ورود نمایشی — سیل سبز ~۱ ثانیه، بعد اسپلش؛ احراز هویت واقعی جدا
  // وصل می‌شود؛ کلیک دوباره موقع سیل نادیده گرفته می‌شود
  onSubmit() {
    if (this.success()) return;
    this.success.set(true);
    this.successTimer = setTimeout(() => this.login.emit(), 1000);
  }
}
