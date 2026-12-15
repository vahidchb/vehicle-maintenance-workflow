import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpParams, HttpResponse } from '@angular/common/http';
import { Observable, timeout } from 'rxjs';

// وضعیت یک جاب گزارش پس‌زمینه (راوند ۳۶: PDF؛ راوند ۳۷: CSV؛ راوند ۴۲: Excel) — جواب
// GET /api/reports/jobs/<id>
export interface ReportJob {
  job_id: string;
  // preparing (راوند ۳۷ — به‌جای queued قدیمی): جاب ساخته شده ولی
  // ورکر هنوز استارت نخورده؛ کاربر «در حال آماده‌سازی…» را می‌بیند.
  status: 'preparing' | 'rendering' | 'ready' | 'failed' | 'cancelled';
  format: 'pdf' | 'csv' | 'xlsx';
  entity: string | null;
  title: string | null;
  total: number;
  rows_rendered: number;
  elapsed_seconds: number;
  error: string | null;
  // وقتی ready است: لینک مستقیم فایل روی سرور (نه blob — IDM هم می‌گیرد)
  file_url: string | null;
}

export interface ChatReply {
  reply: string;
  session_id: string;
  tokens: number;
  max_tokens: number;
  used_tool: boolean;
  // اگر در این دور درخواست تعمیراتی آماده شده باشد، با این اطلاعات مودال تایید باز می‌شود
  pending_confirmation: PendingConfirmation | null;
  // اگر کاربر صدور حکم کار خواسته باشد، مودال گروه‌بندی خرابی‌ها با
  // این اطلاعات باز می‌شود (راوند ۵۴)
  pending_work_order_grouping: PendingWorkOrderGrouping | null;
  // اگر در این دور گزارش‌ساز اجرا شد، spec آن — دکمه دانلود PDF زیر پیام می‌آید
  report: ReportSpec | null;
  // اگر در این دور نمودار ساخته شد، spec آن — کارت نمودار زیر پیام (راوند ۶۸)
  chart: ChartSpec | null;
}

// spec گزارش‌ساز — همان چیزی که ابزار build_report گرفت؛ دکمه دانلود PDF
// همین را به /api/reports/pdf می‌فرستد تا همان لیست به PDF تبدیل شود
export interface ReportFilter {
  field: string;
  op: string;
  value: string | number | null;
}

// spec نمودار (راوند ۶۸) — همان چیزی که ابزار build_chart گرفت؛
// کارت چت از رویش PNG می‌گیرد و دکمه دانلود PNG/PDF دارد.
export interface ChartSpec {
  chart_type: string;
  entity: string;
  dimension: string;
  measure: string;
  series: string | null;
  filters: ReportFilter[];
  title: string;
}

export interface ReportSpec {
  entity: string;
  filters: ReportFilter[];
  sort_by: string | null;
  sort_dir: string;
  limit: number;
  // تعداد واقعی ردیف‌ها — سرور (چت) آن را با COUNT حساب کرده و PDF
  // بدون COUNT دوباره ساخته می‌شود؛ نبودش یعنی PDF خودش COUNT می‌زند.
  total?: number;
}

// تاییدیه در انتظار درخواست تعمیراتی — همان چیزی که مودال نشان می‌دهد
export interface PendingConfirmation {
  confirmation_id: string;
  plate: string;
  equipment: string;
  evaluation_id: string;
  fault_id: string;
  fault: string;
  fault_ids: string[];
  faults: { tracking: string; description: string }[];
  description: string;
  // گزارش ارزیابی که درخواست از آن می‌آید؛ اولِ مودال نشان داده می‌شود
  inspection: { tracking: string; subsystem: string; note: string; date: string; summary: string } | null;
}

export interface ConfirmResult {
  ok: boolean;
  tracking: string | null;
  message: string;
}

// مودال گروه‌بندی خرابی‌ها برای صدور حکم کار (راوند ۵۴): خرابی‌های
// بدون حکم درخواست؛ کاربر هر کدام را به یک گروه (حکم کار) می‌دهد.
export interface PendingWorkOrderGrouping {
  request_id: string;
  plate: string;
  request_status: string;
  // تعمیرگاهی که کاربر در چت گفته؛ پیش‌فرض گروه اول (اختیاری)
  default_shop: string;
  faults: {
    tracking: string;
    description: string;
    severity: string;
    impact: number | null;
    subsystem: string;
  }[];
}

export interface WorkOrderGroupInput {
  fault_ids: string[];
  shop: string;
}

export interface WorkOrderGroupingResult {
  ok: boolean;
  tracking: string | null;
  trackings: string[];
  message: string;
}

// جواب ثبت از راه فرم (راوند ۵۹) — همان دیکشنری قدم workflow:
// ok، شماره رهگیری، پیام «مرحله بعدی»؛ و اگر درخواست تعمیراتی
// تاییدیه در انتظار ساخت، needs_confirmation + summary آن.
export interface FormResult {
  ok: boolean;
  tracking: string | null;
  message: string;
  needs_confirmation?: boolean;
  confirmation_id?: string | null;
  summary?: Record<string, unknown> | null;
}

