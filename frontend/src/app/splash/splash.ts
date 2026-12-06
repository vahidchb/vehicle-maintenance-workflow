// اسپلش گاراژ — سکانس وحید (اصلاحیه):
// ۰٫۰–۱٫۰ ثانیه: خاموش — ماشین تاریک و ساکت، هیچ نور و لرزشی نیست
// ۱٫۰ ثانیه: موتور روشن می‌شود — لرزشِ درجا شروع می‌شود، زنونِ کم‌نور
//   ظاهر می‌شود
// ۱٫۰–۲٫۵ ثانیه: حرکتِ آرام به چپ (کمی)
// ۲٫۵–۵٫۵ ثانیه: نزدیک‌شدنِ آرام به دوربین — اول‌شخص، ماشین به سمتِ ما
//   می‌آید؛ نور زنون با نزدیک‌شدن قوی‌تر می‌شود (کم‌نور → پرنور)
// ۵٫۵ ثانیه: فلشِ ناگهانی — کل صفحه یک‌باره کاملاً روشن می‌شود
//   (لحظه عبور ماشین از کنار ما)
// ۵٫۵–۶٫۵ ثانیه: ماشین از زاویه اول‌شخص عبور می‌کند و از کادر بیرون
//   می‌رود — برنمی‌گردد؛ عکس ماشین کامل حذف می‌شود
// ۶٫۵–۸٫۰ ثانیه: خاک از پشتِ جای ماشین سریع بلند می‌شود و بعد به زمین
//   می‌نشیند
// ۷٫۰–۹٫۲ ثانیه: لوگو تاریک شروع می‌شود و آرام روشن می‌شود
//   (سایه به روشن، آهسته) — به اندازه ماشین، جای ماشین
// ۹٫۲–۹٫۵ ثانیه: مکث تمیز — لوگوی روشن و کامل می‌ایستد
// ۹٫۵ ثانیه: محو شدن (۰٫۴۵ ثانیه) و حذف از DOM
// کلیک/تپ/Enter اول مستقیم می‌رود سراغ لوگو (۱٫۸ ثانیه می‌ماند و بعد
// خودش می‌رود)؛ ضربه دوم همان‌جا ردش می‌کند. اگر تایمرها به هر دلیل
// کار نکردند، یک انیمیشن CSS پشتیبان (host-kill) لایه را تا ۱۱ ثانیه
// پنهان می‌کند.
// چرخ‌ها و بدنه یک لایه‌اند و با هم حرکت می‌کنند؛ نور چراغ از جای
// خودِ چراغ می‌آید و با ماشین حرکت می‌کند — هیچ‌چیز نمی‌لنگد.
// خاک با Canvas 2D است؛ هیچ وابستگی تازه‌ای ندارد.
import {
  AfterViewInit,
  Component,
  ElementRef,
  EventEmitter,
  OnDestroy,
  OnInit,
  Output,
  ViewChild,
  signal,
} from '@angular/core';

// چند میلی‌ثانیه اینترو کامل طول بکشد، بعد محو شروع می‌شود
const INTRO_MS = 9500;
// محو شدن چقدر طول بکشد
const FADE_MS = 450;
// لحظه بلندشدن خاکِ خروج — بعد از رفتن ماشین، از پشت جای ماشین
const DUST_EXIT_MS = 6500;

interface DustParticle {
  x: number;
  y: number;
  vx: number; // px بر ثانیه
  vy: number;
  r: number;
  alpha: number;
  maxAlpha: number;
  life: number; // ثانیه گذشته
  maxLife: number;
  shade: number; // 0 = آبی روشن، 1 = سفیدِ دودی
  groundY: number; // سطح زمین — ذره بعد از نشستن همین‌جا می‌ماند
  settled: boolean; // روی زمین نشسته است
  settleT: number; // ثانیه گذشته از نشستن (برای محو شدن)
}

@Component({
  selector: 'app-splash',
  templateUrl: './splash.html',
  styleUrl: './splash.css',
})
export class SplashComponent implements OnInit, AfterViewInit, OnDestroy {
  @Output() done = new EventEmitter<void>();

