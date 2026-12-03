import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, ModuleInfo, PendingConfirmation, ReportJob, ReportSpec, StageInfo, VehicleHistory } from './api.service';
import { CarViewerComponent } from './car-viewer';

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
  // دانلود جاب می‌شود و پیشرفت/آماده‌بودنش همین‌جا نگه داشته می‌شود؛
  // دکمه سربرگ هم از همین می‌خواند (آخرین پیام دارای گزارش).
  reportJob?: ReportJob;
  // جاب CSV همین پیام (راوند ۳۷) — مثل reportJob ولی برای دانلود
  // CSV؛ خطایش هم جدا است تا دانلود PDF و CSV همدیگر را پاک نکنند.
  csvJob?: ReportJob;
  csvError?: string;
  // جاب Excel همین پیام (راوند ۴۲) — مثل csvJob ولی برای دانلود
  // Excel؛ خطایش هم جدا است تا دانلودها همدیگر را پاک نکنند.
  xlsxJob?: ReportJob;
  xlsxError?: string;
}

// یک گروه از سوابق یک خودرو، برای مودال گاراژ
interface VehicleRecordGroup {
  key: string;
  label: string;
  items: { tracking: string; line: string }[];
}

type View = 'home' | 'garage' | 'chat' | 'articles' | 'grid' | 'modules';

// کلیدهای localStorage برای شماره جلسه چت — شماره جلسه در مرورگر می‌ماند
// تا بعد از ریلود صفحه، همان جلسه (و حافظه‌اش در دیتابیس) ادامه پیدا کند.
// چت اصلی و سرچ مقاله هر کدام جلسه جدای خودشان را دارند.
const CHAT_SESSION_KEY = 'vm-chat-session-id';
const ARTICLE_SESSION_KEY = 'vm-article-session-id';