// تعمیرکاران یک تعمیرگاه (راوند ۷۰)
export interface GarageMechanics {
  garage: string;
  name: string;
  mechanics: { code: string; name: string; specialty: string }[];
}

// حذف رکورد از گرید فرم‌ها (راوند ۵۷): فقط رکورد بی‌اتصال حذف
// می‌شود؛ اگر وصل بود، blockers لیست اتصال‌هاست (برچسب، تعداد،
// نمونه شماره رهگیری، مسیر و دلیل) برای مودال «قابل حذف نیست».
export interface DeleteBlocker {
  label_fa: string;
  count: number;
  samples: string[];
  path_fa: string;
  reason_fa: string;
}

export interface DeleteResult {
  ok: boolean;
  deleted: boolean;
  not_found: boolean;
  entity: string;
  tracking: string;
  blockers: DeleteBlocker[];
  message_fa: string;
}

export interface ModuleInfo {
  key: string;
  name: string;
  count: number;
}

export interface StageInfo {
  key: string;
  name: string;
  prefix: string;
  description: string;
}

export interface ModulesResponse {
  modules: ModuleInfo[];
  stages: StageInfo[];
}

export interface RecordsResponse {
  module: string;
  name: string;
  // پیجینگ سمت سرور (راوند ۲۴): فقط همین صفحه + تعداد کل
  total: number;
  page: number;
  page_size: number;
  records: Record<string, unknown>[];
}

// تاریخچه کامل یک پلاک — DTO از /api/vehicles/{plate}/history
// (راوند ۲۴): تجهیز + همه سوابق همان پلاک، برای مودال گاراژ.
export interface VehicleHistory {
  vehicle: Record<string, unknown>;
  inspections: Record<string, unknown>[];
  evaluations: Record<string, unknown>[];
  faults: Record<string, unknown>[];
  requests: Record<string, unknown>[];
  work_orders: Record<string, unknown>[];
}

