import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  ApiService, DeleteBlocker, FormResult, GarageMechanics,
  PendingConfirmation, VehicleHistory,
} from '../api.service';

// تب «فرم‌ها» (راوند ۵۹) — جریان: اسم موضوع‌ها → گرید همان موضوع →
// «ثبت جدید» → فرم → ثبت با همان قدم workflow که چت صدا می‌زند.
// چت دست نخورده و سر جایش کار می‌کند؛ این تب راه دیگری برای همان
// قدم‌هاست، نه جایگزین آن.

// ستون‌های هر گرید — همان COLUMNS نمای گرید (app.ts)، برای اینکه
// گرید فرم‌ها دقیقاً همان گریدهای اپ را نشان بدهد.
const COLUMNS: Record<string, { key: string; label: string }[]> = {
  equipment: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'plate', label: 'پلاک' },
    { key: 'name', label: 'نام' },
    { key: 'kind', label: 'نوع' },
    { key: 'unit_name', label: 'یگان' },
  ],
  evaluations: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'plate', label: 'پلاک' },
    { key: 'subsystem', label: 'زیرمجموعه' },
    { key: 'date', label: 'تاریخ' },
    { key: 'summary', label: 'خلاصه' },
    { key: 'readiness', label: 'آمادگی ٪' },
    { key: 'status', label: 'وضعیت تجهیز' },
  ],
  faults: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'evaluation_id', label: 'ارزیابی' },
    { key: 'plate', label: 'پلاک' },
    { key: 'subsystem', label: 'زیرمجموعه' },
    { key: 'description', label: 'شرح خرابی' },
    { key: 'status', label: 'وضعیت' },
    { key: 'severity', label: 'دسته' },
    { key: 'impact', label: 'تاثیر ٪' },
  ],
  requests: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'plate', label: 'پلاک' },
    { key: 'evaluation_id', label: 'ارزیابی' },
    { key: 'fault_id', label: 'خرابی' },
    { key: 'status', label: 'وضعیت' },
    { key: 'date', label: 'تاریخ' },
    { key: 'description', label: 'شرح' },
  ],
  work_orders: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'request_id', label: 'درخواست' },
    { key: 'plate', label: 'پلاک' },
    { key: 'shop', label: 'تعمیرگاه' },
    { key: 'parts', label: 'قطعات' },
    { key: 'status', label: 'وضعیت' },
    { key: 'date', label: 'تاریخ' },
  ],
  units: [
    { key: 'code', label: 'کد' },
    { key: 'name', label: 'نام یگان' },
  ],
  garages: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'name', label: 'نام' },
    { key: 'city', label: 'شهر' },
    { key: 'province', label: 'استان' },
    { key: 'manager_name', label: 'مدیر' },
    { key: 'manager_phone', label: 'تلفن' },
  ],
  personnel: [
    { key: 'code', label: 'کد پرسنلی' },
    { key: 'first_name', label: 'نام' },
    { key: 'last_name', label: 'نام خانوادگی' },
    { key: 'national_id', label: 'کد ملی' },
    { key: 'phone', label: 'تلفن' },
    { key: 'unit_code', label: 'یگان' },
    { key: 'role', label: 'سمت' },
    { key: 'specialty', label: 'تخصص' },
    { key: 'hourly_rate', label: 'نرخ عادی' },
  ],
  fault_bank: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'vehicle_name', label: 'خودرو' },
    { key: 'subsystem', label: 'زیرمجموعه' },
    { key: 'title', label: 'عنوان خرابی' },
    { key: 'severity', label: 'دسته' },
  ],
};

// برچسب فارسی فیلدها برای پنل جزئیات ردیف — همان FIELD_LABELS نمای گرید.
const FIELD_LABELS: Record<string, string> = {
  tracking: 'شماره رهگیری',
  plate: 'پلاک',
  name: 'نام',
  kind: 'نوع',
  unit_name: 'یگان',
  subsystem: 'زیرمجموعه',
  note: 'توضیح',
  date: 'تاریخ',
  summary: 'خلاصه',
  evaluation_id: 'ارزیابی',
  description: 'شرح',
  fault_id: 'خرابی',
  request_id: 'درخواست',
  status: 'وضعیت',
  readiness: 'آمادگی ٪',
  severity: 'دسته',
  impact: 'تاثیر ٪',
  shop: 'تعمیرگاه',
  parts: 'قطعات',
  vehicle_name: 'خودرو',
  title: 'عنوان خرابی',
  code: 'کد',
  first_name: 'نام',
  last_name: 'نام خانوادگی',
  national_id: 'کد ملی',
  phone: 'تلفن',
  specialty: 'تخصص',
  hourly_rate: 'نرخ عادی',
  overtime_rate: 'نرخ اضافه‌کاری',
  city: 'شهر',
  province: 'استان',
  manager_name: 'مدیر',
  manager_phone: 'تلفن',
  unit_code: 'یگان',
  role: 'سمت',
  start_date: 'تاریخ شروع',
  end_date: 'تاریخ پایان',
  created_by: 'ثبت‌کننده',
};

