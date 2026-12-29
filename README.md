# ماژول اتصال SSH پنل Backpack به ربات AMOZA

## فایل‌های موجود
- `backpack_ssh.py`: هسته اصلی اجرای دستورات SSH (محدود به آیدی عددی <ADMIN_TELEGRAM_ID>)
- `test_backpack.py`: اسکریپت تست آفلاین قبل از اتصال به ربات اصلی
- `backpack_handlers.py`: هندلرها و کیبورد شیشه‌ای تلگرام (نسخه python-telegram-bot v20+)

## مراحل تست روی سرور
1. فایل‌ها را داخل پوشه `/opt/amoza/` قرار دهید.
2. مطمئن شوید کلید SSH بدون پسورد روی سرورها کپی شده است:
   ```bash
   ssh-keygen -t ed25519 -N "" -f /root/.ssh/id_ed25519
   ssh-copy-id -i /root/.ssh/id_ed25519.pub root@<IRAN_SERVER_IP>
   ssh-copy-id -i /root/.ssh/id_ed25519.pub root@<KHAREJ_SERVER_IP>
   ```
3. تست آفلاین را اجرا کنید:
   ```bash
   cd /opt/amoza && python3 test_backpack.py
   ```
4. پس از موفقیت تست، در فایل اصلی ربات `register_backpack_handlers(application)` را اضافه کنید.