@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);
  // آدرس API پایتون (FastAPI روی پورت 8000)
  private base = 'http://localhost:8000/api';

  send(message: string, sessionId: string | null): Observable<ChatReply> {
    return this.http.post<ChatReply>(`${this.base}/chat`, {
      message,
      session_id: sessionId,
    });
  }

  // همان گزارش چت را به PDF فارسی تبدیل کن و فایلش را برگردان.
  // جواب ۴۰۰ (مثلا فونت نیست) بدنه‌اش JSON است ولی چون responseType
  // برابر blob است، خطا هم به‌صورت Blob می‌رسد — app.ts آن را می‌خواند.
  // راوند ۳۶: گزارش بزرگ (بالای ۲۰۰۰ ردیف) به‌جای PDF، ۲۰۲ با JSON
  // جاب برمی‌گرداند (آن هم به‌صورت Blob می‌رسد؛ app.ts با Content-Type
  // تشخیصش می‌دهد) و فرانت‌اند با getReportJob پیشرفت را می‌پرسد.
  downloadReportPdf(spec: ReportSpec): Observable<HttpResponse<Blob>> {
    return this.http.post(`${this.base}/reports/pdf`, spec, {
      observe: 'response',
      responseType: 'blob',
    });
  }

  // وضعیت یک جاب گزارش پس‌زمینه (راوند ۳۶: PDF؛ راوند ۳۷: CSV):
  // پیشرفت + آماده/ناموفق.
  getReportJob(jobId: string): Observable<ReportJob> {
    return this.http.get<ReportJob>(`${this.base}/reports/jobs/${jobId}`);
  }

  // همان گزارش چت را به CSV بده (راوند ۳۷) — جواب همیشه JSON است:
  // گزارش کوچک ۲۰۰ با جاب ready + file_url؛ گزارش بزرگ ۲۰۲ با جاب.
  // (برخلاف PDF که بایت برمی‌گرداند — CSV همیشه لینک مستقیم است.)
  downloadReportCsv(spec: ReportSpec): Observable<HttpResponse<ReportJob>> {
    return this.http.post<ReportJob>(`${this.base}/reports/csv`, spec, {
      observe: 'response',
    });
  }

  // همان گزارش چت را به Excel بده (راوند ۴۲) — مثل CSV، جواب همیشه
  // JSON است: گزارش کوچک ۲۰۰ با جاب ready + file_url؛ گزارش بزرگ
  // ۲۰۲ با جاب. فایل .xlsx واقعی است (عددها عدد می‌مانند).
  downloadReportXlsx(spec: ReportSpec): Observable<HttpResponse<ReportJob>> {
    return this.http.post<ReportJob>(`${this.base}/reports/xlsx`, spec, {
      observe: 'response',
    });
  }

  // ساخت یک جاب گزارش را متوقف کن (راوند ۶۷ — دکمه «توقف»):
  // جاب در حال ساخت cancelled می‌شود و فایل نیمه‌کاره‌اش پاک می‌شود.
  cancelReportJob(jobId: string): Observable<ReportJob> {
    return this.http.post<ReportJob>(`${this.base}/reports/jobs/${jobId}/cancel`, {});
  }

  // لینک مستقیم فایل PDF تمام‌شده یک جاب (راوند ۳۶) — URL واقعی روی
  // سرور، نه blob؛ مرورگر و IDM مستقیم دانلودش می‌کنند (resume هم دارد).
  reportJobFileUrl(jobId: string): string {
    return `${this.base}/reports/jobs/${jobId}/file`;
  }

  // نمودار رنگی PNG/PDF (راوند ۶۸) — فوری ساخته می‌شود، blob برمی‌گردد.
  downloadChart(spec: ChartSpec, format: 'png' | 'pdf'): Observable<HttpResponse<Blob>> {
    return this.http.post(`${this.base}/charts/${format}`, spec, {
      observe: 'response',
      responseType: 'blob',
    });
  }

  // تایید یا رد درخواست تعمیراتی آماده‌شده (از مودال تایید)
  // sessionId: جلسه چتی که تاییدیه از آن آمده، تا نتیجه تایید به مکالمه‌اش اضافه شود
  confirmRepairRequest(confirmationId: string, confirmed: boolean, sessionId: string | null): Observable<ConfirmResult> {
    return this.http.post<ConfirmResult>(`${this.base}/confirm-repair-request`, {
      confirmation_id: confirmationId,
      confirmed,
      session_id: sessionId,
    });
  }

  // انتخاب مودال گروه‌بندی را به حکم کارها تبدیل کن (راوند ۵۴)
  submitWorkOrderGrouping(
    requestId: string,
    groups: WorkOrderGroupInput[],
    sessionId: string | null,
  ): Observable<WorkOrderGroupingResult> {
    return this.http.post<WorkOrderGroupingResult>(`${this.base}/work-order-grouping`, {
      request_id: requestId,
      groups,
      session_id: sessionId,
    });
  }

  getModules(): Observable<ModulesResponse> {
    return this.http.get<ModulesResponse>(`${this.base}/modules`);
  }

  // یک صفحه از رکوردهای ماژول (راوند ۲۴: پیجینگ سمت سرور)؛
  // q فقط برای تجهیزها (نام/پلاک/یگان).
  getRecords(moduleKey: string, page = 1, pageSize = 10, q?: string): Observable<RecordsResponse> {
    let params = new HttpParams().set('page', page).set('page_size', pageSize);
    if (q) params = params.set('q', q);
    return this.http.get<RecordsResponse>(`${this.base}/records/${moduleKey}`, { params }).pipe(timeout(20000));
  }

  // تاریخچه کامل یک پلاک، برای مودال گاراژ
  getVehicleHistory(plate: string): Observable<VehicleHistory> {
    return this.http.get<VehicleHistory>(`${this.base}/vehicles/${encodeURIComponent(plate)}/history`);
  }

  // جزئیات یک رکورد با شماره رهگیری (راوند ۲۸)
  getRecord(moduleKey: string, trackingId: string): Observable<{ module: string; name: string; record: Record<string, unknown> }> {
    return this.http.get<{ module: string; name: string; record: Record<string, unknown> }>(
      `${this.base}/records/${moduleKey}/${encodeURIComponent(trackingId)}`,
    );
  }

  // حذف رکورد گرید (راوند ۵۷) — فقط بی‌اتصال؛ وصل یعنی ok=false
  // همراه لیست اتصال‌ها، بدون حذف آبشاری.
  deleteRecord(moduleKey: string, trackingId: string): Observable<DeleteResult> {
    return this.http.delete<DeleteResult>(
      `${this.base}/records/${moduleKey}/${encodeURIComponent(trackingId)}`,
    );
  }

  // --- تب «فرم‌ها» (راوند ۵۹) ---
  // تاریخ امروز شمسی — فرم ارزیابی خالی یعنی همین تاریخ.
  getToday(): Observable<{ today: string }> {
    return this.http.get<{ today: string }>(`${this.base}/forms/today`);
  }

  // ثبت از راه فرم: همان قدم workflow که چت صدا می‌زند.
  submitForm(endpoint: string, body: Record<string, unknown>): Observable<FormResult> {
    return this.http.post<FormResult>(`${this.base}/forms/${endpoint}`, body);
  }

  // تعمیرکاران یک تعمیرگاه (راوند ۷۰) — لیست فرم تعمیرگاه با دکمه برداشتن.
  garageMechanics(garage: string): Observable<GarageMechanics> {
    return this.http.get<GarageMechanics>(`${this.base}/forms/garage-mechanics`, {
      params: { garage },
    });
  }
}
