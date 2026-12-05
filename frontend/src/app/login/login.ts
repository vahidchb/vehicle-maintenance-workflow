// صفحه لاگین — بک‌گراند خالی است (تصمیم وحید، ۲۰۲۶-۱۲-۰۵):
// فقط سرمه‌ای تیره #020617، هیچ چیز پشت کارت نیست؛ کارت شیشه‌ای
// وسط + ۸ آیکن شیشه‌ای در دو طرف (۴ + ۴). ورود نمایشی است
// (بدون نام کاربری/رمز)؛ احراز هویت واقعی قدم جداست.
import {
  Component,
  EventEmitter,
  HostListener,
  Output,
} from '@angular/core';

interface Category {
  img: string;
  label: string;
}

@Component({
  selector: 'app-login',
  templateUrl: './login.html',
  styleUrl: './login.css',
})
export class LoginComponent {
  @Output() login = new EventEmitter<void>();

  // راست (۴ تا): بسترها — چپ (۴ تا): پشتیبانی. مساوی تقسیم شده‌اند.
  // ترتیب نمایشی در قالب با order فلکس مشخص است، نه با ترتیب DOM.
  categoriesRight: Category[] = [
    { img: '/login/vehicle.webp', label: 'خودرویی' },
    { img: '/login/naval.webp', label: 'شناوری' },
    { img: '/login/aviation.webp', label: 'هواپیمایی' },
    { img: '/login/armored.webp', label: 'زرهی' },
  ];

  categoriesLeft: Category[] = [
    { img: '/login/airdefense.webp', label: 'پدافندی' },
    { img: '/login/parts.webp', label: 'قطعات' },
    { img: '/login/weapons.webp', label: 'سلاح' },
    { img: '/login/optics.webp', label: 'اپتیک' },
  ];

  private entered = false;

  // Enter هم وارد می‌شود — بدون اینکه اول جایی کلیک شده باشد
  @HostListener('window:keydown', ['$event'])
  onWindowKeydown(event: KeyboardEvent) {
    if (event.key === 'Enter') this.onEnter();
  }

  // ورود — فقط یک بار (کلیک دوباره یا Enter دوباره نادیده گرفته می‌شود)
  onEnter() {
    if (this.entered) return;
    this.entered = true;
    this.login.emit();
  }

  // اگر فایل عکس نبود، همان آیکن مخفی می‌شود تا هیچ‌وقت تصویر خراب
  // دیده نشود (بقیه آیکن‌ها سر جایشان می‌مانند)
  onCategoryImageError(event: Event) {
    const img = event.target as HTMLImageElement;
    img.closest('.cat-wrap')?.remove();
  }
}
