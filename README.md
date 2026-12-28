<div align="center" dir="rtl">

# 🛡️ AMOZA

### ربات فروش و مدیریت نمایندگی PasarGuard

فروش، تمدید و مدیریت پنل‌های نمایندگی؛ مستقیم از داخل تلگرام

<p>
  <a href="docs/INSTALLATION.md">📥 راهنمای کامل نصب</a>
  &nbsp;·&nbsp;
  <a href="docs/CONFIGURATION.md">⚙️ راهنمای تنظیمات</a>
  &nbsp;·&nbsp;
  <a href="docs/BACKUP-RESTORE.md">💾 بکاپ و بازیابی</a>
</p>

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-Bot-26A5E4?style=flat-square&logo=telegram&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Ubuntu%20%7C%20Debian-E95420?style=flat-square&logo=linux&logoColor=white)
![License](https://img.shields.io/badge/License-Proprietary-red?style=flat-square)

[📣 کانال رسمی](https://t.me/AmoHaji)　|　[🔐 سیاست امنیتی](SECURITY.md)

</div>

---

<div dir="rtl" align="right">

## معرفی

**AMOZA** ربات تلگرامی فروش و مدیریت نمایندگی‌های **PasarGuard** است. کاربران می‌توانند پلن تهیه کنند، پنل‌های خود را تمدید کنند و سفارش‌ها و موجودی‌شان را ببینند. مدیر نیز ابزارهای مدیریت فروش، کاربران، پلن‌ها و گزارش‌ها را در اختیار دارد.

</div>

<div align="center" dir="rtl">

## 🚀 نصب سریع

برای نصب روی سرور Ubuntu یا Debian، دستور زیر را اجرا کنید:

</div>

```bash
curl -fsSL --proto '=https' --tlsv1.2 https://raw.githubusercontent.com/AmoHajiorg/AMOZA/main/install.sh -o install.sh && sudo bash install.sh
```

<div align="center" dir="rtl">

**پس از نصب، منوی مدیریت با دستور زیر اجرا می‌شود:**

</div>

```bash
sudo amoza
```

<div align="center" dir="rtl">

<a href="docs/INSTALLATION.md"><strong>📖 مشاهده راهنمای کامل نصب، پیش‌نیازها و عیب‌یابی ←</strong></a>

</div>

---

<div dir="rtl" align="right">

## ✨ امکانات

### امکانات کاربران

</div>

<table align="center" dir="rtl">
  <thead>
    <tr><th align="center">قابلیت</th><th align="center">توضیحات</th></tr>
  </thead>
  <tbody>
    <tr><td align="right">🛒 خرید پنل نمایندگی</td><td align="right">مشاهده پلن‌ها و ثبت سفارش</td></tr>
    <tr><td align="right">➕ تمدید حجم</td><td align="right">تمدید پنل‌های متصل</td></tr>
    <tr><td align="right">📊 پنل‌های من</td><td align="right">مشاهده پنل‌ها و وضعیت آن‌ها</td></tr>
    <tr><td align="right">🔗 اتصال پنل قبلی</td><td align="right">افزودن پنل موجود به حساب کاربر</td></tr>
    <tr><td align="right">👛 کیف پول</td><td align="right">مشاهده و استفاده از موجودی</td></tr>
    <tr><td align="right">🤝 معرفی دوستان</td><td align="right">لینک معرفی و زیرمجموعه‌گیری</td></tr>
    <tr><td align="right">☎️ پشتیبانی</td><td align="right">دسترسی به مسیر پشتیبانی</td></tr>
  </tbody>
</table>

<div dir="rtl" align="right">

### امکانات مدیر

</div>

<table align="center" dir="rtl">
  <thead>
    <tr><th align="center">قابلیت</th><th align="center">توضیحات</th></tr>
  </thead>
  <tbody>
    <tr><td align="right">📦 مدیریت پلن‌ها</td><td align="right">تعریف پلن و قیمت‌گذاری هر گیگ</td></tr>
    <tr><td align="right">🎟️ تخفیف و هدیه</td><td align="right">مدیریت کد تخفیف و هدیه همگانی</td></tr>
    <tr><td align="right">🧾 سفارش‌ها</td><td align="right">مشاهده و بررسی سفارش‌ها</td></tr>
    <tr><td align="right">👥 مدیریت ادمین‌ها</td><td align="right">ساخت و مدیریت دسترسی مدیران</td></tr>
    <tr><td align="right">📢 پیام همگانی</td><td align="right">ارسال پیام و مدیریت کاربران</td></tr>
    <tr><td align="right">📈 گزارش‌ها</td><td align="right">آمار و گزارش‌های روزانه</td></tr>
    <tr><td align="right">🩺 سلامت و بکاپ</td><td align="right">بررسی وضعیت سرویس و تهیه نسخه پشتیبان</td></tr>
  </tbody>
</table>

<div dir="rtl" align="right">

### موتور PAYG

موتور PAYG برای تمدید پله‌ای بر اساس نرخ هر گیگ، آستانه شارژ و سقف روزانه طراحی شده است. در صورت بروز خطاهای پیاپی API، امکان توقف خودکار عملیات وجود دارد.

### هشدارهای قابل تنظیم

کاربر می‌تواند آستانه حجم باقی‌مانده و اعلان‌های مرتبط با حجم، PAYG و موجودی را برای پنل‌های خود تنظیم کند.

---

## 🛒 مسیر کلی خرید

</div>

```mermaid
flowchart LR
    A([انتخاب پلن]) --> B[صدور فاکتور]
    B --> C[ارسال رسید]
    C --> D{بررسی سفارش}
    D -->|تأیید| E([تحویل یا تمدید پنل])
    D -->|رد| F([اطلاع به کاربر])
```

<div dir="rtl" align="right">

---

## 🤖 دستورات ربات

</div>

<table align="center" dir="rtl">
  <thead>
    <tr><th align="center">دستور</th><th align="center">کاربرد</th><th align="center">دسترسی</th></tr>
  </thead>
  <tbody>
    <tr><td align="center"><code dir="ltr">/start</code></td><td align="right">شروع و نمایش منوی اصلی</td><td align="center">همه</td></tr>
    <tr><td align="center"><code dir="ltr">/ref</code></td><td align="right">دریافت لینک معرفی</td><td align="center">همه</td></tr>
    <tr><td align="center"><code dir="ltr">/about</code></td><td align="right">اطلاعات ربات و بررسی اصالت</td><td align="center">همه</td></tr>
    <tr><td align="center"><code dir="ltr">/health</code></td><td align="right">گزارش سلامت سیستم</td><td align="center">مالک</td></tr>
    <tr><td align="center"><code dir="ltr">/payg</code></td><td align="right">مدیریت PAYG</td><td align="center">مالک</td></tr>
    <tr><td align="center"><code dir="ltr">/setlog</code></td><td align="right">تنظیم گروه لاگ</td><td align="center">مالک</td></tr>
    <tr><td align="center"><code dir="ltr">/setsupport</code></td><td align="right">تنظیم آیدی پشتیبانی</td><td align="center">مالک</td></tr>
  </tbody>
</table>

<div dir="rtl" align="right">

---

## 🔄 مدیریت سرور و به‌روزرسانی

منوی مدیریتی با دستور `sudo amoza` باز می‌شود. از این منو می‌توانید سرویس را مدیریت کنید، گزارش‌ها را ببینید، بکاپ بگیرید یا اطلاعات را بازیابی کنید.

</div>

```bash
sudo amoza update           # نمایش گزینه‌های به‌روزرسانی
sudo amoza update online    # دریافت نسخه از مخزن تنظیم‌شده
sudo amoza update offline   # انتخاب فایل به‌روزرسانی محلی
```

<div dir="rtl" align="right">

در فرایند به‌روزرسانی، پروژه پیش از اعمال تغییرات بکاپ می‌گیرد. جزئیات در [راهنمای بکاپ و بازیابی](docs/BACKUP-RESTORE.md) آمده است.

## 📚 مستندات

</div>

<table align="center" dir="rtl">
  <thead>
    <tr><th align="center">راهنما</th><th align="center">توضیحات</th></tr>
  </thead>
  <tbody>
    <tr><td align="right"><a href="docs/INSTALLATION.md">📥 نصب</a></td><td align="right">پیش‌نیازها، نصب و بررسی سرویس</td></tr>
    <tr><td align="right"><a href="docs/CONFIGURATION.md">⚙️ تنظیمات</a></td><td align="right">متغیرهای محیطی و فایل پیکربندی</td></tr>
    <tr><td align="right"><a href="docs/BACKUP-RESTORE.md">💾 بکاپ و بازیابی</a></td><td align="right">تهیه و بازگردانی نسخه پشتیبان</td></tr>
    <tr><td align="right"><a href="SECURITY.md">🔐 امنیت</a></td><td align="right">نگهداری اطلاعات محرمانه و گزارش آسیب‌پذیری</td></tr>
    <tr><td align="right"><a href="LICENSE">📄 مجوز</a> و <a href="NOTICE">اطلاعیه مالکیت</a></td><td align="right">شرایط استفاده و اطلاعیه مالکیت</td></tr>
  </tbody>
</table>

<div dir="rtl" align="right">

## 🔐 امنیت و اطلاعات محرمانه

- فایل‌های `.env`، `.secret.key`، پایگاه داده و بکاپ‌ها را در مخزن عمومی منتشر نکنید.
- اعتبارسنجی گواهی SSL پنل را غیرفعال نکنید؛ مقدار پیش‌فرض `PANEL_VERIFY_SSL=1` است.
- برای ربات، نقش نمایندگی با حداقل دسترسی لازم را در پنل انتخاب کنید.
- برای جزئیات بیشتر، [SECURITY.md](SECURITY.md) را مطالعه کنید.

## 📜 مجوز و حق نشر

AMOZA یک پروژه اختصاصی است و **تمام حقوق آن محفوظ** است. مشاهده مخزن یا استفاده مطابق شرایط مجوز، به معنی اعطای حق بازنشر، فروش، تغییر نام یا توزیع مجدد نیست. برای جزئیات، فایل‌های [LICENSE](LICENSE) و [NOTICE](NOTICE) را بخوانید.

</div>

<div align="center" dir="rtl">

---

**ساخته‌شده با ❤️ توسط HajAmir**  
[کانال رسمی @AmoHaji](https://t.me/AmoHaji)

</div>