type FormKind =
  | 'equipment' | 'evaluation' | 'fault' | 'repair-request'
  | 'work-order' | 'unit' | 'garage' | 'personnel' | null;

interface Topic {
  id: string;
  moduleKey: string;
  title: string;
  desc: string;
  step: string;
  form: FormKind;
  actionLabel: string;
}

const TOPICS: Topic[] = [
  { id: 'equipment', moduleKey: 'equipment', title: 'شناسنامه تجهیز', desc: 'لیست تجهیزات با جستجو — از همین‌جا برای هر خودرو ثبت ارزیابی بزن', step: 'قدم ۱', form: 'equipment', actionLabel: 'ثبت تجهیز تازه' },
  { id: 'evaluation', moduleKey: 'evaluations', title: 'ثبت ارزیابی', desc: 'بازدید خودرو و خلاصه آن — تاریخ شمسی', step: 'قدم ۲', form: 'evaluation', actionLabel: 'ثبت ارزیابی تازه' },
  { id: 'fault', moduleKey: 'faults', title: 'ثبت خرابی', desc: 'خرابی روی آخرین ارزیابی خودرو', step: 'قدم ۳', form: 'fault', actionLabel: 'ثبت خرابی تازه' },
  { id: 'repair-request', moduleKey: 'requests', title: 'درخواست تعمیراتی', desc: 'آماده‌کردن درخواست از خرابی‌های باز و تایید آن', step: 'قدم ۴', form: 'repair-request', actionLabel: 'ثبت درخواست تازه' },
  { id: 'work-order', moduleKey: 'work_orders', title: 'حکم کار', desc: 'ثبت حکم کار، تعمیرکار و قطعه، بستن یا لغو آن', step: 'قدم ۶', form: 'work-order', actionLabel: 'ثبت حکم کار تازه' },
  { id: 'unit', moduleKey: 'units', title: 'ثبت یگان', desc: 'یگان تازه با نام و کد', step: '—', form: 'unit', actionLabel: 'ثبت یگان تازه' },
  { id: 'garage', moduleKey: 'garages', title: 'ثبت تعمیرگاه', desc: 'تعمیرگاه تازه + اضافه‌کردن تعمیرکار به آن', step: '—', form: 'garage', actionLabel: 'ثبت تعمیرگاه تازه' },
  { id: 'personnel', moduleKey: 'personnel', title: 'ثبت پرسنل', desc: 'پرسنل با کد ملی، یگان، سمت و نرخ ساعت', step: '—', form: 'personnel', actionLabel: 'ثبت پرسنل تازه' },
  { id: 'fault-bank', moduleKey: 'fault_bank', title: 'بانک خرابی', desc: 'ردیف‌های بانک با ثبت خرابی ساخته می‌شوند — فقط برای دیدن', step: '—', form: null, actionLabel: '' },
];

interface FactoryPanel {
  id: string;
  title: string;
  topicIds: string[];
  zoomX: string;
  zoomY: string;
  zoomScale: number;
}

const PAGE_SIZE = 12;

// عدد انتهای شماره رهگیری (EV-6250366 → 6250366) — برای «آخرین» رکورد.
function trackNum(t: unknown): number {
  const s = String(t ?? '');
  const n = parseInt(s.split('-').pop() || '0', 10);
  return isNaN(n) ? 0 : n;
}

@Component({
  selector: 'app-forms',
  standalone: true,
  imports: [FormsModule],
  templateUrl: './forms.html',
  styleUrl: './forms.css',
})
export class FormsComponent {
  private api = inject(ApiService);

  topics = TOPICS;
  counts = signal<Record<string, number>>({});

  selectedTopic = signal<Topic | null>(null);
  records = signal<Record<string, unknown>[]>([]);
  gridLoading = signal(false);
  gridError = signal('');
  gridPage = signal(1);
  gridTotal = signal(0);
  // جستجوی شناسنامه تجهیز — بک‌اند q را فقط برای تجهیزها می‌فهمد (نام/پلاک/یگان).
  gridSearch = signal('');
  searchInput = '';
  gridTotalPages = computed(() => Math.max(1, Math.ceil(this.gridTotal() / PAGE_SIZE)));
  selectedRecord = signal<Record<string, unknown> | null>(null);