  @ViewChild('garageStage') garageStage!: ElementRef<HTMLDivElement>;
  @ViewChild('dustCanvas') dustCanvas!: ElementRef<HTMLCanvasElement>;

  // true یعنی محو شدن شروع شده (کلاس leaving روی host)
  leaving = signal(false);
  // true یعنی کاربر رد کرده و مستقیم سراغ لوگو رفته (کلاس skipped)
  skipped = signal(false);

  private hideTimer: ReturnType<typeof setTimeout> | null = null;
  private removeTimer: ReturnType<typeof setTimeout> | null = null;
  private rafId = 0;
  private dustStart = 0;
  private lastFrame = 0;
  private exitDone = false;
  private particles: DustParticle[] = [];
  private dotSprite: HTMLCanvasElement | null = null;
  private dotSpriteBlue: HTMLCanvasElement | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private reducedMotion = false;

  ngOnInit() {
    this.hideTimer = setTimeout(() => this.startLeaving(), INTRO_MS);
  }

  ngAfterViewInit() {
    this.reducedMotion = window.matchMedia(
      '(prefers-reduced-motion: reduce)',
    ).matches;
    if (this.reducedMotion) return; // بدون انیمیشن: فقط لوگو، بی‌حرکت
    this.setupDustCanvas();
    this.resizeObserver = new ResizeObserver(() => this.sizeDustCanvas());
    this.resizeObserver.observe(this.garageStage.nativeElement);
    this.dustStart = performance.now();
    this.lastFrame = this.dustStart;
    this.rafId = requestAnimationFrame((t) => this.dustTick(t));
  }

  ngOnDestroy() {
    this.clearTimers();
    this.stopDust();
  }

  // کلیک/تپ روی اسپلش — ضربه اول مستقیم می‌رود سراغ لوگو (لوگو
  // ۱٫۸ ثانیه می‌ماند و بعد خودش می‌رود)؛ ضربه دوم همان‌جا ردش می‌کند
  skip() {
    if (this.skipped()) {
      this.startLeaving();
      return;
    }
    this.skipped.set(true);
    this.clearTimers();
    this.stopDust();
    this.hideTimer = setTimeout(() => this.startLeaving(), 1800);
  }

  private startLeaving() {
    if (this.leaving()) return;
    this.leaving.set(true);
    this.clearTimers();
    this.stopDust();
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

  // ---------- خاک (Canvas 2D) ----------
  private makeDotSprite(rgb: string): HTMLCanvasElement {
    const s = document.createElement('canvas');
    s.width = 32;
    s.height = 32;
    const c = s.getContext('2d');
    if (!c) return s;
    const g = c.createRadialGradient(16, 16, 0, 16, 16, 16);
    g.addColorStop(0, `rgba(${rgb},0.9)`);
    g.addColorStop(0.4, `rgba(${rgb},0.35)`);
    g.addColorStop(1, `rgba(${rgb},0)`);
    c.fillStyle = g;
    c.fillRect(0, 0, 32, 32);
    return s;
  }

  private setupDustCanvas() {
    // نقطه نرمِ آماده — هر ذره همین را می‌کشد (سریع‌تر از گرادیانِ هر فریم)
    this.dotSprite = this.makeDotSprite('226, 232, 240'); // سفیدِ دودی
    this.dotSpriteBlue = this.makeDotSprite('147, 197, 253'); // آبی روشن
    this.sizeDustCanvas();
  }

  private sizeDustCanvas() {
    const canvas = this.dustCanvas.nativeElement;
    const rect = this.garageStage.nativeElement.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.max(1, Math.round(rect.width * dpr));
    canvas.height = Math.max(1, Math.round(rect.height * dpr));
  }

  private stopDust() {
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = 0;
    }
    this.resizeObserver?.disconnect();
    this.resizeObserver = null;
  }

  private stageRect(): DOMRect {
    return this.garageStage.nativeElement.getBoundingClientRect();
  }

