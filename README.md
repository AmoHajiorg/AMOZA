<div align="center">

# 🛡️ AMOZA
### ربات فروش و مدیریت نمایندگی PasarGuard

فروش، تمدید و مدیریت پنل‌های نمایندگی، مستقیم از داخل تلگرام

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-Bot-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)
![Linux](https://img.shields.io/badge/Ubuntu%20%2F%20Debian-systemd-E95420?style=for-the-badge&logo=linux&logoColor=white)
![License](https://img.shields.io/badge/License-All%20Rights%20Reserved-red?style=for-the-badge)

[📣 کانال رسمی](https://t.me/AmoHaji) • [🚀 نصب سریع](#install) • [✨ امکانات](#features) • [⚡ سیستم PAYG](#payg) • [🔐 امنیت](SECURITY.md)

</div>

---

<a id="install"></a>

<div dir="rtl">

## 🚀 نصب سریع

فقط همین یک خط را روی سرور اجرا کنید:

</div>

```bash
curl -fsSL --proto '=https' --tlsv1.2 https://raw.githubusercontent.com/AmoHajiorg/AMOZA/main/install.sh -o install.sh && sudo bash install.sh
```

<div dir="rtl">

نصب‌کننده **توکن ربات**، **آیدی عددی مالک** و چند تنظیم دیگر را می‌پرسد. بعد از آن، مدیریت سرور فقط با یک دستور است:

</div>

```bash
sudo amoza
```

---

<a id="features"></a>

<div align="center" dir="rtl">

## ✨ امکانات

| 👤 برای کاربر | 👑 برای مدیر |
|:---:|:---:|
| 🛒 خرید پنل نمایندگی | 📦 مدیریت پلن‌ها و قیمت هر گیگ |
| 🎁 کانفیگ تست رایگان | 🎁 تنظیم حجم (مگ/گیگ) و مدت تست |
| ➕ تمدید حجم | 🎟️ کد تخفیف و هدیه همگانی |
| 📊 مشاهده پنل‌های من | 🧾 بررسی سفارش‌ها و تأیید خودکار |
| 🔗 اتصال پنل قبلی | 👥 ساخت و مدیریت ادمین‌ها |
| 👛 کیف پول | 📢 پیام همگانی و مسدودسازی |
| 🤝 معرفی و زیرمجموعه‌گیری | 📈 آمار و گزارش روزانه |
| ☎️ پشتیبانی | 🩺 سلامت سیستم و بکاپ |

</div>

---

<a id="payg"></a>

<div align="center" dir="rtl">

## ⚡ موتور PAYG هوشمند

### پرداخت بر اساس مصرف؛ تمدید خودکار و کنترل هزینه‌ها

**PAYG (Pay As You Go)** یکی از قابلیت‌های کلیدی AMOZA است. با این سیستم، هزینه بر اساس حجم مصرف‌شده و نرخ تعیین‌شده به‌ازای هر گیگابایت محاسبه می‌شود؛ در نتیجه مدیریت تمدید و هزینه مصرف، به‌صورت خودکار و مرحله‌ای انجام می‌شود.

**قابلیت‌های PAYG در AMOZA:**

- 💳 محاسبه هزینه بر اساس نرخ هر گیگابایت
- 🔄 تمدید پله‌ای و اتمیک
- 🎯 تعیین آستانه شارژ
- 🛡️ امکان تعیین سقف مصرف روزانه
- ⛔ توقف خودکار در صورت بروز خطاهای پیاپی API
- 🔔 اعلان‌های مربوط به مصرف PAYG و موجودی

| قابلیت | کاربرد |
|:---:|:---|
| نرخ هر گیگابایت | تعیین هزینه متناسب با میزان مصرف |
| آستانه شارژ | مشخص‌کردن حد شروع عملیات شارژ |
| سقف روزانه | کنترل میزان مصرف و هزینه |
| تمدید اتمیک | اجرای مرحله‌ای عملیات با سازوکار اتمیک |
| توقف خودکار | جلوگیری از ادامه عملیات هنگام خطاهای متوالی API |

**با PAYG در AMOZA، تمدید و محاسبه هزینه مصرف به فرایندی خودکار و قابل‌کنترل تبدیل می‌شود.**

### 🔔 هشدارهای قابل تنظیم

هر کاربر می‌تواند برای هر پنل، آستانه حجم باقی‌مانده و اعلان‌های حجم، PAYG و موجودی را تنظیم کند.

</div>

---

<div dir="rtl">

## 🔄 مسیر خرید

</div>

```mermaid
flowchart LR
    A([🛒 انتخاب پلن]) --> B[🧾 فاکتور]
    B --> C[📸 ارسال رسید]
    C --> D{بررسی سفارش}
    D -->|تأیید| E([🎉 تحویل یا تمدید پنل])
    D -->|رد| F([❌ اطلاع به کاربر])
```

---

<div align="center" dir="rtl">

## ⌨️ دستورات ربات

| دستور | کاربرد | دسترسی |
|:---:|:---:|:---:|
| <code dir="ltr">/start</code> | شروع و منوی اصلی | همه |
| <code dir="ltr">/ref</code> | لینک معرفی | همه |
| <code dir="ltr">/about</code> | درباره ربات و بررسی اصالت | همه |
| <code dir="ltr">/health</code> | گزارش سلامت سیستم | مالک |
| <code dir="ltr">/payg</code> | مدیریت PAYG | مالک |
| <code dir="ltr">/setlog</code> | تنظیم گروه لاگ | مالک |
| <code dir="ltr">/setsupport</code> | تنظیم آیدی پشتیبانی | مالک |

</div>

---

<div dir="rtl">

## ♻️ آپدیت

</div>

```bash
sudo amoza update            # منوی آپدیت
sudo amoza update online     # دریافت از GitHub
sudo amoza update offline    # نصب از روی فایل
```

<div dir="rtl">

- **آنلاین:** دانلود امن با HTTPS، پشتیبانی از مخزن خصوصی (با `GITHUB_TOKEN`) و بررسی `SHA256SUMS`
- **آفلاین:** پشتیبانی از فایل‌های <code dir="ltr">.py</code>، <code dir="ltr">.sh</code>، <code dir="ltr">.zip</code> و <code dir="ltr">.tar.gz</code>
- **خیال راحت:** پیش از آپدیت بکاپ گرفته می‌شود و در صورت خطا، نسخه قبلی برمی‌گردد

---

<details>
<summary><b>📁 نصب دستی و بسته آفلاین</b></summary>

<br>

**دانلود بسته نصب آفلاین AMOZA v3.5.1:**

[⬇️ دانلود AMOZA-v3.5.1-Offline.zip](https://github.com/AmoHajiorg/AMOZA/releases/download/v3.5.1/AMOZA-v3.5.1-Offline.zip)

این بسته شامل فایل‌های `amoza_bot.py`، `amoza_menu.sh`، `VERSION`، `requirements.txt` و `SHA256SUMS` است.

۱. فایل ZIP را دانلود و استخراج کنید و هر دو فایل را در مسیر `/root/` سرور قرار دهید.

۲. منوی نصب را اجرا کنید:

<div dir="ltr">

```bash
sudo bash /root/amoza_menu.sh
```

</div>

۳. گزینه `1) install` را انتخاب کنید و مسیر `/root/amoza_bot.py` را بدهید.

</details>

<details>
<summary><b>🔐 امنیت</b></summary>

<br>

- رمزنگاری احرازهویت‌شده (`SHA-256 CTR + HMAC-SHA256`)
- پاک‌سازی خودکار توکن‌ها از لاگ
- قفل ضد Brute-Force
- محافظت در برابر `Zip Slip` و `Tar Slip`
- Sandboxing سرویس `systemd`

</details>

---

## 📜 حق نشر

> تمامی حقوق این پروژه متعلق به **HajAmir (@AmoHaji)** است. بازنشر، فروش یا تغییر نام سازنده بدون اجازه کتبی ممنوع است. جزئیات در [`LICENSE`](LICENSE) و [`NOTICE`](NOTICE).

</div>

<div align="center">

**ساخته‌شده با ❤️ توسط HajAmir**

⭐ اگر AMOZA به کارتان آمد، به پروژه ستاره بدهید

</div>