  // حذف رکورد از گرید (راوند ۵۷): اول مودال تایید «مطمئنی؟»؛ اگر
  // رکورد به جایی وصل بود حذف نمی‌شود و مودال «قابل حذف نیست» لیست
  // اتصال‌ها را با تعداد، نمونه، مسیر و دلیل نشان می‌دهد.
  deleteTarget = signal<Record<string, unknown> | null>(null);
  deleteBusy = signal(false);
  deleteBlocked = signal<{ message: string; blockers: DeleteBlocker[] } | null>(null);
  toast = signal('');

  // تعمیرکاران تعمیرگاه (راوند ۷۰): لیست + برداشتن با مودال تایید؛
  // روی حکم باز همان تعمیرگاه باشد سرور رد می‌کند و پیامش می‌آید.
  garageMechanics = signal<GarageMechanics | null>(null);
  garageMechanicsError = signal('');
  removeMechanicTarget = signal<{ code: string; name: string } | null>(null);
  removeMechanicBusy = signal(false);

  showForm = signal(false);
  formBusy = signal(false);
  formResult = signal<FormResult | null>(null);
  today = signal('');

  // نتیجه بارگذاری تاریخچه یک پلاک (برای فرم‌های وابسته به خودرو)
  history = signal<VehicleHistory | null>(null);
  historyLoading = signal(false);
  historyError = signal('');

  // کارت تاییدیه درخواست تعمیراتی (قدم ۴ — مثل مودال چت)
  pending = signal<PendingConfirmation | null>(null);
  confirming = signal(false);

  // --- ورودی‌های فرم‌ها (plain fields + ngModel) ---
  eq = { plate: '', name: '', kind: '', unit: '' };
  ev = { plate: '', subsystem: '', summary: '', date: '' };
  flt = { plate: '', description: '', subsystem: '', severity: 'عملیاتی مشروط', impact: 25 };
  req = { plate: '', checked: {} as Record<string, boolean> };
  wo = { plate: '', requestId: '', garage: '', date: '' };
  woPanel = { woId: '', mechanic: '', hoursNormal: 0, hoursOvertime: 0, partName: '', partQty: 1, partPrice: 0, endDate: '', cancelReason: '' };
  woLoaded = signal<Record<string, unknown> | null>(null);
  woCost = signal('');
  unit = { name: '', code: '' };
  garage = { name: '', city: '', province: '', unit: '', managerName: '', managerPhone: '', mechGarage: '', mechPersonnel: '' };
  personnel = { firstName: '', lastName: '', nationalId: '', phone: '', unit: '', role: '', specialty: '', hourlyRate: 0, overtimeRate: 0, startDate: '' };

  constructor() {
    this.api.getModules().subscribe({
      next: (res) => {
        const c: Record<string, number> = {};
        for (const m of res.modules) c[m.key] = m.count;
        this.counts.set(c);
      },
      error: () => undefined,
    });
    this.api.getToday().subscribe({
      next: (res) => this.today.set(res.today),
      error: () => undefined,
    });
  }

  countFor(moduleKey: string): number {
    return this.counts()[moduleKey] ?? 0;
  }

  // تابلوهای عکس کارخانه — هر تابلو به موضوع‌های واقعی همین کامپوننت می‌رسد.
  // زوم روی مرکز «آیکون» هر تابلوست (نه مرکز تابلو) و zoomScale طوری است که «کل آیکون»
  // در بنر ۵۲۰ پیکسلی بالای گرید و در نمای زوم‌شده کامل دیده شود و از کادر بیرون نزند.
  // مرکز و اندازه آیکون‌ها از خود عکس (factory-photo-icons.webp) با PIL اندازه‌گیری شد.
  factoryPanels: FactoryPanel[] = [
    // عناوین و موضوع تابلوها — به‌خواست وحید (۲۰۲۶-۱۲-۰۶): هر تابلو یک موضوع.
    // «شناسنامه تجهیز» = لیست تجهیزات با سرچ + ثبت ارزیابی از همان‌جا.
    // ثبت خرابی / ثبت یگان / بانک خرابی تابلویی ندارند (فقط در چت) — اگر جایی می‌خواهیشان بگو.
    { id: 'vehicles', title: 'درخواست تعمیراتی', topicIds: ['repair-request'], zoomX: '20.7%', zoomY: '18.4%', zoomScale: 3.4 },
    { id: 'evaluation', title: 'ارزیابی و بازرسی', topicIds: ['evaluation'], zoomX: '49.7%', zoomY: '20.7%', zoomScale: 4.0 },
    { id: 'requests', title: 'شناسنامه تجهیز', topicIds: ['equipment'], zoomX: '77.3%', zoomY: '22.5%', zoomScale: 4.3 },
    { id: 'parts', title: 'لیست پرسنل', topicIds: ['personnel'], zoomX: '17.9%', zoomY: '42.2%', zoomScale: 3.5 },
    { id: 'reports', title: 'تعمیرگاه ها', topicIds: ['garage'], zoomX: '49.6%', zoomY: '42.6%', zoomScale: 4.0 },
    { id: 'docs', title: 'حکم کار', topicIds: ['work-order'], zoomX: '78.1%', zoomY: '40.0%', zoomScale: 4.4 },
  ];
  selectedFactoryPanel = signal<FactoryPanel | null>(null);
  zoomedPanel = signal<string | null>(null);