  // نقطه چرخ‌ها در مختصات صحنه (درصد) — دسکتاپ: تصویر ۱۶:۹ کامل دیده
  // می‌شود؛ موبایل (عمودی): تصویر کراپ می‌شود و چرخ جلو وسط کادر است
  private wheelPoints(rect: DOMRect): { x: number; y: number }[] {
    if (rect.width < rect.height) {
      // عمودی: چرخ جلو حوالی ۴۱٪ عرض، ۷۰٪ ارتفاع؛ چرخ عقب بیرون کادر است
      return [{ x: rect.width * 0.41, y: rect.height * 0.7 }];
    }
    return [
      { x: rect.width * 0.33, y: rect.height * 0.69 }, // چرخ عقب
      { x: rect.width * 0.67, y: rect.height * 0.69 }, // چرخ جلو
    ];
  }

  private spawnExitBurst() {
    // خاکِ خروج — بعد از رفتن ماشین، از پشتِ جای ماشین (زیر بدنه،
    // همان‌جا که چرخ‌ها بودند) سریع بلند می‌شود و بعد با جاذبه به زمین
    // برمی‌گردد و می‌نشیند؛ تا موقعِ روشن‌شدن کامل لوگو خاک نشسته است.
    // سرعت اولیه زیاد است (۲۰۰–۳۴۰ پیکسل بر ثانیه به بالا) تا بلندشدن
    // سریع خوانده شود؛ اوج ۷۰–۱۹۰ پیکسل، بعد سقوط به همان سطح زمین.
    const rect = this.stageRect();
    const pts = this.wheelPoints(rect);
    const xs = pts.map((p) => p.x);
    const minX = Math.min(...xs) - rect.width * 0.06;
    const maxX = Math.max(...xs) + rect.width * 0.18;
    const n = rect.width < rect.height ? 70 : 90;
    for (let i = 0; i < n; i++) {
      const y = rect.height * (0.68 + Math.random() * 0.05);
      this.particles.push({
        x: minX + Math.random() * (maxX - minX),
        y,
        vx: (Math.random() - 0.5) * 30,
        vy: -(200 + Math.random() * 140),
        r: 2 + Math.random() * 3.2,
        alpha: 0,
        maxAlpha: 0.28 + Math.random() * 0.27,
        life: 0,
        maxLife: 1.8 + Math.random() * 0.5,
        shade: Math.random(),
        groundY: y,
        settled: false,
        settleT: 0,
      });
    }
  }

  private dustTick(now: number) {
    const canvas = this.dustCanvas.nativeElement;
    const ctx = canvas.getContext('2d');
    if (!ctx || !this.dotSprite) return;
    const rect = this.stageRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const dt = Math.min((now - this.lastFrame) / 1000, 0.05);
    this.lastFrame = now;
    const elapsed = now - this.dustStart;

    if (elapsed >= DUST_EXIT_MS && !this.exitDone) {
      this.exitDone = true;
      this.spawnExitBurst();
    }

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, rect.width, rect.height);

    const alive: DustParticle[] = [];
    for (const p of this.particles) {
      p.life += dt;
      if (p.life >= p.maxLife) continue;
      if (p.settled) {
        // روی زمین نشسته — در ۰٫۶ ثانیه محو می‌شود
        p.settleT += dt;
        p.alpha = p.maxAlpha * Math.max(0, 1 - p.settleT / 0.6);
      } else {
        // بلندشدن سریع، بعد جاذبه برمی‌گرداندش به همان سطح زمین
        p.vy += 300 * dt;
        p.vx *= 1 - 0.6 * dt;
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        if (p.y >= p.groundY && p.vy > 0) {
          p.y = p.groundY;
          p.vy = 0;
          p.settled = true;
        }
        const k = p.life / p.maxLife;
        p.alpha = p.maxAlpha * (k < 0.08 ? k / 0.08 : 1);
      }
      const sprite = p.shade < 0.5 ? this.dotSpriteBlue! : this.dotSprite!;
      ctx.globalAlpha = Math.max(0, p.alpha);
      ctx.drawImage(
        sprite,
        p.x - p.r * 2,
        p.y - p.r * 2,
        p.r * 4,
        p.r * 4,
      );
      alive.push(p);
    }
    ctx.globalAlpha = 1;
    this.particles = alive;

    if (elapsed < INTRO_MS + 400 && !this.leaving()) {
      this.rafId = requestAnimationFrame((t) => this.dustTick(t));
    }
  }
}