// راوند ۳۸: کلیدهای localStorage برای آخرین spec گزارش هر چت — بعد از
// ریلود صفحه (که پیام‌ها پاک می‌شوند) دکمه سربرگ «دانلود آخرین گزارش»
// هنوز کار می‌کند. فقط spec ذخیره می‌شود، نه پیام‌ها؛ تاریخچه چت مثل
// قبل با ریلود پاک می‌شود.
const CHAT_REPORT_KEY = 'vm-last-report-chat';
const ARTICLE_REPORT_KEY = 'vm-last-report-article';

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
  imports: [FormsModule, CarViewerComponent],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App {
  private api = inject(ApiService);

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
    // راوند ۳۸: آخرین spec گزارش هر چت را هم برگردان تا دکمه سربرگ
    // بعد از ریلود هم فعال بماند (پیام‌ها پاک می‌شوند، spec نه).
    this.storedChatReport.set(this.loadStoredReport(CHAT_REPORT_KEY));
    this.storedArticleReport.set(this.loadStoredReport(ARTICLE_REPORT_KEY));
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
  // راوند ۳۵: خطای دانلود از دکمه سربرگ — زیر همان دکمه در سربرگ نشان
  // داده می‌شود، چون دکمه سربرگ به هیچ پیامی وصل نیست (چت اصلی و سرچ
  // مقاله هر کدام خطای خودشان را دارند).
  headerReportError = signal('');
  articleHeaderReportError = signal('');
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

  // راوند ۳۵: آخرین پیام دارای گزارش در هر چت — دکمه سربرگ همین را
  // دانلود می‌کند (آخرین گزارش، نه اولین)؛ اگر هیچ پیامی گزارش ندارد
  // undefined است و دکمه سربرگ غیرفعال می‌ماند.
  // راوند ۳۸: اگر هیچ پیامی گزارش ندارد ولی spec در localStorage مانده
  // (بعد از ریلود)، یک پیام مصنوعی با همان spec برگردان تا دکمه سربرگ
  // فعال بماند — این پیام در لیست پیام‌ها نمی‌رود و دیده نمی‌شود.
  latestChatReport = computed<ChatMessage | undefined>(() => {
    const fromMessages = [...this.messages()].reverse().find((m) => m.report);
    if (fromMessages) return fromMessages;
    const stored = this.storedChatReport();
    return stored ? { role: 'bot', text: '', ts: nowIso(), report: stored } : undefined;
  });
  latestArticleReport = computed<ChatMessage | undefined>(() => {
    const fromMessages = [...this.articleMessages()].reverse().find((m) => m.report);
    if (fromMessages) return fromMessages;
    const stored = this.storedArticleReport();
    return stored ? { role: 'bot', text: '', ts: nowIso(), report: stored } : undefined;
  });
  // راوند ۳۶: جاب PDF آخرین گزارش هر چت — دکمه سربرگ پیشرفت/آماده‌بودن
  // را از همین می‌خواند (جاب روی همان پیام ذخیره می‌شود).
  // راوند ۳۸: اگر آخرین گزارش از localStorage آمده (پیامی نیست)، جاب
  // روی سیگنال جدا نگه داشته می‌شود (storedChatJob/storedArticleJob).
  latestChatReportJob = computed(() => this.latestChatReport()?.reportJob ?? this.storedChatJob());
  latestArticleReportJob = computed(() => this.latestArticleReport()?.reportJob ?? this.storedArticleJob());
  // راوند ۳۷: جاب CSV آخرین گزارش هر چت — دکمه «دانلود CSV» سربرگ
  // از همین می‌خواند (مثل جاب PDF، ولی برای CSV).
  // راوند ۳۸: مثل PDF، برای spec ذخیره‌شده جاب روی سیگنال جدا است.
  latestChatCsvJob = computed(() => this.latestChatReport()?.csvJob ?? this.storedChatCsvJob());
  latestArticleCsvJob = computed(() => this.latestArticleReport()?.csvJob ?? this.storedArticleCsvJob());
  // راوند ۴۲: جاب Excel آخرین گزارش هر چت — دکمه «دانلود Excel»
  // سربرگ از همین می‌خواند (مثل جاب CSV، ولی برای Excel).
  latestChatXlsxJob = computed(() => this.latestChatReport()?.xlsxJob ?? this.storedChatXlsxJob());
  latestArticleXlsxJob = computed(() => this.latestArticleReport()?.xlsxJob ?? this.storedArticleXlsxJob());

  // راوند ۳۸: آخرین spec گزارش هر چت که در localStorage مانده (بعد از
  // ریلود) + جاب‌های سربرگ برای همین حالت — وقتی دکمه سربرگ از spec
  // ذخیره‌شده کار می‌کند، پیامی نیست که پیشرفت جاب رویش ذخیره شود.
  storedChatReport = signal<ReportSpec | undefined>(undefined);
  storedArticleReport = signal<ReportSpec | undefined>(undefined);
  storedChatJob = signal<ReportJob | undefined>(undefined);
  storedArticleJob = signal<ReportJob | undefined>(undefined);
  storedChatCsvJob = signal<ReportJob | undefined>(undefined);
  storedArticleCsvJob = signal<ReportJob | undefined>(undefined);
  storedChatXlsxJob = signal<ReportJob | undefined>(undefined);
  storedArticleXlsxJob = signal<ReportJob | undefined>(undefined);

  // spec ذخیره‌شده در localStorage را بخوان و اعتبارسنجی کن (entity باید
  // رشته غیرخالی باشد)؛ خراب بود پاکش کن تا دکمه سربرگ با spec خراب
  // فعال نماند.
  private loadStoredReport(key: string): ReportSpec | undefined {
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return undefined;
      const parsed = JSON.parse(raw) as Partial<ReportSpec>;
      if (!parsed || typeof parsed.entity !== 'string' || !parsed.entity) return undefined;
      return parsed as ReportSpec;
    } catch {
      try { localStorage.removeItem(key); } catch { /* ignore */ }
      return undefined;
    }
  }

  // --- مودال تایید درخواست تعمیراتی ---
  pendingConfirmation = signal<PendingConfirmation | null>(null);
  confirming = signal(false);
  // جلسه چتی که تاییدیه از آن آمده (چت اصلی یا سرچ مقاله)
  confirmationSessionId: string | null = null;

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
          { role: 'bot', text: res.reply, usedTool: res.used_tool, ts: nowIso(), report: res.report ?? undefined },
        ]);
        // راوند ۳۸: گزارش تازه را در localStorage نگه دار تا دکمه سربرگ
        // بعد از ریلود هم کار کند؛ جاب‌های سربرگ قبلی را پاک کن (گزارش
        // تازه هنوز جابی ندارد).
        if (res.report) {
          try { localStorage.setItem(CHAT_REPORT_KEY, JSON.stringify(res.report)); } catch { /* ignore */ }
          this.storedChatReport.set(res.report);
          this.storedChatJob.set(undefined);
          this.storedChatCsvJob.set(undefined);
          this.storedChatXlsxJob.set(undefined);
        }
        // اگر درخواست تعمیراتی آماده شده باشد، مودال تایید را باز کن
        if (res.pending_confirmation) {
          this.confirmationSessionId = res.session_id;
          this.pendingConfirmation.set(res.pending_confirmation);
        }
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
          { role: 'bot', text: res.reply, usedTool: res.used_tool, ts: nowIso(), report: res.report ?? undefined },
        ]);
        // راوند ۳۸: مثل چت اصلی، گزارش تازه سرچ مقاله را هم در
        // localStorage نگه دار (کلید جدا).
        if (res.report) {
          try { localStorage.setItem(ARTICLE_REPORT_KEY, JSON.stringify(res.report)); } catch { /* ignore */ }
          this.storedArticleReport.set(res.report);
          this.storedArticleJob.set(undefined);
          this.storedArticleCsvJob.set(undefined);
          this.storedArticleXlsxJob.set(undefined);
        }
        // مودال تایید مثل چت اصلی کار می‌کند
        if (res.pending_confirmation) {
          this.confirmationSessionId = res.session_id;
          this.pendingConfirmation.set(res.pending_confirmation);
        }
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

  // راوند ۳۵: دانلود آخرین گزارش از دکمه سربرگ چت. دکمه زیر پیامِ
  // گزارش ممکن است با اسکرول از دید برود، یا پیام بعدی («گزارشش کن»)
  // اصلا دکمه نداشته باشد؛ دکمه سربرگ همیشه آخرین گزارش همین چت را
  // دانلود می‌کند و هیچ‌وقت منقضی نمی‌شود (تا وقتی پیام‌ها در حافظه
  // مرورگر هستند — با ریلود صفحه تاریخچه چت پاک می‌شود). خطا زیر همان
  // دکمه در سربرگ نشان داده می‌شود، چون به هیچ پیامی وصل نیست.
  downloadLatestReport() {
    const inArticles = this.view() === 'articles';
    const msg = inArticles ? this.latestArticleReport() : this.latestChatReport();
    const spec = msg?.report;
    if (!spec || !msg || this.reportDownloading()) return;
    const setHeaderError = (text: string | undefined) => {
      if (inArticles) this.articleHeaderReportError.set(text ?? '');
      else this.headerReportError.set(text ?? '');
    };
    // پیشرفت جاب روی همان پیام ذخیره می‌شود (دکمه سربرگ از
    // latestChatReport می‌خواند)؛ فقط خطا زیر سربرگ می‌آید.
    // راوند ۳۸: اگر spec از localStorage آمده (پیامی نیست — پیام
    // مصنوعی)، جاب روی سیگنال جدا می‌رود تا دکمه سربرگ پیشرفت را
    // نشان بدهد؛ نگهبان === یعنی بعد از آمدن گزارش تازه‌تر، پول
    // قدیمی دیگر روی سیگنال تازه نمی‌نویسد.
    const setReportJob = (job: ReportJob | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m.report === spec ? { ...m, reportJob: job } : m));
      if (inArticles) this.articleMessages.update(update);
      else this.messages.update(update);
      if (!inArticles && this.storedChatReport() === spec) this.storedChatJob.set(job);
      if (inArticles && this.storedArticleReport() === spec) this.storedArticleJob.set(job);
    };
    this.startReportDownload(spec, setHeaderError, setReportJob);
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

  // راوند ۳۷: دانلود CSV آخرین گزارش از دکمه سربرگ چت (مثل
  // downloadLatestReport ولی برای CSV؛ خطا زیر همان دکمه سربرگ).
  downloadLatestCsv() {
    const inArticles = this.view() === 'articles';
    const msg = inArticles ? this.latestArticleReport() : this.latestChatReport();
    const spec = msg?.report;
    if (!spec || !msg || this.reportDownloading()) return;
    const setHeaderError = (text: string | undefined) => {
      if (inArticles) this.articleHeaderReportError.set(text ?? '');
      else this.headerReportError.set(text ?? '');
    };
    const setCsvJob = (job: ReportJob | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m.report === spec ? { ...m, csvJob: job } : m));
      if (inArticles) this.articleMessages.update(update);
      else this.messages.update(update);
      // راوند ۳۸: مثل جاب PDF — اگر spec از localStorage آمده، جاب
      // CSV روی سیگنال جدا می‌رود (نگهبان === در توضیح بالا).
      if (!inArticles && this.storedChatReport() === spec) this.storedChatCsvJob.set(job);
      if (inArticles && this.storedArticleReport() === spec) this.storedArticleCsvJob.set(job);
    };
    this.startCsvDownload(spec, setHeaderError, setCsvJob);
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

  // راوند ۴۲: دانلود Excel آخرین گزارش از دکمه سربرگ چت (مثل
  // downloadLatestCsv ولی برای Excel؛ خطا زیر همان دکمه سربرگ).
  downloadLatestXlsx() {
    const inArticles = this.view() === 'articles';
    const msg = inArticles ? this.latestArticleReport() : this.latestChatReport();
    const spec = msg?.report;
    if (!spec || !msg || this.reportDownloading()) return;
    const setHeaderError = (text: string | undefined) => {
      if (inArticles) this.articleHeaderReportError.set(text ?? '');
      else this.headerReportError.set(text ?? '');
    };
    const setXlsxJob = (job: ReportJob | undefined) => {
      const update = (list: ChatMessage[]) =>
        list.map((m) => (m.report === spec ? { ...m, xlsxJob: job } : m));
      if (inArticles) this.articleMessages.update(update);
      else this.messages.update(update);
      // راوند ۳۸: مثل جاب PDF — اگر spec از localStorage آمده، جاب
      // Excel روی سیگنال جدا می‌رود (نگهبان === در توضیح بالا).
      if (!inArticles && this.storedChatReport() === spec) this.storedChatXlsxJob.set(job);
      if (inArticles && this.storedArticleReport() === spec) this.storedArticleXlsxJob.set(job);
    };
    this.startXlsxDownload(spec, setHeaderError, setXlsxJob);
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

  // بدنه مشترک دانلود PDF: spec گزارش + تابعی که خطا را کجا بنویسد
  // (زیر دکمه پیام، یا زیر دکمه سربرگ) را می‌گیرد.
  // راوند ۳۶ — دو جواب ممکن: گزارش کوچک همان‌جا PDF می‌دهد (مسیر
  // فوری، مثل قبل با blob)؛ گزارش بزرگ ۲۰۲ با JSON جاب می‌دهد و
  // دانلود می‌شود جاب پس‌زمینه با poll پیشرفت تا وقتی آماده شود —
  // فایل نهایی با لینک مستقیم سرور دانلود می‌شود، نه blob (IDM
  // نمی‌تواند blob بگیرد).
  private startReportDownload(spec: ReportSpec, setError: (text: string | undefined) => void, setJob: (job: ReportJob | undefined) => void) {
    this.reportDownloading.set(true);
    setError(undefined);
    setJob(undefined);
    this.api.downloadReportPdf(spec).subscribe({
      next: async (res) => {
        const contentType = res.headers.get('Content-Type') ?? '';
        if (contentType.includes('application/json')) {
          // جاب پس‌زمینه (۲۰۲): بدنه JSON است ولی چون جواب blob خواسته
          // شده، به‌صورت Blob رسیده — متنش را بخوان و poll را شروع کن.
          try {
            const job = JSON.parse(await (res.body ?? new Blob()).text()) as ReportJob;
            setJob(job);
            this.pollReportJob(job.job_id, setJob, setError);
          } catch {
            setError('ساخت گزارش ناموفق بود.');
            this.reportDownloading.set(false);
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
        this.reportDownloading.set(false);
      },
      error: (err) => {
        // خطای ۴۰۰ بدنه‌اش JSON است ولی چون جواب blob خواسته شده،
        // خطا هم به‌صورت Blob می‌رسد — اول متنش را بخوان.
        const fail = (detail: string) => {
          setError(detail);
          this.reportDownloading.set(false);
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
    this.reportDownloading.set(true);
    setError(undefined);
    setJob(undefined);
    this.api.downloadReportCsv(spec).subscribe({
      next: (res) => {
        const job = res.body as ReportJob | null;
        if (!job || !job.job_id) {
          setError('ساخت CSV ناموفق بود.');
          this.reportDownloading.set(false);
          return;
        }
        setJob(job);
        if (job.status === 'ready') {
          setError(undefined);
          this.reportDownloading.set(false);
        } else {
          this.pollReportJob(job.job_id, setJob, setError);
        }
      },
      error: (err) => {
        if (err?.status === 0) {
          setError('سرور در دسترس نیست (بک‌اند خاموش یا در حال ری‌استارت است) — دوباره تلاش کن.');
        } else {
          setError(err?.error?.detail || 'ساخت CSV ناموفق بود.');
        }
        this.reportDownloading.set(false);
      },
    });
  }

  // بدنه مشترک دانلود Excel (راوند ۴۲): عین startCsvDownload است —
  // جواب همیشه JSON است (گزارش کوچک ۲۰۰ با جاب ready + file_url؛
  // گزارش بزرگ ۲۰۲ با جاب و poll پیشرفت تا وقتی آماده شود).
  // هیچ blobای در کار نیست — IDM لینک مستقیم را می‌گیرد.
  private startXlsxDownload(spec: ReportSpec, setError: (text: string | undefined) => void, setJob: (job: ReportJob | undefined) => void) {
    this.reportDownloading.set(true);
    setError(undefined);
    setJob(undefined);
    this.api.downloadReportXlsx(spec).subscribe({
      next: (res) => {
        const job = res.body as ReportJob | null;
        if (!job || !job.job_id) {
          setError('ساخت Excel ناموفق بود.');
          this.reportDownloading.set(false);
          return;
        }
        setJob(job);
        if (job.status === 'ready') {
          setError(undefined);
          this.reportDownloading.set(false);
        } else {
          this.pollReportJob(job.job_id, setJob, setError);
        }
      },
      error: (err) => {
        if (err?.status === 0) {
          setError('سرور در دسترس نیست (بک‌اند خاموش یا در حال ری‌استارت است) — دوباره تلاش کن.');
        } else {
          setError(err?.error?.detail || 'ساخت Excel ناموفق بود.');
        }
        this.reportDownloading.set(false);
      },
    });
  }

  // پیشرفت یک جاب گزارش (PDF یا CSV یا Excel) را هر یک ثانیه بپرس تا ready یا failed شود
  // (راوند ۳۶؛ راوند ۳۷ برای CSV و راوند ۴۲ برای Excel هم همین را صدا می‌زنند).
  // وقتی ناموفق شد، دلیلش زیر همان دکمه می‌آید. اگر وسط poll سرور
  // جواب ندهد (وضعیت ۰)، poll می‌ایستد و خطای «سرور در دسترس نیست»
  // می‌آید — کاربر با یک کلیک دوباره دانلود را می‌زند (جاب تازه).
  private pollReportJob(jobId: string, setJob: (job: ReportJob | undefined) => void, setError: (text: string | undefined) => void) {
    const timer = setInterval(() => {
      this.api.getReportJob(jobId).subscribe({
        next: (job) => {
          setJob(job);
          if (job.status === 'ready' || job.status === 'failed') {
            clearInterval(timer);
            this.reportDownloading.set(false);
            if (job.status === 'failed') {
              setError(job.error || 'ساخت گزارش ناموفق بود.');
            } else {
              setError(undefined);
            }
          }
        },
        error: (err) => {
          clearInterval(timer);
          this.reportDownloading.set(false);
          if (err?.status === 0) {
            setError('سرور در دسترس نیست (بک‌اند خاموش یا در حال ری‌استارت است) — دوباره تلاش کن.');
          } else {
            setError(err?.error?.detail || 'ساخت گزارش ناموفق بود.');
          }
        },
      });
    }, 1000);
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

  // نتیجه تایید را به همان چتی اضافه کن که تاییدیه از آن آمده بود
  private addConfirmationResult(text: string) {
    if (this.confirmationSessionId !== null && this.confirmationSessionId === this.articleSessionId) {
      this.articleMessages.update((list) => [...list, { role: 'bot', text, ts: nowIso() }]);
    } else {
      this.messages.update((list) => [...list, { role: 'bot', text, ts: nowIso() }]);
    }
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
      value: String(value ?? ''),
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