  // مرکز تابلوی در حال زوم — مبدا بزرگ‌نمایی دوربین.
  zoomOriginX(): string {
    const id = this.zoomedPanel();
    return this.factoryPanels.find(p => p.id === id)?.zoomX ?? '50%';
  }

  zoomOriginY(): string {
    const id = this.zoomedPanel();
    return this.factoryPanels.find(p => p.id === id)?.zoomY ?? '50%';
  }

  zoomScale(): string {
    const id = this.zoomedPanel();
    const s = this.factoryPanels.find(p => p.id === id)?.zoomScale;
    return s ? String(s) : '1';
  }

  // کلیک روی تابلو: دوربین ۱٫۲ ثانیه جلو می‌رود تا تابلو بزرگ شود،
  // ۰٫۳ ثانیه مکث می‌کند، بعد گرید (تک‌موضوع) یا انتخاب‌گر (چندموضوع) خودش باز می‌شود —
  // برای باز شدن گرید لازم نیست دوباره کلیک کنی.
  // زوم روی همان تابلو می‌ماند تا دکمه برگشت زده شود (backToList پاکش می‌کند).
  openFactoryPanel(id: string): void {
    if (this.zoomedPanel()) return; // یک زوم در جریان است
    const panel = this.factoryPanels.find(p => p.id === id);
    if (!panel) return;
    this.zoomedPanel.set(id);
    window.setTimeout(() => {
      const matching = panel.topicIds
        .map(topicId => this.topics.find(t => t.id === topicId))
        .filter((topic): topic is Topic => !!topic);
      if (matching.length === 1) {
        this.openTopic(matching[0]);
      } else {
        this.selectedFactoryPanel.set(panel);
      }
    }, 1500);
  }

  factoryPanelTopics(): Topic[] {
    const panel = this.selectedFactoryPanel();
    if (!panel) return [];
    return panel.topicIds
      .map(topicId => this.topics.find(t => t.id === topicId))
      .filter((topic): topic is Topic => !!topic);
  }

  openFactoryTopic(topic: Topic): void {
    this.selectedFactoryPanel.set(null);
    this.openTopic(topic);
  }

  closeFactoryChooser(): void {
    this.selectedFactoryPanel.set(null);
    this.zoomedPanel.set(null);
  }

  // قالب آنگولار به String سراسری دسترسی ندارد — همین کمک‌کننده جایش است.
  str(v: unknown): string {
    return String(v ?? '');
  }

  columns(): { key: string; label: string }[] {
    const t = this.selectedTopic();
    return t ? COLUMNS[t.moduleKey] ?? [] : [];
  }

  // --- لیست موضوع‌ها → گرید ---
  openTopic(t: Topic): void {
    // زوم روی تابلو می‌ماند (بنر بالای گرید) تا دکمه برگشت زده شود.
    this.selectedFactoryPanel.set(null);
    this.selectedTopic.set(t);
    this.showForm.set(false);
    this.formResult.set(null);
    this.pending.set(null);
    this.selectedRecord.set(null);
    this.deleteTarget.set(null);
    this.deleteBlocked.set(null);
    this.toast.set('');
    this.history.set(null);
    this.historyError.set('');
    this.gridPage.set(1);
    this.loadGridPage();
  }

  backToList(): void {
    this.selectedFactoryPanel.set(null);
    this.zoomedPanel.set(null);
    this.selectedTopic.set(null);
    this.showForm.set(false);
    this.formResult.set(null);
    this.pending.set(null);
    this.selectedRecord.set(null);
    this.deleteTarget.set(null);
    this.deleteBlocked.set(null);
    this.toast.set('');
    this.history.set(null);
    this.woLoaded.set(null);
    this.woCost.set('');
  }

