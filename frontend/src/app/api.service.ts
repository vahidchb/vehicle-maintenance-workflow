import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpResponse } from '@angular/common/http';
import { Observable } from 'rxjs';

export interface ChatReply {
  reply: string;
  session_id: string;
  tokens: number;
  max_tokens: number;
  used_tool: boolean;
  // اگر در این دور درخواست تعمیراتی آماده شده باشد، با این اطلاعات مودال تایید باز می‌شود
  pending_confirmation: PendingConfirmation | null;
  // اگر در این دور گزارش‌ساز اجرا شد، spec آن — دکمه دانلود PDF زیر پیام می‌آید
  report: ReportSpec | null;
}

// spec گزارش‌ساز — همان چیزی که ابزار build_report گرفت؛ دکمه دانلود PDF
// همین را به /api/reports/pdf می‌فرستد تا همان لیست به PDF تبدیل شود
export interface ReportFilter {
  field: string;
  op: string;
  value: string | number | null;
}

export interface ReportSpec {
  entity: string;
  filters: ReportFilter[];
  sort_by: string | null;
  sort_dir: string;
  limit: number;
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
  records: Record<string, unknown>[];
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
  downloadReportPdf(spec: ReportSpec): Observable<HttpResponse<Blob>> {
    return this.http.post(`${this.base}/reports/pdf`, spec, {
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

  getModules(): Observable<ModulesResponse> {
    return this.http.get<ModulesResponse>(`${this.base}/modules`);
  }

  getRecords(moduleKey: string): Observable<RecordsResponse> {
    return this.http.get<RecordsResponse>(`${this.base}/records/${moduleKey}`);
  }
}
