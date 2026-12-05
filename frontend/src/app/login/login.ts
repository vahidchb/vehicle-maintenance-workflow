// صفحه لاگین سه‌بعدی (راوند ۶۲) — ورودی اپ.
// کارت مرکزی با عمق واقعی (perspective + translateZ + پارالاکس موس)
// و ۷ دسته‌بندی دورش در یک حلقه سه‌بعدی که خودش می‌چرخد (کلیک یا
// فلش، کارت را جلو می‌آورد).
// لاگین فعلاً نمایشی است: هیچ بک‌اند احراز هویتی نیست و هر ورودی‌ای
// وارد اپ می‌شود؛ وصل کردن احراز هویت واقعی یک قدم جداست — نه
// اینجا ساخته شده و نه وانمود می‌شود که امن است.
import { Component, EventEmitter, OnDestroy, Output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

// یک دسته‌بندی دور صفحه — عکس در frontend/public/login/ است؛ اگر
// فایل عکس نبود، کارت همان گرادیان آبی + آیکن پشتیبان را نشان می‌دهد.
export interface LoginCategory {
  key: string;
  label: string;
  image: string;
  icon: string;
}

// قدم زاویه‌ای حلقه (۷ کارت → ~۵۱٫۴ درجه) و شعاع حلقه (پیکسل)
const RING_STEP = 360 / 7;
const RING_RADIUS = 430;
// چرخش خودکار حلقه هر چند میلی‌ثانیه یک کارت جلو می‌آید
const AUTO_ROTATE_MS = 4500;

@Component({
  selector: 'app-login',
  imports: [FormsModule],
  templateUrl: './login.html',
  styleUrl: './login.css',
})
export class LoginComponent implements OnDestroy {
  @Output() login = new EventEmitter<void>();

  username = signal('');
  password = signal('');

  // ۷ دسته‌بندی دور صفحه — ترتیب حلقه
  readonly categories: LoginCategory[] = [
    { key: 'vehicle', label: 'خودرویی', image: 'login/vehicle.webp', icon: '🚙' },
    { key: 'naval', label: 'شناوری', image: 'login/naval.webp', icon: '🚢' },
    { key: 'aviation', label: 'هواپیمایی', image: 'login/aviation.webp', icon: '✈️' },
    { key: 'armored', label: 'زرهی', image: 'login/armored.webp', icon: '🛡️' },
    { key: 'airdefense', label: 'پدافندی', image: 'login/airdefense.webp', icon: '🎯' },
    { key: 'parts', label: 'قطعات', image: 'login/parts.webp', icon: '⚙️' },
    { key: 'weapons', label: 'سلاح', image: 'login/weapons.webp', icon: '🔫' },
  ];

  // کارت جلویی حلقه — کلیک روی کارت یا فلش‌ها عوضش می‌کند
  activeIndex = signal(0);
  // مکث چرخش خودکار وقتی موس روی حلقه است
  ringPaused = signal(false);

  // پارالاکس موس روی کارت لاگین — زاویه‌های کوچک (درجه)
  tiltX = signal(0);
  tiltY = signal(0);

  private autoTimer: ReturnType<typeof setInterval> | null = null;

  constructor() {
    // حرکت کمتر: حلقه خودش نمی‌چرخد — کاربر با کلیک/فلش می‌چرخاند
    if (
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    ) {
      return;
    }
    this.autoTimer = setInterval(() => this.autoRotate(), AUTO_ROTATE_MS);
  }

  ngOnDestroy() {
    if (this.autoTimer !== null) {
      clearInterval(this.autoTimer);
      this.autoTimer = null;
    }
  }

  // چرخش خودکار — فقط وقتی موس روی حلقه نیست
  private autoRotate() {
    if (this.ringPaused()) return;
    this.nextCategory();
  }

  // چرخش کل حلقه — کارت فعال جلو می‌آید
  ringRotation(): string {
    return `rotateY(${-this.activeIndex() * RING_STEP}deg)`;
  }

  // جای هر کارت دور حلقه — زاویه خودش + فاصله عمق؛ کارت فعال کمی جلوتر
  cardTransform(i: number): string {
    const angle = i * RING_STEP;
    const front = i === this.activeIndex() ? ' scale(1.07)' : '';
    return `rotateY(${angle}deg) translateZ(${RING_RADIUS}px)${front}`;
  }

  selectCategory(i: number) {
    this.activeIndex.set(i);
  }

  prevCategory() {
    const n = this.categories.length;
    this.activeIndex.set((this.activeIndex() - 1 + n) % n);
  }

  nextCategory() {
    this.activeIndex.set((this.activeIndex() + 1) % this.categories.length);
  }

  pauseRing() {
    this.ringPaused.set(true);
  }

  resumeRing() {
    this.ringPaused.set(false);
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

  // ورود نمایشی — هر نام کاربری و رمزی قبول است؛ احراز هویت واقعی
  // جدا وصل می‌شود
  onSubmit() {
    this.login.emit();
  }
}
