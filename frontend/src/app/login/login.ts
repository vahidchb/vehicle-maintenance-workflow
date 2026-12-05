// صفحه لاگین سه‌بعدی (راوند ۶۲، دور دوم) — ورودی اپ.
// کارت مرکزی وسط می‌ماند؛ فیلد نام کاربری/رمز عبور حذف شد — فقط یک
// دکمه «ورود به نت خودرویی». به‌جای حلقه چرخان، دو رديف ثابت سه‌بعدی:
// راست ۴ کارت (بالا-راست، به عقب بالا می‌روند) و چپ ۳ کارت (از جلو
// به عقب). رعد و برق روی خود کارت‌ها هم هست (صاعقه + فلش نوبتی) و
// لایه توفان (`<app-storm />`) پشت کل صفحه است.
// لاگین فعلاً نمایشی است: هیچ بک‌اند احراز هویتی نیست؛ وصل کردن
// احراز هویت واقعی یک قدم جداست — نه اینجا ساخته شده و نه وانمود
// می‌شود که امن است.
import { Component, EventEmitter, Output, signal } from '@angular/core';
import { StormComponent } from '../storm/storm';

// یک دسته‌بندی — عکس در frontend/public/login/ است؛ اگر فایل عکس
// نبود، کارت همان گرادیان آبی + آیکن پشتیبان را نشان می‌دهد.
export interface LoginCategory {
  key: string;
  label: string;
  image: string;
  icon: string;
}

// هندسه یک کارت در رديف: جای عمودی، عمق، مقیاس، شفافیت، چرخش.
// رديف راست — کارت نزدیک (i=0) پایین‌ترین و بزرگ‌ترین است؛ هر کارت
// بعدی بالاتر، کوچک‌تر، شفاف‌تر و عقب‌تر می‌رود (پلکان بالا-به‌عقب).
const RIGHT_TRAIL: { y: number; z: number; s: number; o: number; ry: number }[] = [
  { y: 168, z: 0, s: 1, o: 1, ry: -10 },
  { y: 112, z: -130, s: 0.86, o: 0.82, ry: -14 },
  { y: 56, z: -260, s: 0.74, o: 0.66, ry: -18 },
  { y: 0, z: -390, s: 0.63, o: 0.5, ry: -22 },
];

// رديف چپ — کارت نزدیک (i=0) بالاترین و بزرگ‌ترین است؛ هر کارت بعدی
// پایین‌تر، کوچک‌تر، شفاف‌تر و عقب‌تر می‌رود (از جلو به عقب).
const LEFT_TRAIL: { y: number; z: number; s: number; o: number; ry: number }[] = [
  { y: 0, z: 0, s: 1, o: 1, ry: 10 },
  { y: 56, z: -140, s: 0.85, o: 0.8, ry: 14 },
  { y: 112, z: -280, s: 0.72, o: 0.6, ry: 18 },
];

// چرخه رعد روی کارت‌ها ۸ ثانیه است (در CSS) — هر کارت با تأخیر
// خودش در نوبت خودش صاعقه/فلش می‌زند؛ ۷ کارت × ~۱٫۱۵ ثانیه ≈ یک چرخه.
const BOLT_STEP_S = 1.15;

@Component({
  selector: 'app-login',
  imports: [StormComponent],
  templateUrl: './login.html',
  styleUrl: './login.css',
})
export class LoginComponent {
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

  // پارالاکس موس روی کارت لاگین — زاویه‌های کوچک (درجه)
  tiltX = signal(0);
  tiltY = signal(0);

  // جای سه‌بعدی یک کارت در رديف — translate3d + rotateY + مقیاس
  trailTransform(side: 'right' | 'left', i: number): string {
    const g = (side === 'right' ? RIGHT_TRAIL : LEFT_TRAIL)[i];
    return `translate3d(0, ${g.y}px, ${g.z}px) rotateY(${g.ry}deg) scale(${g.s})`;
  }

  // شفافیت همان کارت — کارت‌های عقب‌تر کم‌رنگ‌ترند
  trailOpacity(side: 'right' | 'left', i: number): number {
    return (side === 'right' ? RIGHT_TRAIL : LEFT_TRAIL)[i].o;
  }

  // تأخیر صاعقه/فلش این کارت در چرخه ۸ ثانیه‌ای — کارت‌ها نوبتی
  // می‌زنند؛ اندیس سراسری است (رديف چپ از ۴ شروع می‌شود)
  boltDelay(globalIndex: number): string {
    return `${(globalIndex * BOLT_STEP_S).toFixed(2)}s`;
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

  // ورود نمایشی — بدون نام کاربری و رمز عبور؛ احراز هویت واقعی جدا
  // وصل می‌شود
  onSubmit() {
    this.login.emit();
  }
}
