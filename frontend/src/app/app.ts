import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, ChartSpec, ModuleInfo, PendingConfirmation, PendingWorkOrderGrouping, ReportJob, ReportSpec, StageInfo, VehicleHistory } from './api.service';
import { CarViewerComponent } from './car-viewer';
import { FormsComponent } from './forms/forms';
import { LoginComponent } from './login/login';
import { SplashComponent } from './splash/splash';
import { WorkflowWizardComponent } from './workflow-wizard';

// هر صفحه گاراژ چند کارت نشان می‌دهد — فقط همین صفحه از سرور می‌آید
// (راوند ۲۴: پیجینگ سمت سرور)؛ با زیاد شدن خودروها لود صفحه سبک می‌ماند.
// راوند ۲۷: ۱۲ تا تا ردیف آخر صفحه هم پر شود.
const GARAGE_PAGE_SIZE = 12;

// هر صفحه گرید چند ردیف نشان می‌دهد (راوند ۲۴: پیجینگ سمت سرور).
const GRID_PAGE_SIZE = 12;

// ساعت ثبت پیام — لحظه ساخت پیام، به‌صورت ISO؛ نمایشش با messageTime است.
const nowIso = () => new Date().toISOString();

interface ChatMessage {
  role: 'user' | 'bot';
  text: string;
  usedTool?: boolean;
  // ساعت ثبت پیام (ISO) — زیر هر پیام در چت نمایش داده می‌شود
  ts: string;
  // اگر این پیام جواب گزارش‌ساز است، spec گزارش — دکمه دانلود PDF زیر پیام می‌آید
  report?: ReportSpec;
  // خطای آخرین تلاش دانلود PDF همین پیام — زیر همان دکمه نشان داده
  // می‌شود و دانلود موفق بعدی پاکش می‌کند (پیام جدا در چت برای همیشه
  // می‌ماند و بعد از دانلود موفق هم «ناموفق» دیده می‌شد).
  reportError?: string;
  // جاب PDF پس‌زمینه همین پیام (راوند ۳۶) — اگر گزارش بزرگ باشد،
  // دانلود جاب می‌شود و پیشرفت/آماده‌بودنش همین‌جا نگه داشته می‌شود.
  reportJob?: ReportJob;
  // جاب CSV همین پیام (راوند ۳۷) — مثل reportJob ولی برای دانلود
  // CSV؛ خطایش هم جدا است تا دانلود PDF و CSV همدیگر را پاک نکنند.
  csvJob?: ReportJob;
  csvError?: string;
  // جاب Excel همین پیام (راوند ۴۲) — مثل csvJob ولی برای دانلود
  // Excel؛ خطایش هم جدا است تا دانلودها همدیگر را پاک نکنند.
  xlsxJob?: ReportJob;
  xlsxError?: string;
  // نمودار همین پیام (راوند ۶۸): spec + عکس PNG ساخته‌شده برای نمایش
  // در کارت چت + خطای دانلودش.
  chart?: ChartSpec;
  chartImg?: string;
  chartError?: string;
}

// یک گروه از سوابق یک خودرو، برای مودال گاراژ
interface VehicleRecordGroup {
  key: string;
  label: string;
  items: { tracking: string; line: string }[];
}

type View = 'home' | 'garage' | 'chat' | 'articles' | 'grid' | 'modules' | 'forms';

// کلیدهای localStorage برای شماره جلسه چت — شماره جلسه در مرورگر می‌ماند
// تا بعد از ریلود صفحه، همان جلسه (و حافظه‌اش در دیتابیس) ادامه پیدا کند.
// چت اصلی و سرچ مقاله هر کدام جلسه جدای خودشان را دارند.
const CHAT_SESSION_KEY = 'vm-chat-session-id';
const ARTICLE_SESSION_KEY = 'vm-article-session-id';

// ستون‌های هر گرید: کلید فیلد + برچسب فارسی
const COLUMNS: Record<string, { key: string; label: string }[]> = {
  equipment: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'plate', label: 'پلاک' },
    { key: 'name', label: 'نام' },
    { key: 'kind', label: 'نوع' },
    { key: 'unit_name', label: 'یگان' },
  ],
  inspections: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'plate', label: 'پلاک' },
    { key: 'subsystem', label: 'زیرمجموعه' },
    { key: 'note', label: 'توضیح' },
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
  fault_bank: [
    { key: 'tracking', label: 'رهگیری' },
    { key: 'vehicle_name', label: 'خودرو' },
    { key: 'subsystem', label: 'زیرمجموعه' },
    { key: 'title', label: 'عنوان خرابی' },
    { key: 'severity', label: 'دسته' },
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
    { key: 'specialty', label: 'تخصص' },
    { key: 'hourly_rate', label: 'نرخ عادی' },
    { key: 'overtime_rate', label: 'نرخ اضافه‌کاری' },
  ],
};

// برچسب فارسی فیلدها، برای نمایش جزئیات یک رکورد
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
  fault_ids: 'خرابی‌ها',
  work_orders: 'حکم کارها',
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
};

// هر مرحله workflow به کدام ماژول وصل است (برای نمودار ماژول‌ها)
const STAGE_MODULE: Record<string, string> = {
  equipment: 'equipment',
  evaluation: 'evaluations',
  fault: 'faults',
  repair_request: 'requests',
  approval: 'requests',
  work_order: 'work_orders',
};

// گروه‌های سوابق یک خودرو در مودال گاراژ: کلید ماژول + برچسب + چطور یک خط خلاصه بساز
const VEHICLE_GROUPS: { key: string; label: string; line: (r: Record<string, unknown>) => string }[] = [
  { key: 'inspections', label: 'بازدیدها', line: (r) => `${r['subsystem'] ?? ''}${r['note'] ? ' — ' + r['note'] : ''}` },
  { key: 'evaluations', label: 'ارزیابی‌ها', line: (r) => String(r['summary'] ?? '') },
  { key: 'faults', label: 'خرابی‌ها', line: (r) => String(r['description'] ?? '') },
  { key: 'requests', label: 'درخواست‌های تعمیراتی', line: (r) => `${r['status'] ?? ''}${r['description'] ? ' — ' + r['description'] : ''}` },
  { key: 'work_orders', label: 'حکم کارها', line: (r) => `${r['shop'] ?? ''} — قطعات: ${r['parts'] ?? ''}` },
];

// --- گردونه سه‌بعدی صفحه خانه (Turntable) ---
// ۷ زاویه از یک دنا پلاس قرمز، با یک بک‌گراند استودیویی؛ ترتیب = چرخش جلو به عقب.
// برای عوض کردن خودرو بعدا کافی است فایل‌های پوشه public/turntable/ را عوض کنی
// و همین لیست را به‌روز کنی — بقیه کد (چرخش، نقطه‌ها، درگ) دست نمی‌خورد.
const TURNTABLE_IMAGES: string[] = [
  '/turntable/dena-0007.jpg', // جلو
  '/turntable/dena-0001.jpg', // جلو سه‌ربع
  '/turntable/dena-0002.jpg', // کنار (جلو)
  '/turntable/dena-0003.jpg', // کنار (عقب)
  '/turntable/dena-0004.jpg', // عقب سه‌ربع
  '/turntable/dena-0005.jpg', // عقب
  '/turntable/dena-0006.jpg', // عقب سه‌ربع (سمت دیگر)
];