  loadGridPage(): void {
    const t = this.selectedTopic();
    if (!t) return;
    this.gridLoading.set(true);
    this.gridError.set('');
    const q = t.id === 'equipment' ? (this.gridSearch() || undefined) : undefined;
    this.api.getRecords(t.moduleKey, this.gridPage(), PAGE_SIZE, q).subscribe({
      next: (res) => {
        this.gridTotal.set(res.total);
        this.records.set(res.records);
        this.gridLoading.set(false);
      },
      error: () => {
        this.gridError.set('خطا: اول API پایتون را اجرا کن.');
        this.gridLoading.set(false);
      },
    });
  }

  setGridPage(page: number): void {
    const clamped = Math.min(Math.max(1, page), this.gridTotalPages());
    if (clamped === this.gridPage()) return;
    this.gridPage.set(clamped);
    this.selectedRecord.set(null);
    this.loadGridPage();
  }

  // عنوان تابلو برای برچسب روی عکس (یک منبع حقیقت: factoryPanels).
  factoryPanelTitle(id: string): string {
    return this.factoryPanels.find(p => p.id === id)?.title ?? '';
  }

  // جستجو در شناسنامه تجهیز (نام/پلاک/یگان) — Enter یا دکمه جستجو.
  applyGridSearch(): void {
    this.gridSearch.set(this.searchInput.trim());
    this.gridPage.set(1);
    this.selectedRecord.set(null);
    this.loadGridPage();
  }

  clearGridSearch(): void {
    this.searchInput = '';
    if (!this.gridSearch()) return;
    this.gridSearch.set('');
    this.gridPage.set(1);
    this.selectedRecord.set(null);
    this.loadGridPage();
  }

  // شناسنامه تجهیز: از ردیف خودرو مستقیم ثبت ارزیابی بزن —
  // پلاک از پیش پر می‌شود و دوربین هم به تابلوی ارزیابی می‌رود.
  registerEvaluationFor(rec: Record<string, unknown>): void {
    const plate = String(rec['plate'] ?? '').trim();
    if (!plate) return;
    const evTopic = this.topics.find(t => t.id === 'evaluation');
    if (!evTopic) return;
    this.ev.plate = plate;
    this.ev.subsystem = '';
    this.ev.summary = '';
    this.ev.date = '';
    this.zoomedPanel.set('evaluation');
    this.openTopic(evTopic);
    this.openForm();
  }

  gridPageNumbers(): number[] {
    const total = this.gridTotalPages();
    const current = this.gridPage();
    const start = Math.max(1, Math.min(current - 2, total - 4));
    const end = Math.min(total, start + 4);
    const pages: number[] = [];
    for (let p = start; p <= end; p++) pages.push(p);
    return pages;
  }

  statusClass(value: unknown): string {
    if (value === 'تایید شده') return 'badge badge-ok';
    if (value === 'در حال انجام') return 'badge badge-wait';
    if (value === 'اتمام شده') return 'badge badge-ok';
    if (value === 'در انتظار تایید') return 'badge badge-wait';
    if (value === 'رد شده') return 'badge badge-bad';
    if (value === 'لغو شده') return 'badge badge-info';
    if (value === 'عملیاتی') return 'badge badge-ok';
    if (value === 'عملیاتی مشروط') return 'badge badge-wait';
    if (value === 'غیر عملیاتی') return 'badge badge-bad';
    return 'badge badge-info';
  }

  selectRecord(rec: Record<string, unknown>): void {
    this.selectedRecord.set(rec);
  }

  closeDetail(): void {
    this.selectedRecord.set(null);
  }

  // شناسه رکورد گرید: tracking، و برای یگان/پرسنل code.
  recordId(rec: Record<string, unknown>): string {
    return String(rec['tracking'] ?? rec['code'] ?? '');
  }

  // برچسب خوانای رکورد برای مودال تایید حذف.
  recordLabel(rec: Record<string, unknown>): string {
    const id = this.recordId(rec);
    const name = [rec['name'], rec['title'], rec['description'],
      rec['plate'],
      [rec['first_name'], rec['last_name']].filter(Boolean).join(' ') || null,
    ].find((v) => v !== undefined && v !== null && String(v).trim() !== '');
    return name ? `${id} — ${name}` : id;
  }

