// صفحه خوش‌آمد (راوند ۶۱) — بوت اپ روی این صفحه است، نه روی اسپلش.
// لوگوی خودرو + «نت» با سه نشان اعتماد آبی (سپر/قفل/تیک — فقط نشان
// تصویری‌اند، هیچ ادعای امنیتی در متن نیست چون لاگین نداریم) و یک
// دکمه «ورود به نت خودرویی» که انیمیشن اسپلش را پخش می‌کند.
import { Component, EventEmitter, Output } from '@angular/core';

@Component({
  selector: 'app-welcome',
  templateUrl: './welcome.html',
  styleUrl: './welcome.css',
})
export class WelcomeComponent {
  @Output() enter = new EventEmitter<void>();

  // دکمه ورود — اسپلش را پخش می‌کند و بعد وارد اپ می‌شویم
  onEnter() {
    this.enter.emit();
  }
}
