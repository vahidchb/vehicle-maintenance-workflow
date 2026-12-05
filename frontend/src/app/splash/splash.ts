// اسپلش لودینگ — قاب: تصویر لوگوی خودرو + «نت» (مدل ۶، انتخاب وحید؛ راوند ۵۸)
// راوند ۶۱، دور دوم: تونل نئونِ ریل DgfrlGsBIL7 — لوگو از ثانیه صفر
// به‌صورت سیلوئتِ تاریک دیده می‌شود، تونل فیروزه‌ای پشتش یکی‌یکی روشن
// می‌شود، لوگو در ~۳٫۸ ثانیه «روشن» می‌شود (بدون اسلاید/بزرگ‌شدن)، تونل
// محو می‌شود و لوگو ~۳٫۵ ثانیه تنها روی مشکیِ خالص می‌ماند، بعد محوِ
// آرام به اپ. کل اینترو ~۹٫۵ ثانیه (قبلاً ۴٫۵). کلیک/تپ ردش می‌کند؛
// اگر تایمرها به هر دلیل کار نکردند، انیمیشن CSS پشتیبان (host-kill)
// لایه را تا ~۱۲ ثانیه پنهان می‌کند. حرکت کمتر (prefers-reduced-motion):
// فقط لوگوی روشن + اینتروی کوتاه، بدون تونل. هیچ تماس شبکه‌ای ندارد و
// وابستگی تازه نمی‌خواهد.
import { Component, EventEmitter, OnDestroy, OnInit, Output, signal } from '@angular/core';

// چند میلی‌ثانیه اینترو کامل طول بکشد، بعد محو شروع می‌شود
// (دور دوم راوند ۶۱: از ۴۵۰۰ به ۹۵۰۰ — تونل + مکثِ تمیزِ ~۳٫۵ ثانیه‌ای روی لوگو)
const INTRO_MS = 9500;
// محو شدن چقدر طول بکشد (آرام‌تر — ۰٫۶ ثانیه)
const FADE_MS = 600;
// حرکت کمتر: فقط لوگوی روشن + اینتروی کوتاه (محو همان ۰٫۶ ثانیه می‌ماند
// تا با transition در CSS هم‌خوان باشد)
const INTRO_MS_REDUCED = 1200;

// یک قاب تونل: فقط شماره‌اش را می‌خواهد — اندازه و تأخیر از ‎--i در CSS می‌آیند
// (قاب ۰ درونی‌ترین/دورترین، قاب ۱۱ بیرونی‌ترین/نزدیک‌ترین)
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

  private hideTimer: ReturnType<typeof setTimeout> | null = null;
  private removeTimer: ReturnType<typeof setTimeout> | null = null;
  private introMs = INTRO_MS;
  private fadeMs = FADE_MS;

  // ۱۲ قاب مستطیلی تونل — یکی‌یکی از ۰٫۵ ثانیه روشن می‌شوند
  readonly tunnelFrames: number[] = Array.from({ length: 12 }, (_, i) => i);

  // ۸ جرقه ریز دور لوگو — موقع تثبیت لوگو (۴٫۵ تا ~۷ ثانیه) چشمک می‌زنند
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
    // حرکت کمتر: اینتروی کوتاه، بدون تونل (CSS هم همه انیمیشن‌ها را
    // به حالت نهایی‌شان می‌رساند — لوگو مستقیم روشن دیده می‌شود)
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
