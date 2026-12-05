// اسپلش لودینگ — قاب پایانی: تصویر لوگوی خودرو + «نت» (مدل ۶، انتخاب وحید؛ راوند ۵۸)
// موقع بوت اپ روی همه‌چیز می‌آید: اول نورهای آبی «جمع» می‌شوند و در
// مرکز یک گوی سفیدِ داغ روشن می‌شود (core)، بعد حلقه‌ای از ذره‌های
// فیروزه‌ای به بیرون می‌پاشد (burst)، بعد حلقه ضخیم فیروزه‌ای دور لوگو
// کشیده می‌شود و تصویر لوگو با محو و بزرگ‌شدن فرود می‌آید و آرام می‌ایستد.
// در پایان کل لایه محو می‌شود. کلیک/تپ ردش می‌کند؛ اگر تایمرها به هر دلیل
// کار نکردند، یک انیمیشن CSS پشتیبان (host-kill) لایه را تا ۵ ثانیه
// پنهان می‌کند. هیچ تماس شبکه‌ای ندارد و وابستگی تازه نمی‌خواهد.
import { Component, EventEmitter, OnDestroy, OnInit, Output, signal } from '@angular/core';

// چند میلی‌ثانیه اینترو کامل طول بکشد، بعد محو شروع می‌شود
const INTRO_MS = 2800;
// محو شدن چقدر طول بکشد
const FADE_MS = 450;

interface SplashParticle {
  id: number;
  left: number; // درصد از عرض
  top: number; // درصد از ارتفاع
  size: number; // px
  delay: number; // ثانیه — شروع حرکت
  dur: number; // ثانیه — طول حرکت
  dx: string; // جابه‌جایی به سمت مرکز (مثلا -12vw)
  dy: string;
}

interface SplashBurstParticle {
  id: number;
  size: number; // px
  delay: number; // ثانیه — شروع پاشش (همه حوالی لحظه انفجار)
  dur: number; // ثانیه — طول پرواز به بیرون
  bx: string; // جابه‌جایی شعاعی به بیرون (مثلا 120px)
  by: string;
}

// تصادفی قطعی (seed ثابت) تا چیدمان ذره‌ها در هر بار لود یکی باشد
function mulberry32(seed: number) {
  let a = seed;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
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

  // ۲۶ ذره نور آبی که از اطراف به سمت مرکز (گوی داغ) کشیده می‌شوند —
  // همه تا ~۰٫۹ ثانیه به مرکز می‌رسند تا گوی روشن شود (قبلاً تا ۵۵٪
  // مسیر می‌رفتند و تا ۲٫۳ ثانیه پخش بودند)
  readonly particles: SplashParticle[] = (() => {
    const rand = mulberry32(20261205);
    const list: SplashParticle[] = [];
    for (let i = 0; i < 26; i++) {
      const left = 4 + rand() * 92;
      const top = 6 + rand() * 88;
      list.push({
        id: i,
        left,
        top,
        size: 2 + rand() * 4,
        delay: 0.05 + rand() * 0.8,
        dur: 0.55 + rand() * 0.35,
        // جابه‌جایی تا مرکز گوی (۵۰٪ عرض، ۴۶٪ ارتفاع — مرکز حلقه)
        dx: `${((50 - left) * 0.95).toFixed(1)}vw`,
        dy: `${((46 - top) * 0.95).toFixed(1)}vh`,
      });
    }
    return list;
  })();

  // ۱۸ ذره فیروزه‌ای که لحظه انفجار (~۰٫۹ ثانیه) از گوی به بیرون
  // می‌پاشند — حلقه ذره‌ها دور هسته، مثل فریم وسط ریل مرجع
  readonly burstParticles: SplashBurstParticle[] = (() => {
    const rand = mulberry32(20261205);
    const list: SplashBurstParticle[] = [];
    for (let i = 0; i < 18; i++) {
      const angle = rand() * Math.PI * 2;
      const radius = 70 + rand() * 130; // ۷۰ تا ۲۰۰ پیکسل از مرکز
      list.push({
        id: i,
        size: 3 + rand() * 4,
        delay: 0.9 + rand() * 0.15,
        dur: 0.6 + rand() * 0.4,
        bx: `${(Math.cos(angle) * radius).toFixed(0)}px`,
        by: `${(Math.sin(angle) * radius).toFixed(0)}px`,
      });
    }
    return list;
  })();

  ngOnInit() {
    this.hideTimer = setTimeout(() => this.startLeaving(), INTRO_MS);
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
    this.removeTimer = setTimeout(() => this.done.emit(), FADE_MS);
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
