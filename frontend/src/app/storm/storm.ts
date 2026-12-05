// لایه توفان (رعد و برق نارنجی + باران تند) — راوند ۶۲ دور سوم.
// کامپوننت مستقل و قابل‌استفاده دوباره: پشت صفحه لاگین و پشت محتوای
// اپ اصلی (بعد از لاگین) می‌نشیند؛ فقط CSS، بدون JS و بدون وابستگی
// تازه. باران با transform می‌ریزد (شتاب سخت‌افزاری، حلقه بی‌درز)؛
// صاعقه با clip-path از بالا به پایین می‌زند و فلش فقط opacity است.
// همه‌چیز نیمه‌شفاف و کم‌نور است تا متن خوانا بماند.
import { Component } from '@angular/core';

@Component({
  selector: 'app-storm',
  templateUrl: './storm.html',
  styleUrl: './storm.css',
})
export class StormComponent {}