  askDelete(rec: Record<string, unknown>): void {
    this.deleteBlocked.set(null);
    this.deleteTarget.set(rec);
  }

  cancelDelete(): void {
    if (!this.deleteBusy()) this.deleteTarget.set(null);
  }

  closeDeleteBlocked(): void {
    this.deleteBlocked.set(null);
  }

  confirmDelete(): void {
    const t = this.selectedTopic();
    const rec = this.deleteTarget();
    if (!t || !rec || this.deleteBusy()) return;
    const id = this.recordId(rec);
    this.deleteBusy.set(true);
    this.api.deleteRecord(t.moduleKey, id).subscribe({
      next: (res) => {
        this.deleteBusy.set(false);
        this.deleteTarget.set(null);
        if (res.ok && res.deleted) {
          // ردیف همان‌جا از گرید می‌رود؛ صفحه خالی شد یعنی صفحه قبل.
          const remaining = this.records().filter((r) => this.recordId(r) !== id);
          this.records.set(remaining);
          this.gridTotal.set(Math.max(0, this.gridTotal() - 1));
          const c = this.counts();
          if (c[t.moduleKey] !== undefined) {
            this.counts.set({ ...c, [t.moduleKey]: Math.max(0, c[t.moduleKey] - 1) });
          }
          if (this.selectedRecord() && this.recordId(this.selectedRecord()!) === id) {
            this.selectedRecord.set(null);
          }
          this.toast.set(res.message_fa);
          window.setTimeout(() => this.toast.set(''), 4000);
          if (remaining.length === 0 && this.gridPage() > 1) {
            this.setGridPage(this.gridPage() - 1);
          }
        } else {
          // وصل است: حذف نشد؛ مسیر و دلیل اتصال‌ها را نشان بده.
          this.deleteBlocked.set({ message: res.message_fa, blockers: res.blockers });
        }
      },
      error: () => {
        this.deleteBusy.set(false);
        this.deleteTarget.set(null);
        this.deleteBlocked.set({
          message: 'خطا: اول API پایتون را اجرا کن.', blockers: [],
        });
      },
    });
  }

  detailEntries(): { label: string; value: string }[] {
    const rec = this.selectedRecord();
    if (!rec) return [];
    return Object.entries(rec).map(([key, value]) => ({
      label: FIELD_LABELS[key] ?? key,
      value: String(value ?? ''),
    }));
  }

  // --- فرم ---
  openForm(): void {
    this.showForm.set(true);
    this.formResult.set(null);
    this.pending.set(null);
  }

  closeForm(): void {
    this.showForm.set(false);
    this.formResult.set(null);
    this.pending.set(null);
    this.gridPage.set(1);
    this.loadGridPage();
  }

  // تاریخچه یک پلاک — برای فرم‌هایی که به خودرو و آخرین ارزیابی‌اش نیاز دارند.
  // پلاک را همان‌طور که کاربر می‌نویسد می‌فرستیم؛ بک‌اند (R46) «ایران XX»،
  // ارقام فارسی و خط‌تیره جاافتاده را خودش می‌فهمد.
  loadHistory(plate: string): void {
    const p = (plate || '').trim();
    if (!p) {
      this.historyError.set('اول پلاک را بنویس.');
      return;
    }
    this.historyLoading.set(true);
    this.historyError.set('');
    this.history.set(null);
    this.api.getVehicleHistory(p).subscribe({
      next: (h) => {
        this.history.set(h);
        this.historyLoading.set(false);
        // خرابی‌های باز آخرین ارزیابی، پیش‌فرض برای درخواست تیک خورده‌اند
        const faults = this.openFaults();
        for (const f of faults) this.req.checked[String(f['tracking'])] = true;
      },
      error: () => {
        this.historyError.set('خودرویی با این پلاک پیدا نشد؛ اول تجهیز را ثبت کن.');
        this.historyLoading.set(false);
      },
    });
  }

  latestEvaluation(): Record<string, unknown> | null {
    const h = this.history();
    if (!h || !h.evaluations.length) return null;
    return [...h.evaluations].sort((a, b) => trackNum(b['tracking']) - trackNum(a['tracking']))[0];
  }

  openFaults(): Record<string, unknown>[] {
    const h = this.history();
    const ev = this.latestEvaluation();
    if (!h || !ev) return [];
    const requested = new Set<string>();
    for (const r of h.requests) {
      if (r['status'] !== 'رد شده' && r['fault_id']) requested.add(String(r['fault_id']));
    }
    return h.faults.filter(
      (f) => f['evaluation_id'] === ev['tracking']
        && f['status'] === 'باز'
        && !requested.has(String(f['tracking'])),
    );
  }

