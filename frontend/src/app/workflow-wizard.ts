import { Component, Input } from '@angular/core';

// ویزارد کوچک چرخه نت — زیر جواب چت‌بات بعد از هر ثبت می‌آید:
// تجهیز ← ارزیابی ← خرابی ← درخواست تعمیراتی ← حکم کار.
// مرحله‌های انجام‌شده تیک سبز، مرحله فعلی نارنجی و درخشان، و یک
// خودروی کوچک از مرحله فعلی تا مرحله بعد می‌رود و برمی‌گردد تا
// چشم کاربر سمت قدم بعدی برود. در مرحله آخر خودرو به سمت ارزیابی
// برمی‌گردد تا چرخه (ارزیابی جدید بعد از تعمیر) دیده شود.
// stage یعنی آخرین مرحله‌ای که در همان پیام ثبت شده (۰ تا ۴).
const WIZARD_STAGES = [
  { icon: '🚗', label: 'ثبت تجهیز', caption: 'تجهیز ثبت شد — مرحله بعدی: ثبت ارزیابی' },
  { icon: '📋', label: 'ثبت ارزیابی', caption: 'ارزیابی ثبت شد — مرحله بعدی: ثبت خرابی (اگر خرابی هست)' },
  { icon: '🔧', label: 'ثبت خرابی', caption: 'خرابی ثبت شد — مرحله بعدی: درخواست تعمیراتی' },
  { icon: '📝', label: 'درخواست تعمیراتی', caption: 'درخواست ثبت شد — در انتظار تایید، بعد: حکم کار' },
  { icon: '🛠️', label: 'حکم کار', caption: 'حکم کار صادر شد — بعد از اتمام تعمیر، چرخه با ارزیابی جدید ادامه پیدا می‌کند' },
];

