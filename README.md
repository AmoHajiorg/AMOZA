<div align="center">

# 🛡️ AMOZA

### ربات فروش و مدیریت نمایندگی PasarGuard

فروش، تمدید و مدیریت پنل‌های نمایندگی، مستقیم از داخل تلگرام

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-Bot-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)
![Linux](https://img.shields.io/badge/Ubuntu%20%2F%20Debian-systemd-E95420?style=for-the-badge&logo=linux&logoColor=white)
![License](https://img.shields.io/badge/License-All%20Rights%20Reserved-red?style=for-the-badge)

[📣 کانال رسمی](https://t.me/AmoHaji) • [🚀 نصب سریع](#install) • [✨ امکانات](#features) • [🔐 امنیت](SECURITY.md)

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
| ➕ تمدید حجم | 🎟️ کد تخفیف و هدیه همگانی |
| 📊 مشاهده پنل‌های من | 🧾 بررسی سفارش‌ها و تأیید خودکار |
| 🔗 اتصال پنل قبلی | 👥 ساخت و مدیریت ادمین‌ها |
| 👛 کیف پول | 📢 پیام همگانی و مسدودسازی |
| 🤝 معرفی و زیرمجموعه‌گیری | 📈 آمار و گزارش روزانه |
| ☎️ پشتیبانی | 🩺 سلامت سیستم و بکاپ |

### ⚡ موتور PAYG هوشمند
تمدید پله‌ای و اتمیک با نرخ هر گیگ، آستانه شارژ، سقف روزانه و توقف خودکار در خطاهای پیاپی API.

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
<summary><b>📁 نصب دستی (بدون گیت‌هاب)</b></summary>

<br>

۱. فایل‌های `amoza_bot.py` و `amoza_menu.sh` را در `/root/` آپلود کنید.

۲. منوی خودنصب‌شونده را اجرا کنید:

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

<!-- Project overview documentation -->