@Component({
  selector: 'app-root',
  imports: [FormsModule, CarViewerComponent, FormsComponent, SplashComponent, LoginComponent, WorkflowWizardComponent],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App {
  private api = inject(ApiService);

  // --- صفحه لاگین (بازطراحی از صفر — قدم اول: فقط پس‌زمینه) ---
  // موقع بوت لاگین می‌آید؛ با کلیک/تپ هرجا یا Enter ورود فرستاده
  // می‌شود، لاگین می‌رود و اسپلش پخش می‌شود، بعد سامانه.
  showLogin = signal(true);

  onLogin() {
    this.showLogin.set(false);
    this.showSplash.set(true);
    // پشت اسپلش (لوگوی «نت») صفحه گاراژ را آماده کن و دیتایش را لود کن
    // تا وقتی انیمیشن لوگو تمام شد، اولین صفحه، گاراژ با دیتا باشد.
    this.view.set('garage');
    this.loadGarage();
  }

  // --- اسپلش لودینگ آبی با لوگوی سه‌بعدی «نت» (راوند ۵۸) ---
  // بعد از ورود از صفحه لاگین می‌آید و بعد از ~۲٫۸ ثانیه خودش محو
  // می‌شود؛ کلیک ردش می‌کند. فقط یک بار نمایش داده می‌شود، نه با هر
  // تغییر نما.
  showSplash = signal(false);

  hideSplash() {
    this.showSplash.set(false);
  }

  // --- نما: خانه، گاراژ، چت، سرچ مقاله، گرید، یا نمودار ماژول‌ها ---
  view = signal<View>('home');

  // --- نمایشگر سه‌بعدی صفحه خانه ---
  // اگر مدل سه‌بعدی لود نشد (فایل نیست یا WebGL نیست)، نمایشگر رویداد
  // loadFailed می‌فرستد و گردونه عکس به‌جای آن نشان داده می‌شود
  viewerFailed = signal(false);

  onViewerFailed() {
    this.viewerFailed.set(true);
  }

  // --- گردونه سه‌بعدی صفحه خانه ---
  // لیست عکس‌ها (برای template؛ ترتیب چرخش در TURNTABLE_IMAGES است)
  turntableImages = TURNTABLE_IMAGES;
  // زاویه فعلی
  turntableIndex = signal(0);
  // مکث چرخش خودکار وقتی موس روی صحنه است
  turntablePaused = signal(false);
  // جهت چرخش خودکار: ۱ جلو به عقب، ۱- برگشت — رفت و برگشت (ping-pong)
  // تا چرخه بدون پرش ناگهانی به جلو برگردد
  private turntableDirection: 1 | -1 = 1;
  // نقطه شروع درگ، برای چرخاندن دستی با موس/لمس (null یعنی درگ فعال نیست)
  private dragStartX: number | null = null;

  constructor() {
    // جلسه‌های چت را از ریلود قبلی برگردان تا حافظه‌شان (در دیتابیس) ادامه پیدا کند
    this.sessionId = localStorage.getItem(CHAT_SESSION_KEY);
    this.articleSessionId = localStorage.getItem(ARTICLE_SESSION_KEY);
    // آمار صفحه خانه (تعداد رکورد هر ماژول) را از اول بارگذاری کن
    this.refreshModules();
    // چرخش خودکار گردونه: هر ۳ ثانیه یک زاویه — این کامپوننت روت است و
    // تا پایان عمر اپ زنده می‌ماند، پس تایمر نیازی به پاک شدن ندارد
    setInterval(() => this.autoTurntable(), 3000);
  }

  // --- چت ---
  messages = signal<ChatMessage[]>([
    { role: 'bot', text: 'سلام! من چت‌بات نگهداری و تعمیرات هستم. مثلا بگو: «یک خودروی پراید با پلاک 12ب345 ایران 67 ثبت کن» یا «لیست ارزیابی‌ها را نشان بده».', ts: nowIso() },
  ]);
  input = signal('');
  loading = signal(false);
  reportDownloading = signal(false);
  // راوند ۶۷ — دانلود گزارش فعال برای دکمه «توقف»: کدام فرمت و کدام
  // پیام، اشتراک درخواست فوری و تایمر poll جاب. توقف یعنی لغو جاب
  // روی سرور + قطع poll؛ مسیر فوری با unsubscribe قطع می‌شود (درخواست
  // HTTP همان لحظه abort می‌شود).
  activeReportFormat = signal<'pdf' | 'csv' | 'xlsx' | null>(null);
  private activeReportSpec: ReportSpec | null = null;
  private activeReportJob: ReportJob | null = null;
  private activeReportSub: { unsubscribe(): void } | null = null;
  private activeReportTimer: ReturnType<typeof setInterval> | null = null;
  private activeReportSetJob: ((job: ReportJob | undefined) => void) | null = null;
  private activeReportSetError: ((text: string | undefined) => void) | null = null;
  private reportCancelled = false;
  // راوند ۶۸ — دانلود نمودار فعال برای دکمه «توقف» (مثل گزارش، راوند ۶۷).
  chartDownloading = signal(false);
  private activeChartSpec: ChartSpec | null = null;
  private activeChartSub: { unsubscribe(): void } | null = null;
  tokens = signal(0);
  maxTokens = signal(4000);
  sessionId: string | null = null;

  // --- سرچ مقاله: چت جدا با هیستوری و جلسه جدا (تاریخچه چت اصلی اینجا نیست) ---
  articleMessages = signal<ChatMessage[]>([
    { role: 'bot', text: 'اینجا فقط سرچ مقاله است. مثلا بگو: «مقاله درباره نگهداری موتور خودرو پیدا کن»؛ تاریخچه چت اصلی اینجا نمایش داده نمی‌شود.', ts: nowIso() },
  ]);
  articleInput = signal('');
  articleLoading = signal(false);
  articleTokens = signal(0);
  articleMaxTokens = signal(4000);
  articleSessionId: string | null = null;

  // --- مودال تایید درخواست تعمیراتی ---
  pendingConfirmation = signal<PendingConfirmation | null>(null);
  confirming = signal(false);
  // جلسه چتی که تاییدیه از آن آمده (چت اصلی یا سرچ مقاله)
  confirmationSessionId: string | null = null;

  // --- مودال گروه‌بندی خرابی‌ها برای صدور حکم کار (راوند ۵۴) ---
  pendingGrouping = signal<PendingWorkOrderGrouping | null>(null);
  groupingSubmitting = signal(false);
  groupingSessionId: string | null = null;
  // گروه هر خرابی (۱..N)؛ پیش‌فرض همه گروه ۱ تا همه انتخاب شده باشند
  groupingFaultGroup = signal<Record<string, number>>({});
  // تعمیرگاه هر گروه (اختیاری)، به ترتیب شماره گروه
  groupingShops = signal<string[]>(['']);
  groupingError = signal('');

  // --- گاراژ: فقط صفحه فعلی تجهیزها از سرور (راوند ۲۴) ---
  // قبلاً loadGarage با forkJoin هر شش جدول را کامل می‌خواند؛ با ۵۰۰ هزار
  // تجهیز صفحه هیچ‌وقت لود نمی‌شد. حالا فقط همین صفحه + تعداد کل می‌آید؛
  // سوابق یک خودرو موقع باز شدن مودالش با history گرفته می‌شود.
  garageVehicles = signal<Record<string, unknown>[]>([]);
  garageTotal = signal(0);
  garageLoading = signal(false);
  garageError = signal('');
  // جستجو و پیجینگ گاراژ (راوند ۱۸ + ۲۴): جستجو سمت سرور است (q) و
  // با هر تغییر، به صفحه اول برمی‌گردیم.
  garageQuery = signal('');
  garagePage = signal(1);
  // تاریخچه خودروی انتخاب‌شده، برای مودال گاراژ
  vehicleHistory = signal<VehicleHistory | null>(null);
  vehicleHistoryLoading = signal(false);
  vehicleHistoryError = signal('');
  // چند صفحه می‌شود (دست‌کم ۱) — از تعداد کل سرور، نه از لیست کلاینت
  garageTotalPages = computed(() =>
    Math.max(1, Math.ceil(this.garageTotal() / GARAGE_PAGE_SIZE)));
  // کارت‌های صفحه فعلی — همین‌ها از سرور آمده‌اند، slice لازم نیست
  pagedVehicles = computed(() => this.garageVehicles());
  // خودروی انتخاب‌شده در گاراژ؛ وقتی set است، مودالش باز است
  selectedVehicle = signal<Record<string, unknown> | null>(null);

  // --- گرید ---
  gridModuleKey = signal('');
  gridModuleName = signal('');
  gridRecords = signal<Record<string, unknown>[]>([]);
  gridLoading = signal(false);
  gridError = signal('');
  gridPage = signal(1);
  gridTotal = signal(0);
  gridTotalPages = computed(() =>
    Math.max(1, Math.ceil(this.gridTotal() / GRID_PAGE_SIZE)));
  selectedRecord = signal<Record<string, unknown> | null>(null);

  // --- نمودار ماژول‌ها (+ آمار صفحه خانه) ---
  modules = signal<ModuleInfo[]>([]);
  stages = signal<StageInfo[]>([]);
  modulesLoading = signal(false);

  // درصد پر شدن توکن‌ها، برای نوار بالای صفحه
  tokenPercent(): number {
    if (this.maxTokens() === 0) return 0;
    return Math.min(100, Math.round((this.tokens() / this.maxTokens()) * 100));
  }

  // درصد پر شدن توکن‌ها در چت سرچ مقاله
  articleTokenPercent(): number {
    if (this.articleMaxTokens() === 0) return 0;
    return Math.min(100, Math.round((this.articleTokens() / this.articleMaxTokens()) * 100));
  }

  // تعداد رکورد یک ماژول، برای آمار صفحه خانه
  countForModule(moduleKey: string): number {
    return this.modules().find((m) => m.key === moduleKey)?.count ?? 0;
  }

  // آمار ماژول‌ها را از API تازه کن (صفحه خانه و نمودار ماژول‌ها)
  refreshModules() {
    this.api.getModules().subscribe({
      next: (res) => {
        this.modules.set(res.modules);
        this.stages.set(res.stages);
      },
      error: () => {
        // اگر API خاموش باشد، آمار صفر می‌ماند؛ خطا را در گاراژ/گرید نشان می‌دهیم
      },
    });
  }

  // --- گردونه سه‌بعدی صفحه خانه ---

  // یک قدم چرخش خودکار؛ وقتی موس روی صحنه است، درگ فعال است، یا نمای خانه
  // باز نیست، هیچ کاری نمی‌کند
  private autoTurntable() {
    if (this.turntablePaused() || this.dragStartX !== null || this.view() !== 'home') return;
    this.stepTurntable(this.turntableDirection);
  }

  // یک قدم به جلو یا عقب در لیست زاویه‌ها؛ در دو سر لیست جهت برمی‌گردد
  private stepTurntable(dir: 1 | -1) {
    const last = this.turntableImages.length - 1;
    let next = this.turntableIndex() + dir;
    if (next > last) { next = last - 1; this.turntableDirection = -1; }
    if (next < 0) { next = 1; this.turntableDirection = 1; }
    this.turntableIndex.set(next);
  }

  // فلش بعدی — دستی دور می‌زند تا کاربر هر وقت خواست بچرخاند
  turntableNext() {
    this.turntableDirection = 1;
    this.turntableIndex.set((this.turntableIndex() + 1) % this.turntableImages.length);
  }

  // فلش قبلی
  turntablePrev() {
    this.turntableDirection = -1;
    const n = this.turntableImages.length;
    this.turntableIndex.set((this.turntableIndex() - 1 + n) % n);
  }

  // پرش به یک زاویه با کلیک روی نقطه
  goToTurntableAngle(index: number) {
    this.turntableIndex.set(index);
  }

  // مکث چرخش خودکار وقتی موس روی صحنه است
  pauseTurntable() {
    this.turntablePaused.set(true);
  }

  resumeTurntable() {
    this.turntablePaused.set(false);
  }

  // شیب سه‌بعدی ملایم قاب عکس، بر اساس زاویه فعلی — تاب خوردن آرام، نه چرخش کامل
  turntableTilt(): string {
    const middle = (this.turntableImages.length - 1) / 2;
    const tiltY = (this.turntableIndex() - middle) * 1.6;
    return `rotateX(2deg) rotateY(${tiltY}deg)`;
  }

  // --- درگ دستی: کشیدن چپ/راست روی صحنه، زاویه را عوض می‌کند ---
  onTurntableDragStart(event: PointerEvent) {
    this.dragStartX = event.clientX;
    (event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId);
  }

  onTurntableDragMove(event: PointerEvent) {
    if (this.dragStartX === null) return;
    const dx = event.clientX - this.dragStartX;
    if (Math.abs(dx) < 48) return;
    if (dx < 0) this.turntableNext(); else this.turntablePrev();
    this.dragStartX = event.clientX;
  }

  onTurntableDragEnd() {
    this.dragStartX = null;
  }

  send() {
    const text = this.input().trim();
    if (!text || this.loading()) return;

    this.messages.update((list) => [...list, { role: 'user', text, ts: nowIso() }]);
    this.input.set('');
    this.loading.set(true);

    this.api.send(text, this.sessionId).subscribe({
      next: (res) => {
        this.sessionId = res.session_id;
        localStorage.setItem(CHAT_SESSION_KEY, res.session_id);
        this.tokens.set(res.tokens);
        this.maxTokens.set(res.max_tokens);
        this.messages.update((list) => [
          ...list,
          { role: 'bot', text: res.reply, usedTool: res.used_tool, ts: nowIso(), report: res.report ?? undefined, chart: res.chart ?? undefined },
        ]);
        // اگر درخواست تعمیراتی آماده شده باشد، مودال تایید را باز کن
        if (res.pending_confirmation) {
          this.confirmationSessionId = res.session_id;
          this.pendingConfirmation.set(res.pending_confirmation);
        }
        // اگر صدور حکم کار خواسته شده باشد، مودال گروه‌بندی را باز کن
        if (res.pending_work_order_grouping) {
          this.openGrouping(res.pending_work_order_grouping, res.session_id);
        }
        if (res.chart) this.loadChartImage(res.chart, true);
        this.loading.set(false);
      },
      error: () => {
        this.messages.update((list) => [
          ...list,
          { role: 'bot', text: 'خطا: اول API پایتون را اجرا کن: python -m uvicorn api:app --reload --port 8000', ts: nowIso() },
        ]);
        this.loading.set(false);
      },
    });
  }

  // ارسال پیام در چت سرچ مقاله — مثل send ولی با جلسه و لیست پیام جدا
  sendArticle() {
    const text = this.articleInput().trim();
    if (!text || this.articleLoading()) return;

    this.articleMessages.update((list) => [...list, { role: 'user', text, ts: nowIso() }]);
    this.articleInput.set('');
    this.articleLoading.set(true);

    this.api.send(text, this.articleSessionId).subscribe({
      next: (res) => {
        this.articleSessionId = res.session_id;
        localStorage.setItem(ARTICLE_SESSION_KEY, res.session_id);
        this.articleTokens.set(res.tokens);
        this.articleMaxTokens.set(res.max_tokens);
        this.articleMessages.update((list) => [
          ...list,
          { role: 'bot', text: res.reply, usedTool: res.used_tool, ts: nowIso(), report: res.report ?? undefined, chart: res.chart ?? undefined },
        ]);
        // مودال تایید مثل چت اصلی کار می‌کند
        if (res.pending_confirmation) {
          this.confirmationSessionId = res.session_id;
          this.pendingConfirmation.set(res.pending_confirmation);
        }
        // اگر صدور حکم کار خواسته شده باشد، مودال گروه‌بندی را باز کن
        if (res.pending_work_order_grouping) {
          this.openGrouping(res.pending_work_order_grouping, res.session_id);
        }
        if (res.chart) this.loadChartImage(res.chart, false);
        this.articleLoading.set(false);
      },
      error: () => {
        this.articleMessages.update((list) => [
          ...list,
          { role: 'bot', text: 'خطا: اول API پایتون را اجرا کن: python -m uvicorn api:app --reload --port 8000', ts: nowIso() },
        ]);
        this.articleLoading.set(false);
      },
    });
  }

  // راوند ۶۸ — عکس نمودار را بگیر و در کارت همان پیام نشان بده.
  private loadChartImage(spec: ChartSpec, inMain: boolean) {
    this.api.downloadChart(spec, 'png').subscribe({
      next: (res) => {
        const url = URL.createObjectURL(res.body ?? new Blob());
        const update = (list: ChatMessage[]) =>
          list.map((m) => (m.chart === spec ? { ...m, chartImg: url } : m));
        if (inMain) this.messages.update(update);
        else this.articleMessages.update(update);
      },
      error: () => {
        const update = (list: ChatMessage[]) =>
          list.map((m) => (m.chart === spec ? { ...m, chartError: 'ساخت نمودار ناموفق بود.' } : m));
        if (inMain) this.messages.update(update);
        else this.articleMessages.update(update);
      },
    });
  }

  isChartActive(msg: ChatMessage): boolean {
    return this.chartDownloading() && msg.chart === this.activeChartSpec;
  }

  // دانلود نمودار (PNG/PDF) با دکمه توقف راوند ۶۷: unsubscribe
  // درخواست را همان لحظه abort می‌کند و UI آماده می‌شود.
  downloadChart(msg: ChatMessage, format: 'png' | 'pdf') {
    const spec = msg.chart;
    if (!spec || this.chartDownloading()) return;
    const inMain = this.messages().includes(msg);
    const setError = (text: string | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m.chart === spec ? { ...m, chartError: text } : m));
      if (inMain) this.messages.update(update);
      else this.articleMessages.update(update);
    };
    setError(undefined);
    this.chartDownloading.set(true);
    this.activeChartSpec = spec;
    this.activeChartSub = this.api.downloadChart(spec, format).subscribe({
      next: (res) => {
        const url = URL.createObjectURL(res.body ?? new Blob());
        const a = document.createElement('a');
        a.href = url;
        a.download = this.reportFileName(res.headers.get('Content-Disposition')) || `chart.${format}`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        this.chartDownloading.set(false);
        this.activeChartSpec = null;
      },
      error: () => {
        setError('دانلود نمودار ناموفق بود.');
        this.chartDownloading.set(false);
        this.activeChartSpec = null;
      },
    });
  }

  stopChartDownload(): void {
    if (!this.chartDownloading()) return;
    this.activeChartSub?.unsubscribe();
    const spec = this.activeChartSpec;
    const update = (list: ChatMessage[]) =>
      list.map((m) => (m.chart === spec ? { ...m, chartError: 'دانلود نمودار متوقف شد.' } : m));
    this.messages.update(update);
    this.articleMessages.update(update);
    this.chartDownloading.set(false);
    this.activeChartSpec = null;
  }

  // دانلود PDF همان گزارشی که بات نشان داده (دکمه زیر پیام).
  // نام فایل را از هدر Content-Disposition سرور می‌خواند.
  downloadReport(msg: ChatMessage) {
    const spec = msg.report;
    if (!spec || this.reportDownloading()) return;
    // همان پیام در کدام لیست است؟ (چت اصلی یا سرچ مقاله — خطا باید
    // زیر همان دکمه بیاید، نه در چت دیگر.)
    const inMain = this.messages().includes(msg);
    const setReportError = (text: string | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m === msg ? { ...m, reportError: text } : m));
      if (inMain) this.messages.update(update);
      else this.articleMessages.update(update);
    };
    // جاب همین پیام را با spec پیداش می‌کنیم، نه با خود پیام —
    // هر به‌روزرسانی، پیام را با یک کپی عوض می‌کند و ارجاع قدیمی
    // (msg) دیگر در لیست نیست؛ spec همان ارجاع می‌ماند.
    const setReportJob = (job: ReportJob | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m.report === spec ? { ...m, reportJob: job } : m));
      if (inMain) this.messages.update(update);
      else this.articleMessages.update(update);
    };
    this.startReportDownload(spec, setReportError, setReportJob);
  }

  // راوند ۳۷: دانلود CSV همان گزارشی که بات نشان داده (دکمه زیر پیام).
  // مثل downloadReport ولی برای CSV — جاب و خطای CSV جدا از PDF است.
  downloadReportCsv(msg: ChatMessage) {
    const spec = msg.report;
    if (!spec || this.reportDownloading()) return;
    const inMain = this.messages().includes(msg);
    const setCsvError = (text: string | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m === msg ? { ...m, csvError: text } : m));
      if (inMain) this.messages.update(update);
      else this.articleMessages.update(update);
    };
    const setCsvJob = (job: ReportJob | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m.report === spec ? { ...m, csvJob: job } : m));
      if (inMain) this.messages.update(update);
      else this.articleMessages.update(update);
    };
    this.startCsvDownload(spec, setCsvError, setCsvJob);
  }

  // راوند ۴۲: دانلود Excel همان گزارشی که بات نشان داده (دکمه زیر پیام).
  // مثل downloadReportCsv ولی برای Excel — جاب و خطای Excel جدا است.
  downloadReportXlsx(msg: ChatMessage) {
    const spec = msg.report;
    if (!spec || this.reportDownloading()) return;
    const inMain = this.messages().includes(msg);
    const setXlsxError = (text: string | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m === msg ? { ...m, xlsxError: text } : m));
      if (inMain) this.messages.update(update);
      else this.articleMessages.update(update);
    };
    const setXlsxJob = (job: ReportJob | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m.report === spec ? { ...m, xlsxJob: job } : m));
      if (inMain) this.messages.update(update);
      else this.articleMessages.update(update);
    };
    this.startXlsxDownload(spec, setXlsxError, setXlsxJob);
  }

  // متن پیشرفت جاب زیر دکمه (راوند ۳۶): «در حال ساخت… 12,000 از
  // 63,000 ردیف — 45 ثانیه». ارقام لاتین با جداکننده هزارگان، مثل
  // برچسب «63,000 ردیف» خود چت.
  // راوند ۳۷: وضعیت preparing یعنی ورکر هنوز دارد ایمپورت/استارت
  // می‌کند — هنوز ردیفی ساخته نشده؛ فقط «در حال آماده‌سازی…» نشان بده.
  reportJobProgressText(job: ReportJob): string {
    const secs = Math.round(job.elapsed_seconds);
    if (job.status === 'preparing') {
      return `در حال آماده‌سازی… — ${secs} ثانیه`;
    }
    const done = job.rows_rendered.toLocaleString('en-US');
    const total = job.total.toLocaleString('en-US');
    return `در حال ساخت… ${done} از ${total} ردیف — ${secs} ثانیه`;
  }

  // لینک مستقیم فایل PDF یک جاب آماده (راوند ۳۶) — URL واقعی سرور.
  reportJobFileUrl(jobId: string): string {
    return this.api.reportJobFileUrl(jobId);
  }

  // راوند ۴۵ — دانلود خودکار فایل یک جاب آماده: یک لینک موقت
  // می‌سازد، رویش کلیک می‌کند و برمی‌دارد. همان کاری که لینک
  // «دانلود» زیر پیام (app.html) با یک کلیک انجام می‌دهد — فقط بدون
  // اینکه کاربر بعد از تمام‌شدن رندر دوباره بزند. اگر مرورگر دانلود
  // خودکار را مسدود کند، همان لینک زیر پیام می‌ماند و با یک کلیک
  // دانلود می‌شود (سرور Content-Disposition: attachment می‌دهد، پس
  // کلیک برنامه‌ای مثل کلیک کاربر عمل می‌کند).
  private triggerReportFileDownload(jobId: string): void {
    const a = document.createElement('a');
    a.href = this.reportJobFileUrl(jobId);
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  // راوند ۶۷ — شروع دانلود گزارش را ثبت کن تا دکمه «توقف» بداند چه
  // چیزی را قطع کند؛ setJob پیچیده‌شده آخرین جاب را هم نگه می‌دارد.
  private beginReportDownload(format: 'pdf' | 'csv' | 'xlsx', spec: ReportSpec, setJob: (job: ReportJob | undefined) => void, setError: (text: string | undefined) => void): (job: ReportJob | undefined) => void {
    this.reportDownloading.set(true);
    this.reportCancelled = false;
    this.activeReportFormat.set(format);
    this.activeReportSpec = spec;
    this.activeReportJob = null;
    this.activeReportSetJob = setJob;
    this.activeReportSetError = setError;
    return (job) => {
      if (job) this.activeReportJob = job;
      setJob(job);
    };
  }

  private endReportDownload(): void {
    if (this.activeReportTimer) clearInterval(this.activeReportTimer);
    this.activeReportTimer = null;
    this.activeReportSub = null;
    this.activeReportFormat.set(null);
    this.activeReportSpec = null;
    this.reportDownloading.set(false);
  }

  // دکمه «توقف» کنار پیشرفت کدام پیام/فرمت بیاید؟ (راوند ۶۷)
  isReportActive(msg: ChatMessage, format: 'pdf' | 'csv' | 'xlsx'): boolean {
    return this.reportDownloading() && this.activeReportFormat() === format
      && msg.report === this.activeReportSpec;
  }

  // راوند ۶۷ — توقف دانلود گزارش: جاب پس‌زمینه روی سرور لغو می‌شود
  // (فایل نیمه‌کاره پاک، ورکر در دسته بعدی رها می‌کند)، poll قطع
  // می‌شود و UI به حالت آماده برمی‌گردد؛ مسیر فوری با unsubscribe
  // همان لحظه abort می‌شود. پیام «دانلود گزارش متوقف شد» زیر دکمه
  // می‌ماند و دانلود دوباره ممکن است.
  stopReportDownload(): void {
    if (!this.reportDownloading()) return;
    this.reportCancelled = true;
    const job = this.activeReportJob;
    if (job) {
      this.api.cancelReportJob(job.job_id).subscribe({ error: () => {} });
      this.activeReportSetJob?.({ ...job, status: 'cancelled' });
      this.activeReportSetError?.(undefined);
    } else {
      this.activeReportSetError?.('دانلود گزارش متوقف شد.');
    }
    this.activeReportSub?.unsubscribe();
    this.endReportDownload();
  }

  // بدنه مشترک دانلود PDF: spec گزارش + تابعی که خطا را کجا بنویسد
  // (زیر دکمه همان پیام) را می‌گیرد.
  // راوند ۳۶ — دو جواب ممکن: گزارش کوچک همان‌جا PDF می‌دهد (مسیر
  // فوری، مثل قبل با blob)؛ گزارش بزرگ ۲۰۲ با JSON جاب می‌دهد و
  // دانلود می‌شود جاب پس‌زمینه با poll پیشرفت تا وقتی آماده شود —
  // فایل نهایی با لینک مستقیم سرور دانلود می‌شود، نه blob (IDM
  // نمی‌تواند blob بگیرد).
  private startReportDownload(spec: ReportSpec, setError: (text: string | undefined) => void, setJob: (job: ReportJob | undefined) => void) {
    const trackJob = this.beginReportDownload('pdf', spec, setJob, setError);
    setError(undefined);
    trackJob(undefined);
    this.activeReportSub = this.api.downloadReportPdf(spec).subscribe({
      next: async (res) => {
        if (this.reportCancelled) return;
        const contentType = res.headers.get('Content-Type') ?? '';
        if (contentType.includes('application/json')) {
          // جاب پس‌زمینه (۲۰۲): بدنه JSON است ولی چون جواب blob خواسته
          // شده، به‌صورت Blob رسیده — متنش را بخوان و poll را شروع کن.
          try {
            const job = JSON.parse(await (res.body ?? new Blob()).text()) as ReportJob;
            trackJob(job);
            this.pollReportJob(job.job_id, trackJob, setError);
          } catch {
            setError('ساخت گزارش ناموفق بود.');
            this.endReportDownload();
          }
          return;
        }
        const blob = res.body ?? new Blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = this.reportFileName(res.headers.get('Content-Disposition')) || 'report.pdf';
        document.body.appendChild(a);
        a.click();
        a.remove();
        // revoke را فوری صدا نزن: دانلود blob ناهمگام است و revoke فوری
        // می‌تواند دانلود (مخصوصا PDFهای بزرگ واترمارک‌دار) را خراب کند.
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        setError(undefined);
        this.endReportDownload();
      },
      error: (err) => {
        // خطای ۴۰۰ بدنه‌اش JSON است ولی چون جواب blob خواسته شده،
        // خطا هم به‌صورت Blob می‌رسد — اول متنش را بخوان.
        const fail = (detail: string) => {
          setError(detail);
          this.endReportDownload();
        };
        if (err?.error instanceof Blob) {
          err.error.text().then((text: string) => {
            try {
              fail(JSON.parse(text).detail || text);
            } catch {
              fail(text || 'ساخت PDF ناموفق بود.');
            }
          });
        } else if (err?.status === 0) {
          // درخواست اصلا به بک‌اند نرسیده (بک‌اند خاموش یا در حال
          // ری‌استارت است) — نه اینکه ساخت PDF خراب شده باشد.
          fail('سرور در دسترس نیست (بک‌اند خاموش یا در حال ری‌استارت است) — دوباره تلاش کن.');
        } else {
          fail(err?.error?.detail || 'ساخت PDF ناموفق بود.');
        }
      },
    });
  }

  // بدنه مشترک دانلود CSV (راوند ۳۷): برخلاف PDF، جواب همیشه JSON
  // است — گزارش کوچک ۲۰۰ با جاب ready + file_url (فایل همان‌جا
  // نوشته شده، لینک مستقیم سرور)؛ گزارش بزرگ ۲۰۲ با جاب و poll
  // پیشرفت تا وقتی آماده شود (مثل PDF، با همان pollReportJob).
  // هیچ blobای در کار نیست — IDM لینک مستقیم را می‌گیرد.
  private startCsvDownload(spec: ReportSpec, setError: (text: string | undefined) => void, setJob: (job: ReportJob | undefined) => void) {
    const trackJob = this.beginReportDownload('csv', spec, setJob, setError);
    setError(undefined);
    trackJob(undefined);
    this.activeReportSub = this.api.downloadReportCsv(spec).subscribe({
      next: (res) => {
        if (this.reportCancelled) return;
        const job = res.body as ReportJob | null;
        if (!job || !job.job_id) {
          setError('ساخت CSV ناموفق بود.');
          this.endReportDownload();
          return;
        }
        trackJob(job);
        if (job.status === 'ready') {
          setError(undefined);
          this.endReportDownload();
          // راوند ۴۵ — گزارش کوچک از اول آماده است: روی همان کلیک
          // اول دانلود شود، نه اینکه کاربر دوباره لینک را بزند.
          if (job.file_url) {
            this.triggerReportFileDownload(job.job_id);
          }
        } else {
          this.pollReportJob(job.job_id, trackJob, setError);
        }
      },
      error: (err) => {
        if (err?.status === 0) {
          setError('سرور در دسترس نیست (بک‌اند خاموش یا در حال ری‌استارت است) — دوباره تلاش کن.');
        } else {
          setError(err?.error?.detail || 'ساخت CSV ناموفق بود.');
        }
        this.endReportDownload();
      },
    });
  }

  // بدنه مشترک دانلود Excel (راوند ۴۲): عین startCsvDownload است —
  // جواب همیشه JSON است (گزارش کوچک ۲۰۰ با جاب ready + file_url؛
  // گزارش بزرگ ۲۰۲ با جاب و poll پیشرفت تا وقتی آماده شود).
  // هیچ blobای در کار نیست — IDM لینک مستقیم را می‌گیرد.
  private startXlsxDownload(spec: ReportSpec, setError: (text: string | undefined) => void, setJob: (job: ReportJob | undefined) => void) {
    const trackJob = this.beginReportDownload('xlsx', spec, setJob, setError);
    setError(undefined);
    trackJob(undefined);
    this.activeReportSub = this.api.downloadReportXlsx(spec).subscribe({
      next: (res) => {
        if (this.reportCancelled) return;
        const job = res.body as ReportJob | null;
        if (!job || !job.job_id) {
          setError('ساخت Excel ناموفق بود.');
          this.endReportDownload();
          return;
        }
        trackJob(job);
        if (job.status === 'ready') {
          setError(undefined);
          this.endReportDownload();
          // راوند ۴۵ — گزارش کوچک از اول آماده است: روی همان کلیک
          // اول دانلود شود، نه اینکه کاربر دوباره لینک را بزند.
          if (job.file_url) {
            this.triggerReportFileDownload(job.job_id);
          }
        } else {
          this.pollReportJob(job.job_id, trackJob, setError);
        }
      },
      error: (err) => {
        if (err?.status === 0) {
          setError('سرور در دسترس نیست (بک‌اند خاموش یا در حال ری‌استارت است) — دوباره تلاش کن.');
        } else {
          setError(err?.error?.detail || 'ساخت Excel ناموفق بود.');
        }
        this.endReportDownload();
      },
    });
  }

  // پیشرفت یک جاب گزارش (PDF یا CSV یا Excel) را هر یک ثانیه بپرس تا ready یا failed شود
  // (راوند ۳۶؛ راوند ۳۷ برای CSV و راوند ۴۲ برای Excel هم همین را صدا می‌زنند).
  // وقتی ناموفق شد، دلیلش زیر همان دکمه می‌آید. اگر وسط poll سرور
  // جواب ندهد (وضعیت ۰)، poll می‌ایستد و خطای «سرور در دسترس نیست»
  // می‌آید — کاربر با یک کلیک دوباره دانلود را می‌زند (جاب تازه).
  private pollReportJob(jobId: string, trackJob: (job: ReportJob | undefined) => void, setError: (text: string | undefined) => void) {
    const timer = setInterval(() => {
      if (this.reportCancelled) { clearInterval(timer); return; }
      this.api.getReportJob(jobId).subscribe({
        next: (job) => {
          trackJob(job);
          if (job.status === 'ready' || job.status === 'failed' || job.status === 'cancelled') {
            clearInterval(timer);
            this.endReportDownload();
            if (job.status === 'failed') {
              setError(job.error || 'ساخت گزارش ناموفق بود.');
            } else if (job.status === 'cancelled') {
              setError(undefined);
            } else {
              setError(undefined);
              // راوند ۴۵ — جاب آماده شد: دانلود را خودکار شروع کن؛
              // لینک زیر پیام به‌عنوان پشتیبان می‌ماند (اگر مرورگر
              // دانلود خودکار را مسدود کند).
              if (job.file_url) {
                this.triggerReportFileDownload(job.job_id);
              }
            }
          }
        },
        error: (err) => {
          clearInterval(timer);
          this.endReportDownload();
          if (err?.status === 0) {
            setError('سرور در دسترس نیست (بک‌اند خاموش یا در حال ری‌استارت است) — دوباره تلاش کن.');
          } else {
            setError(err?.error?.detail || 'ساخت گزارش ناموفق بود.');
          }
        },
      });
    }, 1000);
    this.activeReportTimer = timer;
  }

  private reportFileName(header: string | null): string | null {
    if (!header) return null;
    const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(header);
    if (utf8) {
      try {
        return decodeURIComponent(utf8[1]);
      } catch {
        return utf8[1];
      }
    }
    const plain = /filename="([^"]+)"/i.exec(header);
    return plain ? plain[1] : null;
  }

  // --- ناوبری تب‌ها ---
  goHome() {
    this.view.set('home');
    this.refreshModules();
  }

  goChat() {
    this.view.set('chat');
  }

  // تب فرم‌ها (راوند ۵۹): اسم موضوع‌ها → گرید → «ثبت جدید» → فرم
  openForms() {
    this.view.set('forms');
  }

  // سرچ مقاله: نمای جدا با هیستوری جدا، نه چت اصلی
  startArticleSearch() {
    this.view.set('articles');
  }

  // --- گاراژ ---
  openGarage() {
    this.view.set('garage');
    this.loadGarage();
  }

  // فقط همین صفحه تجهیزها را از سرور بگیر (راوند ۲۴)؛ جستجو هم سمت سرور است.
  // شماره درخواست: موقع تایپ سریع در جستجو، جواب قدیمی‌تر نباید جواب
  // تازه‌تر را بازنویسی کند — فقط آخرین درخواست اعمال می‌شود.
  private garageRequestId = 0;

  loadGarage() {
    this.garageLoading.set(true);
    this.garageError.set('');
    const reqId = ++this.garageRequestId;
    const page = this.currentGaragePage();
    const q = this.garageQuery().trim() || undefined;
    this.api.getRecords('equipment', page, GARAGE_PAGE_SIZE, q).subscribe({
      next: (res) => {
        if (reqId !== this.garageRequestId) return;
        this.garageTotal.set(res.total);
        this.garageVehicles.set(res.records);
        this.garageLoading.set(false);
      },
      error: () => {
        if (reqId !== this.garageRequestId) return;
        this.garageError.set('خطا: اول API پایتون را اجرا کن.');
        this.garageLoading.set(false);
      },
    });
  }

  // جستجوی گاراژ: متن تازه → صفحه اول + لود دوباره از سرور
  onGarageQuery(value: string): void {
    this.garageQuery.set(value ?? '');
    this.garagePage.set(1);
    this.loadGarage();
  }

  // شماره صفحه فعلی، محدود به بازه معتبر (بعد از فیلتر ممکن است صفحه عوض شده باشد)
  currentGaragePage(): number {
    return Math.min(Math.max(1, this.garagePage()), this.garageTotalPages());
  }

  setGaragePage(page: number): void {
    const clamped = Math.min(Math.max(1, page), this.garageTotalPages());
    if (clamped === this.garagePage()) return;
    this.garagePage.set(clamped);
    this.loadGarage();
  }

  prevGaragePage(): void {
    this.setGaragePage(this.currentGaragePage() - 1);
  }

  nextGaragePage(): void {
    this.setGaragePage(this.currentGaragePage() + 1);
  }

  // شماره صفحه‌های دکمه‌های پیجینگ — پنجره ۵ تایی دور صفحه فعلی
  garagePageNumbers(): number[] {
    const total = this.garageTotalPages();
    const current = this.currentGaragePage();
    const start = Math.max(1, Math.min(current - 2, total - 4));
    const end = Math.min(total, start + 4);
    const pages: number[] = [];
    for (let p = start; p <= end; p++) pages.push(p);
    return pages;
  }

  // عکس خودرو بر اساس نام ثبت‌شده؛ فایل‌ها در frontend/public هستند
  // سمند → samand.jpg ، پراید → pride.jpg ، تارا → tara.jpg ، دنا → dena-plus.jpg
  // پژو پارس/پرشیا و هر نام دیگر → pars.jpg (پیش‌فرض)
  // تطابق زیررشته است، پس «سمند LX» و «تارا V4» هم درست شناخته می‌شوند
  carImageFor(name: string): string {
    const n = (name ?? '').trim().toLowerCase();
    if (n.includes('سمند') || n.includes('samand')) return '/samand.jpg';
    if (n.includes('پراید') || n.includes('pride')) return '/pride.jpg';
    if (n.includes('تارا') || n.includes('tara')) return '/tara.jpg';
    if (n.includes('دنا') || n.includes('dena')) return '/dena-plus.jpg';
    return '/pars.jpg';
  }

  // اگر فایل عکس نبود، پارس را نشان بده؛ اگر آن هم نبود، عکس را مخفی کن
  // تا هیچ‌وقت تصویر خراب دیده نشود
  onCarImageError(event: Event) {
    const img = event.target as HTMLImageElement;
    if (!img.src.endsWith('/pars.jpg')) {
      img.src = '/pars.jpg';
    } else {
      img.style.display = 'none';
    }
  }

  // رکوردهای یک ماژول برای یک پلاک مشخص — از تاریخچه‌ای که موقع باز
  // شدن مودال از سرور گرفته شده (راوند ۲۴)، نه از لیست از پیش لودشده.
  private recordsForPlate(moduleKey: string): Record<string, unknown>[] {
    const history = this.vehicleHistory();
    if (!history) return [];
    const map: Record<string, Record<string, unknown>[]> = {
      inspections: history.inspections,
      evaluations: history.evaluations,
      faults: history.faults,
      requests: history.requests,
      work_orders: history.work_orders,
    };
    return map[moduleKey] ?? [];
  }

  // کلاس رنگی بج آمادگی روی کارت گاراژ — از وضعیت آخرین ارزیابی خودرو
  // راوند ۱۹: عملیاتی سبز، عملیاتی مشروط کهربایی، غیر عملیاتی قرمز.
  readinessClass(status: unknown): string {
    if (status === 'غیر عملیاتی') return 'st-nonoperational';
    if (status === 'عملیاتی مشروط') return 'st-conditional';
    return 'st-operational';
  }

  // ارقام لاتین را به فارسی برگردان (برای باکس پلاک رسمی).
  faDigits(value: string): string {
    return value.replace(/[0-9]/g, (d) => '۰۱۲۳۴۵۶۷۸۹'[Number(d)]);
  }

  // پلاک را به قالب رسمی ایران تجزیه کن: «12ب345-11» → بخش اصلی
  // «۱۲ ب ۳۴۵» + کد شهر «۱۱». پلاک‌های کوتاه/غیراستاندارد (مثل
  // «123») همان متن خام برمی‌گردند — هیچ پلاکی گم نمی‌شود.
  plateParts(plate: unknown): { main: string; city: string | null } {
    const stored = String(plate ?? '').trim();
    // ارقام فارسی/عربی ذخیره‌شده را اول لاتین کن تا الگو بخورد.
    const raw = stored
      .replace(/[۰-۹]/g, (d) => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(d)))
      .replace(/[٠-٩]/g, (d) => String('٠١٢٣٤٥٦٧٨٩'.indexOf(d)));
    const m = raw.match(/^(\d{2,3})\s*(.+?)\s*(\d{3})\s*-\s*(\d{2})$/);
    if (!m) return { main: stored, city: null };
    return {
      main: `${this.faDigits(m[1])} ${m[2]} ${this.faDigits(m[3])}`,
      city: this.faDigits(m[4]),
    };
  }

  openVehicle(vehicle: Record<string, unknown>) {
    this.selectedVehicle.set(vehicle);
    // سوابق همین خودرو را از سرور بگیر (DTO تاریخچه)؛ مودال تا وقتی
    // نرسیده، حالت بارگذاری نشان می‌دهد. اگر کاربر زود خودروی دیگری
    // را باز کرد، جواب قبلی اعمال نمی‌شود (پلاک را چک می‌کنیم).
    const plate = String(vehicle['plate'] ?? '');
    this.vehicleHistory.set(null);
    this.vehicleHistoryError.set('');
    this.vehicleHistoryLoading.set(true);
    this.api.getVehicleHistory(plate).subscribe({
      next: (res) => {
        if (this.selectedVehicle()?.['plate'] !== plate) return;
        this.vehicleHistory.set(res);
        this.vehicleHistoryLoading.set(false);
      },
      error: () => {
        if (this.selectedVehicle()?.['plate'] !== plate) return;
        this.vehicleHistoryError.set('نتوانستم سوابق خودرو را بگیرم؛ API پایتون را چک کن.');
        this.vehicleHistoryLoading.set(false);
      },
    });
  }

  closeVehicle() {
    this.selectedVehicle.set(null);
    this.vehicleHistory.set(null);
  }

  // گروه‌های سوابق خودروی انتخاب‌شده، برای مودال گاراژ
  vehicleGroups(): VehicleRecordGroup[] {
    const vehicle = this.selectedVehicle();
    if (!vehicle) return [];
    return VEHICLE_GROUPS.map((group) => ({
      key: group.key,
      label: group.label,
      items: this.recordsForPlate(group.key).map((r) => ({
        tracking: String(r['tracking'] ?? ''),
        line: group.line(r),
      })),
    }));
  }

  // --- ثبت با چت، از گاراژ: هیچ فرمی نیست؛ فقط به چت‌بات می‌رویم با پیام آماده ---
  askChat(text: string) {
    this.closeVehicle();
    this.input.set(text);
    this.view.set('chat');
  }

  // اضافه کردن تجهیز — از گاراژ، با پیام آماده در چت‌بات
  addEquipment() {
    this.askChat('یک خودروی [نام خودرو] با پلاک [پلاک] ثبت کن');
  }

  // ارزیابی همان بازدید است؛ یک دکمه برای ثبت ارزیابی، با پیام آماده در چت‌بات
  registerEvaluationFor(plate: string) {
    this.askChat(`برای خودروی با پلاک ${plate} ارزیابی ثبت کن`);
  }

  // تایید یا رد درخواست تعمیراتی از مودال؛ نتیجه به‌صورت پیام چت اضافه می‌شود
  // یک بار تایید کافی است؛ بک‌اند نتیجه را به جلسه چت اضافه می‌کند تا مدل دوباره نپرسد
  confirmRepairRequest(confirmed: boolean) {
    const pending = this.pendingConfirmation();
    if (!pending || this.confirming()) return;

    this.confirming.set(true);
    this.api.confirmRepairRequest(pending.confirmation_id, confirmed, this.confirmationSessionId).subscribe({
      next: (res) => {
        this.addConfirmationResult(res.message);
        this.pendingConfirmation.set(null);
        this.confirmationSessionId = null;
        this.confirming.set(false);
      },
      error: () => {
        this.addConfirmationResult('خطا: نتوانستم تایید را ثبت کنم؛ API پایتون را چک کن.');
        this.pendingConfirmation.set(null);
        this.confirmationSessionId = null;
        this.confirming.set(false);
      },
    });
  }

  // --- مودال گروه‌بندی خرابی‌ها (راوند ۵۴) ---
  // باز کردن مودال: همه خرابی‌ها پیش‌فرض گروه ۱ (همه انتخاب‌شده) و
  // تعمیرگاه گفته‌شده در چت، پیش‌فرض گروه اول.
  openGrouping(grouping: PendingWorkOrderGrouping, sessionId: string) {
    this.groupingSessionId = sessionId;
    const faultGroup: Record<string, number> = {};
    for (const fault of grouping.faults) faultGroup[fault.tracking] = 1;
    this.groupingFaultGroup.set(faultGroup);
    this.groupingShops.set([grouping.default_shop || '']);
    this.groupingError.set('');
    this.pendingGrouping.set(grouping);
  }

  // شماره گروه‌های موجود (۱..تعداد گروه‌ها) برای انتخاب هر خرابی
  groupingGroupNumbers(): number[] {
    return this.groupingShops().map((_, i) => i + 1);
  }

  addGroupingGroup() {
    this.groupingShops.update((shops) => [...shops, '']);
  }

  setFaultGroup(faultTracking: string, group: number) {
    this.groupingFaultGroup.update((map) => ({ ...map, [faultTracking]: group }));
  }

  setGroupingShop(group: number, shop: string) {
    this.groupingShops.update((shops) =>
      shops.map((s, i) => (i === group - 1 ? shop : s)));
  }

  // گروه‌های خالی صادر نمی‌شوند؛ همه خرابی‌ها باید گروه داشته باشند
  // (پیش‌فرض گروه ۱ است، پس همیشه انتخاب شده‌اند).
  groupingReady(): boolean {
    const grouping = this.pendingGrouping();
    if (!grouping || grouping.faults.length === 0) return false;
    const map = this.groupingFaultGroup();
    return grouping.faults.every((f) => (map[f.tracking] ?? 0) >= 1);
  }

  submitGrouping() {
    const grouping = this.pendingGrouping();
    if (!grouping || this.groupingSubmitting() || !this.groupingReady()) return;
    const map = this.groupingFaultGroup();
    const groups = this.groupingGroupNumbers()
      .map((group) => ({
        fault_ids: grouping.faults
          .filter((f) => map[f.tracking] === group)
          .map((f) => f.tracking),
        shop: (this.groupingShops()[group - 1] || '').trim(),
      }))
      .filter((g) => g.fault_ids.length > 0);
    this.groupingSubmitting.set(true);
    this.groupingError.set('');
    this.api.submitWorkOrderGrouping(grouping.request_id, groups, this.groupingSessionId).subscribe({
      next: (res) => {
        this.groupingSubmitting.set(false);
        if (res.ok) {
          // پیام نتیجه در چت می‌آید و ویزارد مرحله حکم کار را نشان می‌دهد
          this.addGroupingResult(res.message);
          this.pendingGrouping.set(null);
          this.groupingSessionId = null;
        } else {
          this.groupingError.set(res.message);
        }
      },
      error: () => {
        this.groupingSubmitting.set(false);
        this.groupingError.set('خطا: نتوانستم حکم کارها را صادر کنم؛ API پایتون را چک کن.');
      },
    });
  }

  cancelGrouping() {
    if (this.groupingSubmitting()) return;
    this.pendingGrouping.set(null);
    this.groupingSessionId = null;
  }

  // نتیجه گروه‌بندی را به همان چتی اضافه کن که مودال از آن آمده بود
  private addGroupingResult(text: string) {
    if (this.groupingSessionId !== null && this.groupingSessionId === this.articleSessionId) {
      this.articleMessages.update((list) => [...list, { role: 'bot', text, ts: nowIso() }]);
    } else {
      this.messages.update((list) => [...list, { role: 'bot', text, ts: nowIso() }]);
    }
  }

  // نتیجه تایید را به همان چتی اضافه کن که تاییدیه از آن آمده بود
  private addConfirmationResult(text: string) {
    if (this.confirmationSessionId !== null && this.confirmationSessionId === this.articleSessionId) {
      this.articleMessages.update((list) => [...list, { role: 'bot', text, ts: nowIso() }]);
    } else {
      this.messages.update((list) => [...list, { role: 'bot', text, ts: nowIso() }]);
    }
  }

  // مرحله ویزارد چرخه برای یک پیام چت‌بات: اگر در پیام ثبتی انجام شده
  // باشد (تجهیز/ارزیابی/خرابی/درخواست/حکم کار) شماره آخرین مرحله
  // ثبت‌شده برمی‌گردد تا ویزارد زیر پیام نشان داده شود؛ وگرنه ۱-.
  // تشخیص از متن نتیجه ابزار است که بک‌اند در جواب می‌گذارد
  // («ارزیابی ثبت شد. شماره رهگیری: EV-...»).
  wizardStage(text: string): number {
    const patterns = [
      /تجهیز ثبت شد\. شماره رهگیری: EQ-/,
      /ارزیابی ثبت شد\. شماره رهگیری: EV-/,
      /خرابی ثبت شد\. شماره رهگیری: FLT-/,
      /درخواست تعمیراتی ثبت( و تایید)? شد\. شماره رهگیری: REQ-/,
      /حکم کار ثبت شد\. شماره رهگیری: WO-/,
    ];
    let stage = -1;
    patterns.forEach((p, i) => {
      if (p.test(text)) stage = i;
    });
    if (stage >= 0) return stage;
    // پیام وضعیت خودرو: بک‌اند آخرین مرحله چرخه را می‌نویسد تا ویزارد
    // همان چرخه زیر جواب وضعیت هم دیده شود.
    const cycle = text.match(
      /آخرین مرحله چرخه: (ثبت تجهیز|ثبت ارزیابی|ثبت خرابی|درخواست تعمیراتی|حکم کار)/);
    if (cycle) {
      const names = ['ثبت تجهیز', 'ثبت ارزیابی', 'ثبت خرابی', 'درخواست تعمیراتی', 'حکم کار'];
      return names.indexOf(cycle[1]);
    }
    return -1;
  }

  // ساعت ثبت پیام — اگر مال امروز است فقط ساعت با ثانیه (۱۴:۳۲:۰۵)، وگرنه روز/ماه + ساعت با ثانیه
  messageTime(ts: string | undefined): string {
    if (!ts) return '';
    const d = new Date(ts);
    if (isNaN(d.getTime())) return '';
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    const ss = String(d.getSeconds()).padStart(2, '0');
    const now = new Date();
    const sameDay =
      d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() &&
      d.getDate() === now.getDate();
    if (sameDay) return `${hh}:${mm}:${ss}`;
    return `${d.getDate()}/${d.getMonth() + 1} ${hh}:${mm}:${ss}`;
  }

  // کلاس بج وضعیت، بر اساس مقدار فیلد status
  statusClass(value: unknown): string {
    if (value === 'تایید شده') return 'badge badge-ok';
    if (value === 'در حال انجام') return 'badge badge-wait';
    if (value === 'اتمام شده') return 'badge badge-ok';
    if (value === 'در انتظار تایید') return 'badge badge-wait';
    if (value === 'رد شده') return 'badge badge-bad';
    if (value === 'لغو شده') return 'badge badge-info';
    // وضعیت تجهیز (راوند ۱۹) در گرید ارزیابی‌ها
    if (value === 'عملیاتی') return 'badge badge-ok';
    if (value === 'عملیاتی مشروط') return 'badge badge-wait';
    if (value === 'غیر عملیاتی') return 'badge badge-bad';
    return 'badge badge-info';
  }

  openGrid(moduleKey: string) {
    this.gridModuleKey.set(moduleKey);
    this.gridModuleName.set('');
    this.gridRecords.set([]);
    this.selectedRecord.set(null);
    this.gridError.set('');
    this.gridPage.set(1);
    this.view.set('grid');
    this.loadGridPage();
  }

  // فقط همین صفحه گرید را از سرور بگیر (راوند ۲۴)
  loadGridPage() {
    this.gridLoading.set(true);
    this.gridError.set('');
    this.api.getRecords(this.gridModuleKey(), this.gridPage(), GRID_PAGE_SIZE).subscribe({
      next: (res) => {
        this.gridModuleName.set(res.name);
        this.gridTotal.set(res.total);
        this.gridRecords.set(res.records);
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
    this.loadGridPage();
  }

  // شماره صفحه‌های دکمه‌های پیجینگ گرید — پنجره ۵ تایی دور صفحه فعلی
  gridPageNumbers(): number[] {
    const total = this.gridTotalPages();
    const current = this.gridPage();
    const start = Math.max(1, Math.min(current - 2, total - 4));
    const end = Math.min(total, start + 4);
    const pages: number[] = [];
    for (let p = start; p <= end; p++) pages.push(p);
    return pages;
  }

  openModules() {
    this.modulesLoading.set(true);
    this.view.set('modules');
    this.api.getModules().subscribe({
      next: (res) => {
        this.modules.set(res.modules);
        this.stages.set(res.stages);
        this.modulesLoading.set(false);
      },
      error: () => {
        this.modulesLoading.set(false);
      },
    });
  }

  // ستون‌های گرید فعلی
  gridColumns(): { key: string; label: string }[] {
    return COLUMNS[this.gridModuleKey()] ?? [];
  }

  // فیلدهای رکورد انتخاب‌شده، برای پنل جزئیات
  detailEntries(): { label: string; value: string }[] {
    const rec = this.selectedRecord();
    if (!rec) return [];
    return Object.entries(rec).map(([key, value]) => ({
      label: FIELD_LABELS[key] ?? key,
      // راوند ۵۴: حکم کارهای درخواست و خرابی‌های حکم کار لیست‌اند
      value: Array.isArray(value)
        ? value.map((item) =>
            item !== null && typeof item === 'object'
              ? `${(item as Record<string, unknown>)['tracking'] ?? ''} (${(item as Record<string, unknown>)['status'] ?? ''})`
              : String(item)).join('، ')
        : String(value ?? ''),
    }));
  }

  selectRecord(rec: Record<string, unknown>) {
    this.selectedRecord.set(rec);
  }

  closeDetail() {
    this.selectedRecord.set(null);
  }

  // تعداد رکورد یک مرحله، برای نمودار ماژول‌ها
  countForStage(stageKey: string): number {
    const moduleKey = STAGE_MODULE[stageKey];
    return this.modules().find((m) => m.key === moduleKey)?.count ?? 0;
  }

  // کلیک روی یک مرحله در نمودار → گرید همان ماژول
  openStageModule(stageKey: string) {
    this.openGrid(STAGE_MODULE[stageKey]);
  }
}