@Component({
  selector: 'app-workflow-wizard',
  standalone: true,
  template: `
    <div class="wizard" dir="rtl">
      <div class="steps">
        <div class="road"></div>
        <div class="fill" [style.width.%]="stage * 20"></div>
        <div
          class="car"
          [style.--from]="center(stage)"
          [style.--to]="center(nextStage)"
          [style.--dir]="nextStage > stage ? -1 : 1"
          aria-hidden="true"
        >
          <svg viewBox="0 0 124 46">
            <defs>
              <linearGradient id="wzBody" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stop-color="#bae6fd" /><stop offset=".28" stop-color="#38bdf8" />
                <stop offset=".55" stop-color="#2563eb" /><stop offset=".85" stop-color="#1e40af" />
                <stop offset="1" stop-color="#172f6e" />
              </linearGradient>
              <linearGradient id="wzGlass" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stop-color="#334155" /><stop offset=".45" stop-color="#0f2237" />
                <stop offset="1" stop-color="#060d18" />
              </linearGradient>
              <radialGradient id="wzRim" cx=".5" cy=".5" r=".5">
                <stop offset="0" stop-color="#f8fafc" /><stop offset=".55" stop-color="#cbd5e1" />
                <stop offset=".85" stop-color="#64748b" /><stop offset="1" stop-color="#334155" />
              </radialGradient>
              <filter id="wzBlur" x="-40%" y="-160%" width="180%" height="420%">
                <feGaussianBlur stdDeviation="2.2" />
              </filter>
            </defs>
            <ellipse cx="62" cy="42.5" rx="54" ry="3.2" fill="#000" opacity=".42" filter="url(#wzBlur)" />
            <path d="M7 31 C7 27 11 24.6 19 23.2 L33 20.6 C41 12.4 49.5 8.2 61.5 7.6 L77 7.6 C87.5 8 93.5 13 99.5 18.4 C108 19.8 114.5 22.4 115.6 26.4 C116.2 29.4 114.4 31.6 110 32.2 L103 32.6 A11.5 11.5 0 0 0 80 32.6 L45 32.6 A11.5 11.5 0 0 0 22 32.6 L13.5 32.2 C9.6 31.9 7 32 7 31 Z" fill="url(#wzBody)" />
            <path d="M37.5 20.2 C44.5 13 51.5 10 60.5 9.7 L62.5 9.7 L62.5 20.2 Z" fill="url(#wzGlass)" />
            <path d="M65.5 9.7 L76.5 9.7 C84.5 10.1 89.5 14 94.5 18.8 L65.5 20.2 Z" fill="url(#wzGlass)" />
            <path d="M44 19.6 L56 10.4 L61 10.2 L50 19.6 Z" fill="#e0f2fe" opacity=".28" />
            <path d="M70 19.6 L80 10.6 L84.5 11.6 L75.5 19.6 Z" fill="#e0f2fe" opacity=".20" />
            <path d="M14 24.6 C40 21.8 84 20.6 112 25.4" fill="none" stroke="#e0f2fe" stroke-width="1.1" opacity=".55" />
            <path d="M62.8 20.6 L62.8 31.8 M93 20.8 C94.5 24 95 28 94.6 31.8 M36 21 C35 24.5 34.8 28 35.2 31.8" fill="none" stroke="#0b2a5b" stroke-width=".9" opacity=".45" />
            <rect x="54" y="22.6" width="6.4" height="1.7" rx=".85" fill="#dbeafe" opacity=".85" />
            <rect x="84" y="22.6" width="6.4" height="1.7" rx=".85" fill="#dbeafe" opacity=".85" />
            <path d="M96.5 19.8 L101 17.6 Q103.4 17 103.2 19.4 L102.8 21.2 L97.4 21.4 Z" fill="#1d4ed8" stroke="#93c5fd" stroke-width=".7" />
            <path d="M106.5 23.4 L114.6 25.6 Q115.4 27.6 113.6 28.2 L107.5 27.4 Q105.8 25.2 106.5 23.4 Z" fill="#fef9c3" stroke="#fde68a" stroke-width=".7" />
            <path d="M8.2 25.2 L14.5 24.2 Q15.4 26.4 14.2 27.8 L8.6 27.6 Q7.6 26.4 8.2 25.2 Z" fill="#ef4444" stroke="#fca5a5" stroke-width=".7" />
            <path d="M20 32.6 L105 32.6" stroke="#0a1f44" stroke-width="1.6" opacity=".6" />
            <g>
              <circle cx="33.5" cy="32.6" r="10" fill="#0b0f16" />
              <circle cx="33.5" cy="32.6" r="10" fill="none" stroke="#1f2937" stroke-width="1.4" />
              <circle cx="33.5" cy="32.6" r="6.1" fill="url(#wzRim)" />
              <path d="M33.5 27.2 L34.6 31.4 L38.8 30.4 L35.6 33.2 L37.4 37.2 L33.5 34.8 L29.6 37.2 L31.4 33.2 L28.2 30.4 L32.4 31.4 Z" fill="#475569" />
              <circle cx="33.5" cy="32.6" r="1.7" fill="#e2e8f0" stroke="#64748b" stroke-width=".6" />
            </g>
            <g>
              <circle cx="91.5" cy="32.6" r="10" fill="#0b0f16" />
              <circle cx="91.5" cy="32.6" r="10" fill="none" stroke="#1f2937" stroke-width="1.4" />
              <circle cx="91.5" cy="32.6" r="6.1" fill="url(#wzRim)" />
              <path d="M91.5 27.2 L92.6 31.4 L96.8 30.4 L93.6 33.2 L95.4 37.2 L91.5 34.8 L87.6 37.2 L89.4 33.2 L86.2 30.4 L90.4 31.4 Z" fill="#475569" />
              <circle cx="91.5" cy="32.6" r="1.7" fill="#e2e8f0" stroke="#64748b" stroke-width=".6" />
            </g>
          </svg>
        </div>
        @for (s of stages; track s.label; let i = $index) {
          <div class="step" [class.done]="i < stage" [class.now]="i === stage">
            <div class="dot">{{ i < stage ? '✓' : s.icon }}</div>
            <div class="label">{{ s.label }}</div>
          </div>
        }
      </div>
      <div class="caption">{{ stages[stage].caption }}</div>
    </div>
  `,
  styles: [`
    .wizard {
      box-sizing: border-box;
      color: #eaf4ff;
      background: linear-gradient(150deg, #0a1f44 0%, #0d2f66 55%, #123a7d 100%);
      border: 1px solid rgba(125, 211, 252, .45);
      border-radius: 16px;
      padding: 16px 12px 10px;
      margin-top: 10px;
      box-shadow: 0 8px 24px rgba(2, 20, 60, .4), inset 0 1px 0 rgba(255, 255, 255, .18);
      overflow: hidden;
    }
    .steps {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      position: relative;
      margin-top: 32px;
    }
    .road {
      position: absolute; top: 15px; right: 9%; left: 9%; height: 7px; border-radius: 4px;
      background:
        repeating-linear-gradient(90deg, rgba(255,255,255,.85) 0 14px, transparent 14px 26px),
        linear-gradient(90deg, #1e3a5f, #1e3a5f);
      background-size: 26px 2px, 100% 100%;
      background-position: center;
      background-repeat: repeat-x, no-repeat;
      box-shadow: 0 2px 6px rgba(0,0,0,.35);
    }
    .fill {
      position: absolute; top: 15px; right: 10%; height: 7px; border-radius: 4px;
      background: linear-gradient(90deg, #22d3ee, #38bdf8, #2563eb);
      box-shadow: 0 0 12px rgba(56, 189, 248, .8);
      opacity: .9;
    }
    .step {
      position: relative; z-index: 2;
      display: flex; flex-direction: column; align-items: center; gap: 7px; width: 20%;
    }
    .dot {
      width: 38px; height: 38px; border-radius: 50%;
      display: flex; align-items: center; justify-content: center;
      font-size: 17px; color: #bfdbfe;
      background: rgba(255, 255, 255, .10);
      border: 2px solid rgba(147, 197, 253, .35);
      backdrop-filter: blur(4px);
    }
    .step.done .dot {
      background: linear-gradient(145deg, #34d399, #059669);
      border-color: #6ee7b7; color: #fff; font-weight: 800;
      box-shadow: 0 3px 12px rgba(5, 150, 105, .55);
    }
    .step.now .dot {
      background: linear-gradient(145deg, #fbbf24, #f97316);
      border-color: #fde68a; color: #fff;
      transform: scale(1.18);
      box-shadow: 0 0 0 6px rgba(251, 191, 36, .22), 0 6px 16px rgba(249, 115, 22, .55);
    }
    .label { font-size: 12px; line-height: 1.5; text-align: center; color: #93c5fd; }
    .step.done .label { color: #a7f3d0; }
    .step.now .label { color: #fde68a; font-weight: 800; }
    .car {
      position: absolute; top: -30px; width: 62px; height: 26px; z-index: 3;
      pointer-events: none;
      animation: wz-drive 3.4s ease-in-out infinite;
    }
    .car svg { width: 100%; height: 100%; overflow: visible; }
    @keyframes wz-drive {
      0%, 12% { right: var(--from); transform: translateX(50%) scaleX(var(--dir)); }
      32% { transform: translateX(50%) translateY(-1.6px) scaleX(var(--dir)); }
      50% { right: var(--to); transform: translateX(50%) scaleX(var(--dir)); }
      62% { right: var(--to); transform: translateX(50%) scaleX(calc(var(--dir) * -1)); }
      82% { transform: translateX(50%) translateY(-1.6px) scaleX(calc(var(--dir) * -1)); }
      100% { right: var(--from); transform: translateX(50%) scaleX(calc(var(--dir) * -1)); }
    }
    @media (prefers-reduced-motion: reduce) {
      .car { animation: none; right: var(--from); transform: translateX(50%) scaleX(var(--dir)); }
    }
    .caption { text-align: center; font-size: 13px; margin-top: 12px; color: #dbeafe; }
  `],
})
export class WorkflowWizardComponent {
  @Input() stage = 0;

  stages = WIZARD_STAGES;

  // مرحله بعد؛ بعد از حکم کار چرخه با ارزیابی جدید ادامه پیدا می‌کند
  get nextStage(): number {
    return this.stage < WIZARD_STAGES.length - 1 ? this.stage + 1 : 1;
  }

  // مرکز هر مرحله از سمت راست (چیدمان راست‌به‌چپ): ۱۰٪، ۳۰٪، ...
  center(i: number): string {
    return `${i * 20 + 10}%`;
  }
}