  approvedRequests(): Record<string, unknown>[] {
    const h = this.history();
    if (!h) return [];
    return [...h.requests]
      .filter((r) => r['status'] === 'تایید شده' || r['status'] === 'در حال انجام')
      .sort((a, b) => trackNum(b['tracking']) - trackNum(a['tracking']));
  }

  private submit(endpoint: string, body: Record<string, unknown>, after?: () => void): void {
    this.formBusy.set(true);
    this.formResult.set(null);
    this.api.submitForm(endpoint, body).subscribe({
      next: (res) => {
        this.formResult.set(res);
        this.formBusy.set(false);
        if (res.ok) {
          this.gridPage.set(1);
          this.loadGridPage();
          const c = this.counts();
          const t = this.selectedTopic();
          if (t && c[t.moduleKey] !== undefined) {
            this.counts.set({ ...c, [t.moduleKey]: c[t.moduleKey] + 1 });
          }
        }
        if (after) after();
      },
      error: () => {
        this.formResult.set({ ok: false, tracking: null, message: 'خطا: اول API پایتون را اجرا کن.' });
        this.formBusy.set(false);
      },
    });
  }

  submitEquipment(): void {
    this.submit('equipment', { plate: this.eq.plate, name: this.eq.name, kind: this.eq.kind, unit: this.eq.unit });
  }

  submitEvaluation(): void {
    this.submit('evaluation', {
      plate: this.ev.plate, subsystem: this.ev.subsystem,
      summary: this.ev.summary, date: this.ev.date || null,
    });
  }

  submitFault(): void {
    const ev = this.latestEvaluation();
    if (!ev) {
      this.formResult.set({ ok: false, tracking: null, message: 'اول پلاک را بارگذاری کن تا آخرین ارزیابی‌اش پیدا شود.' });
      return;
    }
    this.submit('fault', {
      evaluation_id: String(ev['tracking']),
      description: this.flt.description,
      subsystem: this.flt.subsystem || String(ev['subsystem'] ?? ''),
      severity: this.flt.severity,
      impact: this.flt.impact,
    });
  }

  submitRepairRequest(): void {
    const ev = this.latestEvaluation();
    if (!ev) {
      this.formResult.set({ ok: false, tracking: null, message: 'اول پلاک را بارگذاری کن تا آخرین ارزیابی‌اش پیدا شود.' });
      return;
    }
    const ids = this.openFaults()
      .filter((f) => this.req.checked[String(f['tracking'])])
      .map((f) => String(f['tracking']));
    this.submit('repair-request', { evaluation_id: String(ev['tracking']), fault_ids: ids }, () => {
      const res = this.formResult();
      if (res && res.needs_confirmation && res.summary) {
        this.pending.set(res.summary as unknown as PendingConfirmation);
      }
    });
  }

  // تایید/رد تاییدیه درخواست تعمیراتی — همان endpoint مودال چت.
  confirmPending(confirmed: boolean): void {
    const p = this.pending();
    if (!p) return;
    this.confirming.set(true);
    this.api.confirmRepairRequest(p.confirmation_id, confirmed, null).subscribe({
      next: (res) => {
        this.confirming.set(false);
        this.pending.set(null);
        this.formResult.set({ ok: res.ok, tracking: res.tracking, message: res.message });
        if (res.ok) {
          this.gridPage.set(1);
          this.loadGridPage();
        }
      },
      error: () => {
        this.confirming.set(false);
        this.formResult.set({ ok: false, tracking: null, message: 'خطا: اول API پایتون را اجرا کن.' });
      },
    });
  }

  submitWorkOrder(): void {
    this.submit('work-order', {
      request_id: this.wo.requestId, garage: this.wo.garage, date: this.wo.date || null,
    }, () => {
      const res = this.formResult();
      if (res && res.ok && res.tracking) this.woPanel.woId = res.tracking;
    });
  }

  loadWorkOrder(): void {
    const id = (this.woPanel.woId || '').trim().toUpperCase();
    if (!id) return;
    // جزئیات حکم کار با endpoint رکورد تکی خوانده می‌شود
    this.api.getRecord('work_orders', id).subscribe({
      next: (res) => {
        this.woLoaded.set(res.record);
        this.woCost.set('');
      },
      error: () => {
        this.woLoaded.set(null);
        this.formResult.set({ ok: false, tracking: null, message: `حکم کاری با شماره ${id} پیدا نشد.` });
      },
    });
  }

