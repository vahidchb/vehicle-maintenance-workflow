// اسپلش لودینگ — صحنه گاراژ + روشن‌شدن تدریجی لوگو از تاریکی (راوند ۶۲، دور سوم)
// بعد از لاگین: گاراژ تاریک → در بالا می‌رود → چراغ‌های خودرو روشن می‌شوند →
// خودرو از گاراژ بیرون می‌آید → تاریکی → لوگو کم‌کم از تاریکی نور می‌گیرد →
// مکثِ تمیز روی لوگوی روشن → محوِ آرام به اپ. کل اینترو ~۱۱٫۵ ثانیه.
// تونل نئونِ راوند ۶۱ حذف شد — صحنه گاراژ جای ورودی تونل را گرفت؛ دو لحظه‌ای
// که باید بمانند: بیرون آمدن خودرو از گاراژ، و روشن‌شدن تدریجی لوگو از تاریکی.
// کلیک/تپ ردش می‌کند؛ اگر تایمرها به هر دلیل کار نکردند، انیمیشن CSS پشتیبان
// (host-kill) لایه را تا ~۱۳٫۷ ثانیه پنهان می‌کند. حرکت کمتر
// (prefers-reduced-motion): فقط لوگوی روشن + اینتروی کوتاه، بدون گاراژ.
// اگر فایل splash-car.webp نباشد، سیلوئتِ CSS جای خودرو می‌نشیند —
// هیچ‌وقت تصویر خراب دیده نمی‌شود. هیچ تماس شبکه‌ای ندارد و وابستگی
// تازه نمی‌خواهد.
import { Component, EventEmitter, OnDestroy, OnInit, Output, signal } from '@angular/core';

// چند میلی‌ثانیه اینترو کامل طول بکشد، بعد محو شروع می‌شود
// (دور سوم راوند ۶۲: گاراژ ~۶٫۴ ثانیه + روشن‌شدن تدریجی لوگو + مکث ~۲ ثانیه‌ای)
const INTRO_MS = 11500;
// محو شدن چقدر طول بکشد (۰٫۶ ثانیه)
const FADE_MS = 600;
// حرکت کمتر: فقط لوگوی روشن + اینتروی کوتاه (محو همان ۰٫۶ ثانیه می‌ماند
// تا با transition در CSS هم‌خوان باشد)
const INTRO_MS_REDUCED = 1200;

// یک جرقه: فقط شماره‌اش را می‌خواهد — مکان و تأخیر از ‎--d در CSS می‌آیند
interface TunnelSparkle {
  id: number;
  left: number; // درصد از عرض
  top: number; // درصد از ارتفاع
  delay: number; // پله تأخیر چشمک (۰ تا ۷)
}

@Component({
  selector: 'app-splash',
  templateUrl: './splash.html',
  styleUrl: './splash.css',
})
export class SplashComponent implements OnInit, OnDestroy {
  @Output() done = new EventEmitter<void>();

  // true یعنی محو شدن شروع شده (کلاس leaving روی host)
  leaving = signal(false);

  // true یعنی فایل splash-car.webp پیدا نشد — سیلوئتِ CSS جای خودرو می‌نشیند
  carImgMissing = signal(false);

  private hideTimer: ReturnType<typeof setTimeout> | null = null;
  private removeTimer: ReturnType<typeof setTimeout> | null = null;
  private introMs = INTRO_MS;
  private fadeMs = FADE_MS;

  // ۸ جرقه ریز دور لوگو — موقع مکثِ پایانی (۹٫۸ تا ~۱۱٫۵ ثانیه) چشمک می‌زنند
  readonly sparkles: TunnelSparkle[] = [
    { id: 0, left: 24, top: 30, delay: 0 },
    { id: 1, left: 30, top: 68, delay: 2 },
    { id: 2, left: 68, top: 24, delay: 1 },
    { id: 3, left: 76, top: 62, delay: 3 },
    { id: 4, left: 42, top: 18, delay: 5 },
    { id: 5, left: 58, top: 78, delay: 4 },
    { id: 6, left: 18, top: 52, delay: 6 },
    { id: 7, left: 82, top: 40, delay: 7 },
  ];

  ngOnInit() {
    // حرکت کمتر: اینتروی کوتاه، بدون گاراژ (CSS هم همه انیمیشن‌ها را
    // به حالت نهایی‌شان می‌رساند — گاراژ محو، لوگو مستقیم روشن دیده می‌شود)
    if (
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    ) {
      this.introMs = INTRO_MS_REDUCED;
    }
    this.hideTimer = setTimeout(() => this.startLeaving(), this.introMs);
  }

  ngOnDestroy() {
    this.clearTimers();
  }

  // کلیک/تپ روی اسپلش — رد کردن فوری
  skip() {
    this.startLeaving();
  }

  private startLeaving() {
    if (this.leaving()) return;
    this.leaving.set(true);
    this.clearTimers();
    this.removeTimer = setTimeout(() => this.done.emit(), this.fadeMs);
  }

  private clearTimers() {
    if (this.hideTimer !== null) {
      clearTimeout(this.hideTimer);
      this.hideTimer = null;
    }
    if (this.removeTimer !== null) {
      clearTimeout(this.removeTimer);
      this.removeTimer = null;
    }
  }
}
