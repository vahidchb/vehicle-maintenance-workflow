// لایه توفان (رعد و برق + باران تند) — راوند ۶۲ دور دوم.
// کامپوننت مستقل و قابل‌استفاده دوباره: پشت صفحه لاگین و پشت محتوای
// اپ اصلی (بعد از لاگین) می‌نشیند؛ فقط CSS، بدون JS و بدون وابستگی
// تازه. باران با transform می‌ریزد (شتاب سخت‌افزاری، حلقه بی‌درز)؛
// فلش و صاعقه فقط opacity هستند. همه‌چیز نیمه‌شفاف و کم‌نور است تا
// متن خوانا بماند.
import { Component } from '@angular/core';

@Component({
  selector: 'app-storm',
  templateUrl: './storm.html',
  styleUrl: './storm.css',
})
export class StormComponent {}