  submitWoMechanic(): void {
    this.submit('work-order-mechanic', {
      work_order_id: this.woPanel.woId, personnel: this.woPanel.mechanic,
      hours_normal: this.woPanel.hoursNormal, hours_overtime: this.woPanel.hoursOvertime,
    });
  }

  submitWoPart(): void {
    this.submit('work-order-part', {
      work_order_id: this.woPanel.woId, part_name: this.woPanel.partName,
      quantity: this.woPanel.partQty, unit_price: this.woPanel.partPrice,
    });
  }

  submitWoComplete(): void {
    this.submit('complete-work-order', {
      work_order_id: this.woPanel.woId, end_date: this.woPanel.endDate || null,
    }, () => this.loadWorkOrder());
  }

  submitWoCancel(): void {
    this.submit('cancel-work-order', {
      work_order_id: this.woPanel.woId, reason: this.woPanel.cancelReason,
    }, () => this.loadWorkOrder());
  }

  submitWoCost(): void {
    this.submit('work-order-cost', { work_order_id: this.woPanel.woId }, () => {
      const res = this.formResult();
      if (res) this.woCost.set(res.message);
    });
  }

  submitUnit(): void {
    this.submit('unit', { name: this.unit.name, code: this.unit.code });
  }

  submitGarage(): void {
    this.submit('garage', {
      name: this.garage.name, city: this.garage.city, province: this.garage.province,
      unit: this.garage.unit, manager_name: this.garage.managerName, manager_phone: this.garage.managerPhone,
    });
  }

  submitAssignMechanic(): void {
    this.submit('assign-mechanic-to-garage', {
      garage: this.garage.mechGarage, personnel: this.garage.mechPersonnel,
    });
  }

  // لیست تعمیرکاران تعمیرگاهی که در فیلد «تعمیرگاه» نوشته شده (راوند ۷۰).
  loadGarageMechanics(): void {
    const garage = this.garage.mechGarage.trim();
    this.garageMechanicsError.set('');
    if (!garage) {
      this.garageMechanicsError.set('اول تعمیرگاه را بنویس (نام یا GRG-…).');
      return;
    }
    this.api.garageMechanics(garage).subscribe({
      next: (res) => this.garageMechanics.set(res),
      error: (err) => {
        this.garageMechanics.set(null);
        this.garageMechanicsError.set(
          err?.error?.detail ?? 'خطا: اول API پایتون را اجرا کن.');
      },
    });
  }

  askRemoveMechanic(m: { code: string; name: string }): void {
    this.removeMechanicTarget.set(m);
  }

  cancelRemoveMechanic(): void {
    if (!this.removeMechanicBusy()) this.removeMechanicTarget.set(null);
  }

  confirmRemoveMechanic(): void {
    const target = this.removeMechanicTarget();
    const list = this.garageMechanics();
    if (!target || !list || this.removeMechanicBusy()) return;
    this.removeMechanicBusy.set(true);
    this.api.submitForm('remove-mechanic-from-garage', {
      garage: list.garage, personnel: target.code,
    }).subscribe({
      next: (res) => {
        this.removeMechanicBusy.set(false);
        this.removeMechanicTarget.set(null);
        this.formResult.set(res);
        if (res.ok) this.loadGarageMechanics();
      },
      error: () => {
        this.removeMechanicBusy.set(false);
        this.removeMechanicTarget.set(null);
        this.formResult.set({ ok: false, tracking: null, message: 'خطا: اول API پایتون را اجرا کن.' });
      },
    });
  }

  // قانون وحید (۲۰۲۶-۱۲-۱۴): ثبت پرسنل نام، نام خانوادگی و کد ملی
  // ۱۰ رقمی اجباری دارد تا دیتای تکراری ساخته نشود.
  personnelValid(): boolean {
    const digits = this.personnel.nationalId
      .replace(/[۰-۹]/g, (d) => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(d)))
      .replace(/[\s-]/g, '');
    return this.personnel.firstName.trim().length > 0
      && this.personnel.lastName.trim().length > 0
      && /^\d{10}$/.test(digits);
  }

  submitPersonnel(): void {
    if (!this.personnelValid()) return;
    this.submit('personnel', {
      first_name: this.personnel.firstName, last_name: this.personnel.lastName,
      national_id: this.personnel.nationalId, phone: this.personnel.phone,
      unit: this.personnel.unit, role: this.personnel.role, specialty: this.personnel.specialty,
      hourly_rate: this.personnel.hourlyRate, overtime_rate: this.personnel.overtimeRate,
      start_date: this.personnel.startDate || null,
    });
  }
}
