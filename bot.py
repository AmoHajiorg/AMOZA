#!/usr/bin/env python3
"""AMOZA - ربات تلگرام فروش و مدیریت نمایندگی برای پنل PasarGuard.

Copyright (c) 2026 HajAmir (Telegram Channel: @AmoHaji). All Rights Reserved.
Unauthorized rebranding, reselling, or redistribution is prohibited. See LICENSE and NOTICE.
"""
import asyncio
import base64
import hashlib
import hmac
import html
import logging
import os
import re
import secrets
import sqlite3
import string
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from telegram import (
    CopyTextButton,
    InlineKeyboardButton as B,
    InlineKeyboardMarkup as M,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

BASE = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.environ["BOT_TOKEN"]
OWNER = int(os.environ["OWNER_ID"])
PROXY = os.environ.get("TELEGRAM_PROXY") or None
PANEL_VERIFY_SSL = os.environ.get("PANEL_VERIFY_SSL", "1").lower() not in ("0", "false", "no")
GB = 1024 ** 3
TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
AUTO_REJECT_MINUTES = 30
PROJECT_NAME = "AMOZA"
PROJECT_AUTHOR = "HajAmir"
PROJECT_CHANNEL = "AmoHaji"
PROJECT_LICENSE = "All Rights Reserved"
_ATTRIBUTION_SEAL = "d7bb6681f3629562"
BRAND_NAME = (os.environ.get("BRAND_NAME") or PROJECT_NAME).strip()[:64]
def _load_project_version() -> str:
    """خواندن نسخه مرکزی پروژه از فایل VERSION."""
    for _cand in (os.path.join(BASE, "VERSION"), "/opt/amoza/VERSION"):
        try:
            with open(_cand, "r", encoding="utf-8") as _vf:
                _v = _vf.read().strip()
                if _v:
                    return _v
        except OSError:
            pass
    return "unknown"


BOT_VERSION = _load_project_version()
DB_PATH = os.environ.get("DB_PATH") or os.path.join(BASE, "bot.db")
SECRET_KEY_PATH = os.environ.get("SECRET_KEY_PATH") or os.path.join(BASE, ".secret.key")
ALLOWED_QUICK_CHARGES = (300_000, 600_000, 1_000_000)
MAX_OPEN_RECEIPTS = 5
LINK_MAX_FAILS = 5
LINK_LOCK_SECONDS = 1800  # 30 دقیقه قفل موقت پس از ۵ تلاش ناموفق

_RUNTIME_SECRETS = set()


class _SecretRedactFilter(logging.Filter):
    """حذف توکن ربات، Bearer token و رمزهای حساس از خروجی لاگ."""
    _bearer_re = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]+", re.IGNORECASE)
    _tok_re = re.compile(r"\b\d{8,12}:[A-Za-z0-9_\-]{30,}\b")

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            msg = self._bearer_re.sub(r"\1[REDACTED]", msg)
            msg = self._tok_re.sub("[BOT_TOKEN_REDACTED]", msg)
            for s in list(_RUNTIME_SECRETS):
                if s and len(s) >= 6 and s in msg:
                    msg = msg.replace(s, "[SECRET_REDACTED]")
            record.msg = msg
            record.args = ()
        except Exception:
            pass
        return True


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger().addFilter(_SecretRedactFilter())
_RUNTIME_SECRETS.add(TOKEN)


def verify_attribution() -> bool:
    """بررسی دستکاری‌نشدن مشخصات سازنده اصلی."""
    cur = hashlib.sha256(
        f"{PROJECT_NAME}|{PROJECT_AUTHOR}|{PROJECT_CHANNEL}|{PROJECT_LICENSE}".encode("utf-8")
    ).hexdigest()[:16]
    return hmac.compare_digest(cur, _ATTRIBUTION_SEAL)


def integrity_badge() -> str:
    if verify_attribution():
        return f"✅ نسخه رسمی {PROJECT_NAME} v{BOT_VERSION} | سازنده: {PROJECT_AUTHOR} (@{PROJECT_CHANNEL})"
    return f"⚠️ هشدار: این نسخه دستکاری شده یا غیررسمی است (نسخه اصلی متعلق به {PROJECT_AUTHOR} | @{PROJECT_CHANNEL})."


def _chmod_600(path: str):
    try:
        if path and os.path.exists(path):
            os.chmod(path, 0o600)
    except OSError:
        pass


def _load_master_key() -> bytes:
    env_key = os.environ.get("SECRET_KEY", "").strip()
    if env_key:
        _RUNTIME_SECRETS.add(env_key)
        return hashlib.sha256(env_key.encode("utf-8")).digest()
    if os.path.exists(SECRET_KEY_PATH):
        _chmod_600(SECRET_KEY_PATH)
        raw = open(SECRET_KEY_PATH, "rb").read().strip()
        try:
            key = base64.urlsafe_b64decode(raw)
            if len(key) == 32:
                return key
        except Exception:
            pass
    key = os.urandom(32)
    b64 = base64.urlsafe_b64encode(key)
    try:
        fd = os.open(SECRET_KEY_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            os.write(fd, b64)
        finally:
            os.close(fd)
        return key
    except FileExistsError:
        raw = open(SECRET_KEY_PATH, "rb").read().strip()
        return base64.urlsafe_b64decode(raw)
    except OSError:
        # Fallback مشتق‌شده از TOKEN در صورت read-only بودن پوشه
        return hashlib.sha256(f"amoza-fallback:{TOKEN}".encode("utf-8")).digest()


_MASTER_KEY = _load_master_key()


def _keystream(enc_key: bytes, length: int) -> bytes:
    out = bytearray()
    ctr = 0
    while len(out) < length:
        out.extend(hashlib.sha256(enc_key + ctr.to_bytes(4, "big")).digest())
        ctr += 1
    return bytes(out[:length])


def encrypt_secret(plain: str) -> str:
    """رمزنگاری احرازهویت‌شده (Encrypt-then-MAC با SHA-256 CTR + HMAC-SHA256)."""
    if not plain:
        return ""
    if plain.startswith("enc:v1:"):
        return plain
    data = plain.encode("utf-8")
    nonce = os.urandom(16)
    enc_key = hmac.new(_MASTER_KEY, b"enc:" + nonce, hashlib.sha256).digest()
    mac_key = hmac.new(_MASTER_KEY, b"mac:" + nonce, hashlib.sha256).digest()
    ks = _keystream(enc_key, len(data))
    ct = bytes(a ^ b for a, b in zip(data, ks))
    tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    return (
        "enc:v1:"
        + base64.urlsafe_b64encode(nonce).decode("ascii")
        + ":"
        + base64.urlsafe_b64encode(ct).decode("ascii")
        + ":"
        + base64.urlsafe_b64encode(tag).decode("ascii")
    )


def decrypt_secret(blob: str) -> str:
    """رمزگشایی امن مقدار رمزنگاری‌شده (با پشتیبانی موقت از plaintext قدیمی)."""
    if not blob:
        return ""
    if not blob.startswith("enc:v1:"):
        return blob
    parts = blob.split(":")
    if len(parts) != 5:
        raise ValueError("فرمت داده رمزنگاری‌شده نامعتبر است.")
    nonce = base64.urlsafe_b64decode(parts[2].encode("ascii"))
    ct = base64.urlsafe_b64decode(parts[3].encode("ascii"))
    tag = base64.urlsafe_b64decode(parts[4].encode("ascii"))
    mac_key = hmac.new(_MASTER_KEY, b"mac:" + nonce, hashlib.sha256).digest()
    expected = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("کلید رمزنگاری (.secret.key) با دیتابیس همخوان نیست یا داده دستکاری شده.")
    enc_key = hmac.new(_MASTER_KEY, b"enc:" + nonce, hashlib.sha256).digest()
    ks = _keystream(enc_key, len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks)).decode("utf-8")


def _safe_int(val, default=None):
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _sanitize_env_note(s: str) -> str:
    return re.sub(r"[\r\n]+", " ", str(s or "")).strip()

# ---------- دیتابیس و مهاجرت امن ----------
db = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
db.execute("PRAGMA journal_mode=WAL;")
db.execute("PRAGMA busy_timeout=30000;")
db.execute("PRAGMA synchronous=NORMAL;")
for _db_suf in ("", "-wal", "-shm"):
    _chmod_600(DB_PATH + _db_suf)
db.row_factory = sqlite3.Row

db.executescript("""
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS plans(id INTEGER PRIMARY KEY, kind TEXT, gb INTEGER, price INTEGER, title TEXT, pos INTEGER);
CREATE TABLE IF NOT EXISTS links(username TEXT PRIMARY KEY, tg_id INTEGER, admin_id INTEGER);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY,
  tg_id INTEGER,
  kind TEXT,
  gb INTEGER,
  price INTEGER,
  username TEXT,
  password TEXT,
  admin_id INTEGER,
  base INTEGER,
  target INTEGER,
  status TEXT DEFAULT 'pending',
  created TEXT DEFAULT CURRENT_TIMESTAMP,
  paid INTEGER DEFAULT 0,
  code TEXT,
  full INTEGER,
  daily_no INTEGER,
  jalali_day TEXT,
  pending_at TEXT
);
CREATE TABLE IF NOT EXISTS users(tg_id INTEGER PRIMARY KEY, balance INTEGER DEFAULT 0, blocked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS tx(id INTEGER PRIMARY KEY, tg_id INTEGER, amount INTEGER, note TEXT,
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS warned(admin_id INTEGER PRIMARY KEY, lim INTEGER);
CREATE TABLE IF NOT EXISTS seen_starts(tg_id INTEGER PRIMARY KEY, last_ts INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS gift_claims(gift_id TEXT, tg_id INTEGER, amount INTEGER, gift_kind TEXT DEFAULT 'money',
  claimed_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(gift_id, tg_id));
CREATE TABLE IF NOT EXISTS referrals(tg_id INTEGER PRIMARY KEY, ref_code TEXT UNIQUE, invited_by INTEGER,
  bonus_earned INTEGER DEFAULT 0, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS audit_logs(id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id INTEGER, action TEXT,
  target TEXT, detail TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS codes(code TEXT PRIMARY KEY, percent INTEGER, max INTEGER);
CREATE TABLE IF NOT EXISTS gifts(
  gift_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  amount INTEGER NOT NULL,
  active INTEGER DEFAULT 1,
  created_by INTEGER,
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS payg(
  admin_id INTEGER PRIMARY KEY,
  tg_id INTEGER,
  username TEXT,
  enabled INTEGER DEFAULT 1,
  billed_gb INTEGER DEFAULT 0,
  last_limit INTEGER DEFAULT 0,
  warned_low INTEGER DEFAULT 0,
  last_warn_ts INTEGER DEFAULT 0,
  created TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS test_claims(tg_id INTEGER PRIMARY KEY, username TEXT, admin_id INTEGER,
  gb INTEGER, hours INTEGER, expires_ts INTEGER, status TEXT DEFAULT 'active',
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS panel_alerts(
  admin_id INTEGER PRIMARY KEY,
  tg_id INTEGER,
  alert_enabled INTEGER DEFAULT 1,
  threshold_gb INTEGER DEFAULT 5,
  payg_notify INTEGER DEFAULT 1,
  low_bal_notify INTEGER DEFAULT 1,
  last_warn_ts INTEGER DEFAULT 0
);
""")

# مهاجرت ستون‌های نسخه‌های قبلی (ایمن برای نصب جدید و دیتابیس قدیمی)
_order_cols = {r["name"] for r in db.execute("PRAGMA table_info(orders)").fetchall()}
for _col, _typ in (
    ("paid", "INTEGER DEFAULT 0"),
    ("code", "TEXT"),
    ("full", "INTEGER"),
    ("daily_no", "INTEGER"),
    ("jalali_day", "TEXT"),
    ("pending_at", "TEXT"),
):
    if _col not in _order_cols:
        db.execute(f"ALTER TABLE orders ADD COLUMN {_col} {_typ}")

_test_cols = {r["name"] for r in db.execute("PRAGMA table_info(test_claims)").fetchall()}
if "volume_mb" not in _test_cols:
    db.execute("ALTER TABLE test_claims ADD COLUMN volume_mb INTEGER")
if "sub_url" not in _test_cols:
    db.execute("ALTER TABLE test_claims ADD COLUMN sub_url TEXT")

_plan_cols = {r["name"] for r in db.execute("PRAGMA table_info(plans)").fetchall()}
if "pos" not in _plan_cols:
    db.execute("ALTER TABLE plans ADD COLUMN pos INTEGER")
    for _i, _r in enumerate(db.execute("SELECT id FROM plans ORDER BY gb").fetchall()):
        db.execute("UPDATE plans SET pos=? WHERE id=?", (_i, _r["id"]))

_payg_cols = {r["name"] for r in db.execute("PRAGMA table_info(payg)").fetchall()}
for _col, _typ in (
    ("daily_gb", "INTEGER DEFAULT 0"),
    ("daily_day", "TEXT"),
):
    if _col not in _payg_cols:
        db.execute(f"ALTER TABLE payg ADD COLUMN {_col} {_typ}")

db.execute("INSERT OR IGNORE INTO settings SELECT 'ppg_renew', v FROM settings WHERE k='ppg'")
db.execute("DELETE FROM settings WHERE k='ppg'")

for _k, _v in (
    ("payg_ppg", "3000"),
    ("payg_enabled", "1"),
    ("payg_user_toggle", "1"),
    ("min_gb_new", "20"),
    ("min_gb_renew", "20"),
    ("payg_warn_gb", "10"),
    ("payg_warn_amt", "30000"),
    ("payg_warn_cooldown_h", "6"),
    ("payg_step_gb", "1"),
    ("payg_threshold_gb", "2"),
    ("payg_daily_cap_gb", "0"),
    ("payg_max_err", "3"),
    ("auto_approve_enabled", "0"),
    ("auto_approve_minutes", "5"),
    ("support_contact", ""),
    ("test_enabled", "1"),
    ("test_gb", "5"),
    ("test_mb", "5120"),
    ("test_hours", "24"),
):
    db.execute("INSERT OR IGNORE INTO settings VALUES(?,?)", (_k, _v))

db.executescript("""
CREATE INDEX IF NOT EXISTS idx_orders_jalali_day ON orders(jalali_day);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_tg_id ON orders(tg_id);
CREATE INDEX IF NOT EXISTS idx_tx_tg_id ON tx(tg_id);
""")
# مهاجرت خودکار رمز پنل به حالت رمزنگاری‌شده
_old_pass_row = db.execute("SELECT v FROM settings WHERE k='pass'").fetchone()
if _old_pass_row and _old_pass_row["v"] and not str(_old_pass_row["v"]).startswith("enc:v1:"):
    _RUNTIME_SECRETS.add(str(_old_pass_row["v"]))
    db.execute("INSERT OR REPLACE INTO settings VALUES('pass', ?)", (encrypt_secret(str(_old_pass_row["v"])),))

db.commit()
for _db_suf in ("", "-wal", "-shm"):
    _chmod_600(DB_PATH + _db_suf)

lock = asyncio.Lock()


def q(sql, *a):
    with db:
        return db.execute(sql, a)


def get(k, d=""):
    r = q("SELECT v FROM settings WHERE k=?", k).fetchone()
    return r["v"] if r else d


def put(k, v):
    q("INSERT OR REPLACE INTO settings VALUES(?,?)", k, str(v))


def get_secret(k: str) -> str:
    raw = get(k, "")
    if not raw:
        return ""
    try:
        plain = decrypt_secret(raw)
    except ValueError as e:
        raise PanelError(str(e))
    if not raw.startswith("enc:v1:") and plain:
        put(k, encrypt_secret(plain))
    if plain:
        _RUNTIME_SECRETS.add(plain)
    return plain


def put_secret(k: str, plain: str):
    if plain:
        _RUNTIME_SECRETS.add(plain)
        put(k, encrypt_secret(plain))
    else:
        put(k, "")


def audit(actor_id: int, action: str, target: str = "-", detail: str = ""):
    q(
        "INSERT INTO audit_logs(actor_id, action, target, detail) VALUES(?,?,?,?)",
        actor_id,
        action,
        str(target),
        str(detail)[:500],
    )


try:
    from core.referral import generate_ref_code, calc_referral_bonus
    from core.payg_engine import compute_payg_step
    from core.analytics import format_health_report
except ImportError:
    def generate_ref_code(uid):
        return f"REF{uid}"

    def calc_referral_bonus(amount, percent=5):
        return (amount * percent) // 100

    def compute_payg_step(used_bytes, last_limit_bytes, step_gb=1, ppg=3000):
        return 0, 0

    def format_health_report(db_conn, version=BOT_VERSION):
        users_c = db_conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        orders_c = db_conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        return f"🩺 <b>{html.escape(PROJECT_NAME)} v{html.escape(version)}</b>\n👤 کاربران: <b>{users_c}</b>\n🧾 کل سفارش‌ها: <b>{orders_c}</b>"


# ---------- تاریخ شمسی و شماره‌گذاری روزانه ----------
def _g2j(gy: int, gm: int, gd: int):
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + (365 * gy)
        + ((gy2 + 3) // 4)
        - ((gy2 + 99) // 100)
        + ((gy2 + 399) // 400)
        + gd
        + g_d_m[gm - 1]
    )
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)
    return jy, jm, jd


def jalali_today_str(dt_obj=None) -> str:
    now = dt_obj or datetime.now(TEHRAN_TZ)
    jy, jm, jd = _g2j(now.year, now.month, now.day)
    return f"{jy:04d}/{jm:02d}/{jd:02d}"


def jalali_yesterday_str() -> str:
    return jalali_today_str(datetime.now(TEHRAN_TZ) - timedelta(days=1))


def format_jalali_from_utc(utc_str: str) -> str:
    if not utc_str:
        return "-"
    try:
        dt = datetime.strptime(str(utc_str)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        tehran_dt = dt.astimezone(TEHRAN_TZ)
        jy, jm, jd = _g2j(tehran_dt.year, tehran_dt.month, tehran_dt.day)
        return f"{jy:04d}/{jm:02d}/{jd:02d} {tehran_dt:%H:%M}"
    except Exception:
        return str(utc_str)[:16]


def elapsed_minutes_from_utc(utc_str: str) -> int:
    if not utc_str:
        return 0
    try:
        dt = datetime.strptime(str(utc_str)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        diff = (datetime.now(timezone.utc) - dt).total_seconds()
        return max(0, int(diff // 60))
    except Exception:
        return 0


def create_order(
    tg_id: int,
    kind: str,
    gb: int,
    price: int,
    username: str,
    admin_id=None,
    full=None,
    status: str = "receipt",
) -> int:
    """ثبت اتمیک سفارش همراه با شماره روزانه شمسی شروع از ۱۰۰."""
    price = int(price)
    gb = int(gb or 0)
    if kind == "charge":
        if not (10_000 <= price <= 500_000_000):
            raise ValueError("مبلغ شارژ خارج از بازه مجاز است.")
    else:
        if gb < 1 or price <= 0:
            raise ValueError("حجم یا مبلغ سفارش نامعتبر است.")
    jday = jalali_today_str()
    full_val = price if full is None else int(full)
    with db:
        row = db.execute(
            "SELECT COALESCE(MAX(daily_no), 99) FROM orders WHERE jalali_day=?",
            (jday,),
        ).fetchone()
        next_no = max(99, int(row[0] or 99)) + 1
        cur = db.execute(
            "INSERT INTO orders(tg_id,kind,gb,price,full,username,admin_id,status,daily_no,jalali_day) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (tg_id, kind, gb, price, full_val, username, admin_id, status, next_no, jday),
        )
        return int(cur.lastrowid)


def ord_no(o_or_id):
    if isinstance(o_or_id, int):
        row = q("SELECT daily_no, id FROM orders WHERE id=?", o_or_id).fetchone()
        if row:
            return row["daily_no"] or row["id"]
        return o_or_id
    try:
        dn = o_or_id["daily_no"]
        if dn:
            return dn
    except Exception:
        pass
    try:
        return o_or_id["id"]
    except Exception:
        return o_or_id


def kind_fa(kind: str) -> str:
    return {
        "new": "خرید پنل جدید",
        "renew": "تمدید حجم",
        "charge": "شارژ کیف پول",
    }.get(kind, kind)


def status_fa(status: str) -> str:
    return {
        "receipt": "در انتظار رسید",
        "pending": "در انتظار تأیید",
        "done": "تأیید شده",
        "failed": "نیازمند بررسی (خطا)",
        "rejected": "رد / لغو شده",
        "cancelled": "لغو شده توسط کاربر",
    }.get(status, status)


# ---------- Panel API ----------
class PanelError(Exception):
    pass


if not PANEL_VERIFY_SSL:
    logging.warning("PANEL_VERIFY_SSL=0 است؛ برای امنیت بیشتر گواهی SSL معتبر فعال کنید.")


class Panel:
    token = None
    _lock = asyncio.Lock()

    async def login(self, url, user, password):
        if not url:
            raise PanelError("آدرس پنل هنوز تنظیم نشده است.")
        async with httpx.AsyncClient(timeout=30, verify=PANEL_VERIFY_SSL, follow_redirects=False) as c:
            r = await c.post(f"{url}/api/admin/token", data={"username": user, "password": password})
        if r.status_code != 200:
            raise PanelError(f"ورود ناموفق ({r.status_code})")
        tok = r.json()["access_token"]
        _RUNTIME_SECRETS.add(tok)
        return tok

    async def call(self, method, path, **kw):
        url = get("url")
        if not url:
            raise PanelError("پنل هنوز تنظیم نشده است.")
        async with self._lock:
            for attempt in (1, 2):
                if not self.token:
                    self.token = await self.login(url, get("user"), get_secret("pass"))
                async with httpx.AsyncClient(timeout=60, verify=PANEL_VERIFY_SSL, follow_redirects=False) as c:
                    r = await c.request(
                        method,
                        url + path,
                        headers={"Authorization": f"Bearer {self.token}"},
                        **kw,
                    )
                if r.status_code == 401 and attempt == 1:
                    self.token = None
                    continue
                if r.is_error:
                    raise PanelError(f"خطای پنل {r.status_code}: {r.text[:300]}")
                return r.json() if r.content else None

    async def admins(self, **params):
        return await self.call("GET", "/api/admins", params=params)

    async def find(self, username):
        res = await self.admins(username=username, limit=100)
        return next((a for a in res["admins"] if a["username"].lower() == username.lower()), None)

    async def by_id(self, aid):
        res = await self.admins(ids=aid)
        a = next((a for a in res["admins"] if a["id"] == aid), None)
        if not a:
            raise PanelError("این ادمین در پنل پیدا نشد.")
        if (a.get("role") or {}).get("is_owner"):
            raise PanelError("حساب Owner از داخل ربات قابل تغییر نیست.")
        return a

    async def modify(self, aid, **data):
        return await self.call("PUT", f"/api/admin/by-id/{aid}", json=data)


panel = Panel()

# ---------- ابزارهای کمکی ----------
_DIGIT_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def clean_digits(text: str) -> str:
    return (
        str(text or "")
        .translate(_DIGIT_TRANS)
        .replace(",", "")
        .replace("٬", "")
        .replace("_", "")
        .replace(" ", "")
        .strip()
    )


def size(n):
    return f"{n / GB:.2f} GB" if n else "نامحدود"


def money(n):
    return f"{int(n or 0):,} تومان"


RLM = "\u200f"


def rtl(text: str) -> str:
    """تضمین راست‌چین بودن خطوط و ایزوله کردن عبارات لاتین بدون شکستن تگ‌های HTML."""
    tag_re = re.compile(r"(<[^>]+>)")
    word_re = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_./:-]{1,30})(?![A-Za-z0-9_])")
    out = []
    for ln in str(text).splitlines():
        if not ln.strip():
            out.append("")
            continue
        parts = tag_re.split(ln)
        buf = []
        for part in parts:
            if not part:
                continue
            if part.startswith("<") and part.endswith(">"):
                buf.append(part)
            else:
                buf.append(word_re.sub(lambda m: f"{RLM}{m.group(1)}{RLM}", part))
        out.append(f"{RLM}{''.join(buf)}")
    return "\n".join(out)


def new_password(username):
    sets = [string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#%^*_-"]
    while True:
        p = [secrets.choice(s) for s in sets for _ in range(4)]
        secrets.SystemRandom().shuffle(p)
        p = "".join(p)
        if username.lower() not in p.lower():
            return p


def _progress_bar(pct: int, width: int = 10) -> str:
    filled = max(0, min(width, round(pct * width / 100)))
    return "▓" * filled + "░" * (width - filled)


def info(a):
    used = a.get("used_traffic") or 0
    limit = a.get("data_limit") or 0
    pct = min(used * 100 // limit, 100) if limit else 0
    state = {
        "active": "🟢 فعال",
        "disabled": "🔴 غیرفعال",
        "limited": "🟠 حجم تمام شده",
    }.get(a.get("status", ""), a.get("status", "-"))
    lines = [
        f"📊 <b>پنل</b> <code>{html.escape(a['username'])}</code>",
        "━━━━━━━━━━━━━━",
        f"وضعیت: {state}",
        f"حجم کل: <b>{size(limit)}</b>",
        f"مصرف‌شده: <b>{used / GB:.2f} GB</b>",
    ]
    if limit:
        left = size(max(limit - used, 0)) if limit > used else "0 GB"
        lines.append(f"باقی‌مانده: <b>{left}</b>")
        lines.append(f"درصد مصرف: {_progress_bar(pct)} <b>{pct}%</b>")
    lines.append(f"تعداد کاربران: <b>{a.get('total_users', 0)}</b>")
    return "\n".join(lines)


def btn(text, data, style=None):
    return B(text, callback_data=data, style=style) if style else B(text, callback_data=data)


def plans():
    return q("SELECT * FROM plans ORDER BY pos, id").fetchall()


REASONS = [
    "تصویر رسید ارسالی ناواضح یا ناقص است؛ لطفاً رسید کامل و خوانا ارسال کنید.",
    "مبلغ واریزی با مبلغ نهایی پیش‌فاکتور مغایرت دارد.",
    "تراکنش واریزی در حساب مقصد ثبت نشده است؛ در صورت کسر وجه با پشتیبانی تماس بگیرید.",
]

BACK = M([[B("🔙 بازگشت", callback_data="back")]])


def menu(uid):
    rows = [
        ["🛒 خرید پنل نمایندگی", "➕ تمدید حجم"],
        ["📊 پنل‌های من", "🔗 اتصال پنل قبلی"],
        ["🎁 کانفیگ تست", "👛 کیف پول"],
        ["☎️ پشتیبانی"],
    ]
    if uid == OWNER:
        rows.append(["⚙️ مدیریت"])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def mine(uid):
    return q("SELECT * FROM links WHERE tg_id=?", uid).fetchall()


def link(username, tg_id, admin_id):
    q("INSERT OR REPLACE INTO links VALUES(?,?,?)", username, tg_id, admin_id)


def plan_buttons(prefix):
    return [
        [btn(f"{p['title']} | {p['gb']} گیگ | {money(p['price'])}", f"{prefix}:{p['id']}", "primary")]
        for p in plans()
    ]


MENUS = {
    "sales": [
        ("📦 پلن‌ها", "a:plans"),
        ("💵 قیمت هر گیگ", "a:ppg"),
        ("⚡ مدیریت PAYG", "a:paygctl"),
        ("🎟 کد تخفیف", "a:codes"),
        ("🎁 کانفیگ تست", "a:testcfg"),
        ("💳 متن پرداخت", "a:card"),
        ("🧾 سفارش‌های باز", "a:orders"),
        ("🤖 تأیید خودکار", "a:autoapprove"),
        ("📊 گزارش امروز", "a:dailyrep"),
        ("⏯ روشن/خاموش فروش", "a:sales"),
    ],
    "users": [
        ("👛 موجودی کاربر", "a:bal"),
        ("🚫 مسدود/آزاد", "a:block"),
        ("📢 پیام همگانی", "a:cast"),
        ("🎁 هدیه همگانی", "a:gift"),
    ],
    "admins": [
        ("👥 لیست ادمین‌ها", "a:list:0"),
        ("➕ ساخت ادمین", "a:mk"),
        ("🎭 نقش نماینده", "a:roles"),
    ],
    "set": [
        ("🔌 اتصال به پنل", "a:conn"),
        ("📏 حداقل حجم", "a:mingb"),
        ("☎️ آیدی پشتیبانی", "a:setsupport"),
        ("📝 متن پشتیبانی", "a:help"),
        ("📣 عضویت اجباری", "a:channel"),
        ("👋 متن خوش‌آمد", "a:welcome"),
        ("🧾 پاورقی فاکتور", "a:invnote"),
        ("💾 بکاپ", "a:backup"),
    ],
}


def grid(items):
    return [[btn(*x) for x in items[i:i + 2]] for i in range(0, len(items), 2)]


def admin_menu():
    return M(
        grid([
            ("🛒 فروش", "a:cat:sales"),
            ("👤 کاربران", "a:cat:users"),
            ("👥 ادمین‌ها", "a:cat:admins"),
            ("⚙️ تنظیمات", "a:cat:set"),
            ("📈 آمار", "a:stats"),
            ("🛠 مدیریت تونل (Backpack)", "bp:sys:menu"),
        ])
    )


def user_manage_kb(uid: int):
    row = q("SELECT blocked FROM users WHERE tg_id=?", uid).fetchone()
    is_blocked = bool(row and row["blocked"])
    blk_lbl = "✅ آزاد کردن" if is_blocked else "🚫 مسدود کردن"
    return M([
        [
            btn(blk_lbl, f"u_block:{uid}", "danger" if not is_blocked else "success"),
            btn("💰 تغییر موجودی", f"u_bal:{uid}", "primary"),
        ],
        [
            btn("📊 پنل‌ها و PAYG", f"u_info:{uid}"),
            btn("✉️ پیام به کاربر", f"a:reply:{uid}"),
        ],
    ])


def order_buttons(oid):
    return M([[btn("✅ تأیید", f"ok:{oid}", "success"), btn("❌ رد", f"no:{oid}", "danger")]])


def _cfg_int(key: str, default: int, min_val: int = 0) -> int:
    v = get(key, str(default))
    try:
        n = int(clean_digits(v))
        return n if n >= min_val else default
    except Exception:
        return default


def payg_ppg() -> int:
    return _cfg_int("payg_ppg", 3000, 100)


def payg_step_gb() -> int:
    return _cfg_int("payg_step_gb", 1, 1)


def payg_threshold_gb() -> int:
    return _cfg_int("payg_threshold_gb", 2, 1)


def payg_daily_cap_gb() -> int:
    return _cfg_int("payg_daily_cap_gb", 0, 0)


def min_gb(kind: str) -> int:
    return _cfg_int("min_gb_new" if kind == "new" else "min_gb_renew", 20, 1)


# ---------- کانفیگ تست ----------
def test_cfg():
    mb = _cfg_int("test_mb", 0, 0) or _cfg_int("test_gb", 5, 1) * 1024
    return {
        "enabled": get("test_enabled", "1") == "1",
        "mb": mb,
        "gb": mb / 1024,
        "hours": _cfg_int("test_hours", 24, 1),
    }


def fmt_volume_mb(mb: int) -> str:
    if mb >= 1024 and mb % 1024 == 0:
        return f"{mb // 1024} گیگ"
    if mb > 1024:
        return f"{mb / 1024:.2f} گیگ ({mb} مگ)"
    return f"{mb} مگ"


def parse_volume_mb(text: str) -> int:
    t = clean_digits(text).strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(مگابایت|مگ|mb|m|گیگابایت|گیگ|gb|g)?", t)
    if not m:
        raise ValueError("حجم را مثل 500مگ یا 5گیگ بفرستید.")
    val = float(m[1])
    unit = m[2] or "gb"
    mb = int(round(val if unit in ("مگابایت", "مگ", "mb", "m") else val * 1024))
    if not 1 <= mb <= 1024 * 1024:
        raise ValueError("حجم باید بین 1 مگ تا 1024 گیگ باشد.")
    return mb


def test_claim_row(uid: int):
    return q("SELECT * FROM test_claims WHERE tg_id=?", uid).fetchone()


def _test_left_text(expires_ts: int) -> str:
    left = int(expires_ts) - int(time.time())
    if left <= 0:
        return "منقضی شده"
    h, m = divmod(left // 60, 60)
    return f"{h} ساعت و {m} دقیقه" if h else f"{m} دقیقه"


def render_test_menu(uid: int):
    cfg = test_cfg()
    row = test_claim_row(uid)
    lines = [
        "🎁 <b>کانفیگ تست رایگان</b>",
        "━━━━━━━━━━━━━━",
        f"📦 حجم تست: <b>{fmt_volume_mb(cfg['mb'])}</b>",
        f"⏱ مدت تست: <b>{cfg['hours']} ساعت</b>",
        "👤 هر کاربر فقط <b>یک بار</b> می‌تواند تست بگیرد.",
    ]
    rows = []
    if not cfg["enabled"]:
        lines.append("\n⏸ دریافت کانفیگ تست موقتاً غیرفعال است.")
    elif row and row["status"] == "active" and int(row["expires_ts"]) > int(time.time()):
        lines.append(
            f"\n✅ تست شما فعال است.\n👤 یوزرنیم: <code>{html.escape(row['username'])}</code>"
            f"\n⏳ زمان باقی‌مانده: <b>{_test_left_text(row['expires_ts'])}</b>"
        )
        rows.append([btn("🔗 مشاهده لینک‌های تست", "test:links", "primary")])
    elif row:
        lines.append("\nℹ️ شما قبلاً کانفیگ تست دریافت کرده‌اید.")
    else:
        rows.append([btn("🎁 دریافت کانفیگ تست", "test:claim", "success")])
    rows.append([btn("🔙 بازگشت به منو", "home")])
    return "\n".join(lines), M(rows)


async def fetch_test_links(sub_url: str):
    """لینک‌های تکی کانفیگ را از اشتراک می‌خواند تا جدا از ساب هم قابل کپی باشند."""
    try:
        async with httpx.AsyncClient(timeout=20, verify=PANEL_VERIFY_SSL) as cl:
            r = await cl.get(sub_url)
            r.raise_for_status()
            text = r.text.strip()
        if "://" not in text:
            padded = text + "=" * (-len(text) % 4)
            text = base64.b64decode(padded).decode("utf-8", "ignore")
        return [ln.strip() for ln in text.splitlines() if "://" in ln]
    except Exception as e:
        logging.warning("fetch test links failed: %s", e)
        return []


def test_links_text(username: str, sub_url: str, links, cfg) -> str:
    from urllib.parse import unquote
    lines = [
        "🎉 <b>کانفیگ تست شما آماده است</b>",
        "━━━━━━━━━━━━━━",
        f"👤 یوزرنیم: <code>{html.escape(username)}</code>",
        f"📦 حجم: <b>{fmt_volume_mb(cfg['mb'])}</b> | ⏱ مدت: <b>{cfg['hours']} ساعت</b>",
        "",
        "🔗 <b>لینک اشتراک</b> (روی لینک بزنید تا کپی شود):",
        f"<code>{html.escape(sub_url)}</code>",
    ]
    if links:
        lines.append("")
        lines.append("📋 <b>لینک‌های تکی</b> (اگه اشتراک کار نکرد، این‌ها رو جدا کپی کنید):")
        for ln in links:
            name = unquote(ln.rsplit("#", 1)[1]) if "#" in ln else ""
            if name:
                lines.append(f"• {html.escape(name)}")
            lines.append(f"<code>{html.escape(ln)}</code>")
        lines.append("")
        lines.append("📦 <b>همه لینک‌ها با هم</b> (یه ضربه = کپی همه):")
        lines.append("<code>" + "\n".join(html.escape(ln) for ln in links) + "</code>")
    lines.append("━━━━━━━━━━━━━━")
    lines.append("🔐 این لینک‌ها را نزد خود نگه دارید و به کسی ندهید.")
    return "\n".join(lines)


def test_links_kb(sub_url: str, links, tail_rows=None):
    """دکمه شیشه‌ای کپی برای اشتراک و هر لینک تکی (محدودیت تلگرام: ۲۵۶ کاراکتر)."""
    from urllib.parse import unquote
    rows = []
    if sub_url and len(sub_url) <= 256:
        rows.append([B("📋 کپی لینک اشتراک", copy_text=CopyTextButton(sub_url))])
    for ln in links or []:
        if len(ln) > 256:
            continue
        name = unquote(ln.rsplit("#", 1)[1]) if "#" in ln else "کانفیگ"
        rows.append([B(f"📋 کپی {name}"[:60], copy_text=CopyTextButton(ln))])
    rows.extend(tail_rows or [])
    return M(rows)


def render_test_admin():
    cfg = test_cfg()
    total = q("SELECT COUNT(*) FROM test_claims").fetchone()[0]
    active = q(
        "SELECT COUNT(*) FROM test_claims WHERE status='active' AND expires_ts>?",
        int(time.time()),
    ).fetchone()[0]
    txt = (
        "🎁 <b>تنظیمات کانفیگ تست</b>\n━━━━━━━━━━━━━━\n"
        f"وضعیت: <b>{'🟢 روشن' if cfg['enabled'] else '🔴 خاموش'}</b>\n"
        f"📦 حجم هر تست: <b>{fmt_volume_mb(cfg['mb'])}</b>\n"
        f"⏱ مدت هر تست: <b>{cfg['hours']} ساعت</b>\n"
        f"👥 تست‌های داده‌شده: <b>{total}</b> | فعال: <b>{active}</b>\n\n"
        "👇 با دکمه‌ها تنظیم کنید:"
    )
    gb_row = [btn(fmt_volume_mb(v), f"a:test_gb:{v}", "success" if v == cfg["mb"] else None) for v in (100, 500, 1024, 5120, 10240, 20480)]
    hr_row = [btn(f"{v} ساعت", f"a:test_hours:{v}", "success" if v == cfg["hours"] else None) for v in (1, 6, 12, 24, 72, 168)]
    kb = M([
        [btn("⏯ روشن/خاموش تست", "a:test_toggle", "primary")],
        gb_row[:3], gb_row[3:],
        [btn("✏️ حجم دلخواه (مگ/گیگ)", "a:test_custom_gb")],
        hr_row[:3], hr_row[3:],
        [btn("✏️ زمان دلخواه (ساعت)", "a:test_custom_hours")],
        [btn("👥 انتخاب گروه تست", "a:test_group")],
        [btn("♻️ ریست تست همه کاربران", "a:test_reset", "danger")],
        [btn("🔙 بازگشت", "a:cat:sales")],
    ])
    return txt, kb


async def test_watch(app):
    """پس از پایان مدت تست، پنل تست را غیرفعال می‌کند."""
    while True:
        try:
            rows = q(
                "SELECT * FROM test_claims WHERE status='active' AND expires_ts<=?",
                int(time.time()),
            ).fetchall()
            for r in rows:
                try:
                    await panel.modify(r["admin_id"], status="disabled")
                except PanelError as e:
                    logging.warning("test expire disable failed for %s: %s", r["username"], e)
                    continue
                q("UPDATE test_claims SET status='expired' WHERE tg_id=?", r["tg_id"])
                try:
                    await app.bot.send_message(
                        r["tg_id"],
                        "⏰ مدت کانفیگ تست شما تمام شد و پنل تست غیرفعال شد.\n"
                        "برای ادامه، از «🛒 خرید پنل نمایندگی» پنل اصلی بگیرید. 🌹",
                        reply_markup=menu(r["tg_id"]),
                    )
                except TelegramError:
                    pass
        except Exception:
            logging.exception("test_watch failed")
        await asyncio.sleep(60)



def approx_payg_gb(bal: int) -> int:
    ppg = payg_ppg()
    return max(0, bal // ppg) if ppg > 0 else 0


def payg_row(admin_id: int):
    return q("SELECT * FROM payg WHERE admin_id=?", admin_id).fetchone()


def alert_cfg(admin_id: int, tg_id: int):
    r = q("SELECT * FROM panel_alerts WHERE admin_id=?", admin_id).fetchone()
    if not r:
        q("INSERT OR IGNORE INTO panel_alerts(admin_id, tg_id) VALUES(?,?)", admin_id, tg_id)
        r = q("SELECT * FROM panel_alerts WHERE admin_id=?", admin_id).fetchone()
    return r


def render_user_alert_menu(aid: int, uid: int, uname: str):
    c = alert_cfg(aid, uid)
    st_a = "🟢 روشن" if c["alert_enabled"] else "🔴 خاموش"
    st_p = "🟢 روشن" if c["payg_notify"] else "🔴 خاموش"
    st_b = "🟢 روشن" if c["low_bal_notify"] else "🔴 خاموش"
    thr = int(c["threshold_gb"] or 5)
    txt = (
        f"🔔 <b>تنظیمات هشدار پنل</b> <code>{html.escape(uname)}</code>\n"
        f"━━━━━━━━━━━━━━\n"
        f"• هشدار اتمام حجم: <b>{st_a}</b>\n"
        f"• آستانهٔ حجم باقی‌مانده: <b>{thr} GB</b>\n"
        f"• اعلان تمدید خودکار PAYG: <b>{st_p}</b>\n"
        f"• هشدار کمبود موجودی: <b>{st_b}</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"👇 از دکمه‌های شیشه‌ای زیر تنظیم کنید:"
    )
    kb = M([
        [btn(f"🔔 هشدار حجم: {st_a}", f"uatog:{aid}:alert")],
        [
            btn("2 GB", f"uathr:{aid}:2"),
            btn("5 GB", f"uathr:{aid}:5"),
            btn("10 GB", f"uathr:{aid}:10"),
            btn("20 GB", f"uathr:{aid}:20"),
        ],
        [btn("✏️ آستانه دلخواه (GB)", f"uathrc:{aid}", "primary")],
        [btn(f"⚡ اعلان PAYG: {st_p}", f"uatog:{aid}:payg")],
        [btn(f"👛 هشدار موجودی: {st_b}", f"uatog:{aid}:bal")],
        [btn("🔙 بازگشت به پنل", f"my:{aid}")],
    ])
    return txt, kb


def balance(uid):
    r = q("SELECT balance FROM users WHERE tg_id=?", uid).fetchone()
    return r["balance"] if r else 0


def move(uid, amount, note):
    """تغییر موجودی همراه ثبت تراکنش (داخل تراکنش جاری)."""
    db.execute("INSERT OR IGNORE INTO users(tg_id) VALUES(?)", (uid,))
    db.execute("UPDATE users SET balance=balance+? WHERE tg_id=?", (amount, uid))
    db.execute("INSERT INTO tx(tg_id,amount,note) VALUES(?,?,?)", (uid, amount, note))


# ---------- پشتیبانی مستقیم ----------
def get_support_contact() -> str:
    val = (get("support_contact", "") or "").strip().lstrip("@")
    return val or str(OWNER)


def support_link_kb(is_owner: bool = False):
    contact = get_support_contact()
    url = f"tg://user?id={contact}" if contact.isdigit() else f"https://t.me/{contact}"
    rows = [[B("💬 ارتباط مستقیم با پشتیبانی", url=url)]]
    if is_owner:
        rows.append([B("⚙️ تنظیم آیدی پشتیبانی", callback_data="a:setsupport")])
    rows.append([B("🔙 بازگشت به منو", callback_data="home")])
    return M(rows)


async def send_direct_support_ui(send_fn, uid: int, d=None):
    if d is not None:
        d.clear()
    contact = get_support_contact()
    is_owner = uid == OWNER
    label = f"آیدی عددی: <code>{contact}</code>" if contact.isdigit() else f"@{html.escape(contact)}"
    custom = (get("help", "") or "").strip()
    body = (
        html.escape(custom) + "\n\n"
        if custom
        else "برای گفت‌وگوی مستقیم با ادمین روی دکمه شیشه‌ای زیر بزنید:\n"
    )
    txt = f"☎️ <b>ارتباط مستقیم با پشتیبانی</b>\n━━━━━━━━━━━━━━\n{body}{label}"
    return await send_fn(txt, reply_markup=support_link_kb(is_owner), parse_mode="HTML")


async def setsupport_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not u.effective_user or u.effective_user.id != OWNER:
        return
    if not c.args:
        cur = get_support_contact()
        await u.effective_message.reply_text(
            f"آیدی فعلی پشتیبانی: <code>{html.escape(cur)}</code>\n"
            "تغییر: <code>/setsupport 123456789</code> یا <code>/setsupport YourUsername</code>",
            parse_mode="HTML",
        )
        return
    raw = c.args[0].strip().lstrip("@")
    if not (raw.isdigit() or re.fullmatch(r"[A-Za-z0-9_]{5,32}", raw)):
        await u.effective_message.reply_text("❌ آیدی عددی یا یوزرنیم معتبر وارد کنید.")
        return
    put("support_contact", raw)
    await u.effective_message.reply_text(
        f"✅ آیدی پشتیبانی روی <code>{html.escape(raw)}</code> ذخیره شد.",
        parse_mode="HTML",
    )


# ---------- گزارش روزانه و تأیید/لغو خودکار ----------
def auto_approve_text() -> str:
    en = get("auto_approve_enabled", "0") == "1"
    mins = max(0, min(AUTO_REJECT_MINUTES - 1, _cfg_int("auto_approve_minutes", 5, 0)))
    st = "🟢 روشن" if en else "🔴 خاموش"
    tm = "آنی (۰ دقیقه)" if mins == 0 else f"{mins} دقیقه"
    return (
        "🤖 <b>مدیریت تأیید خودکار سفارش‌ها</b>\n"
        "━━━━━━━━━━━━━━\n"
        f"وضعیت فعلی: <b>{st}</b>\n"
        f"زمان تأیید خودکار پس از ارسال رسید: <b>{tm}</b>\n"
        f"⏰ لغو خودکار سفارش‌های معطل: <b>{AUTO_REJECT_MINUTES} دقیقه</b>\n\n"
        "<i>در صورت روشن بودن، سفارش‌های در انتظار تأیید پس از زمان تنظیم‌شده خودکار انجام و نتیجه با شماره سفارش برای کاربر ارسال می‌شود.</i>"
    )


def auto_approve_kb():
    en = get("auto_approve_enabled", "0") == "1"
    toggle_lbl = "🔴 خاموش کردن تأیید خودکار" if en else "🟢 روشن کردن تأیید خودکار"
    return M([
        [btn(toggle_lbl, "a:aa_toggle", "danger" if en else "success")],
        [btn("۰ دقیقه (آنی)", "a:aa_set:0"), btn("۱ دقیقه", "a:aa_set:1"), btn("۳ دقیقه", "a:aa_set:3")],
        [btn("۵ دقیقه", "a:aa_set:5"), btn("۱۰ دقیقه", "a:aa_set:10"), btn("✏️ زمان دلخواه", "a:aa_custom")],
        [btn("🔙 بازگشت", "a:cat:sales")],
    ])


def build_daily_report(jday: str = None) -> str:
    day = jday or jalali_today_str()
    rows = q("SELECT kind, status, price FROM orders WHERE jalali_day=?", day).fetchall()
    done_c = done_s = sales_done_c = sales_done_s = charge_done_s = 0
    pend_c = pend_s = rcpt_c = rcpt_s = fail_c = fail_s = rej_c = rej_s = 0
    for r in rows:
        st, pr, kd = r["status"], int(r["price"] or 0), r["kind"]
        if st == "done":
            done_c += 1
            done_s += pr
            if kd == "charge":
                charge_done_s += pr
            else:
                sales_done_c += 1
                sales_done_s += pr
        elif st == "pending":
            pend_c += 1
            pend_s += pr
        elif st == "receipt":
            rcpt_c += 1
            rcpt_s += pr
        elif st == "failed":
            fail_c += 1
            fail_s += pr
        else:
            rej_c += 1
            rej_s += pr
    tot_c = len(rows)
    tot_s = done_s + pend_s + rcpt_s + fail_s + rej_s
    lines = [
        f"📊 <b>گزارش فاکتورهای روز {day}</b>",
        "━━━━━━━━━━━━━━",
        f"✅ تأیید شده: <b>{done_c}</b> فاکتور | <b>{money(done_s)}</b>",
        f"   └ فروش پنل/تمدید: {sales_done_c} ({money(sales_done_s)}) | شارژ کیف پول: {money(charge_done_s)}",
        f"⏳ در انتظار تأیید: <b>{pend_c}</b> فاکتور | <b>{money(pend_s)}</b>",
        f"🧾 در انتظار ارسال رسید: <b>{rcpt_c}</b> فاکتور | <b>{money(rcpt_s)}</b>",
    ]
    if fail_c:
        lines.append(f"⚠️ نیازمند بررسی (خطا): <b>{fail_c}</b> فاکتور | <b>{money(fail_s)}</b>")
    lines += [
        f"❌ رد / لغو شده: <b>{rej_c}</b> فاکتور | <b>{money(rej_s)}</b>",
        "━━━━━━━━━━━━━━",
        f"🧾 جمع کل فاکتورهای ثبت‌شده: <b>{tot_c}</b> فاکتور | <b>{money(tot_s)}</b>",
    ]
    return "\n".join(lines)


def render_wallet_view(uid: int, filt: str = "all", page: int = 0):
    bal = balance(uid)
    est_gb = approx_payg_gb(bal)
    ppg = payg_ppg()
    open_orders = q(
        "SELECT COUNT(*) FROM orders WHERE tg_id=? AND status IN ('receipt','pending','failed')",
        uid,
    ).fetchone()[0]
    active_payg = q("SELECT COUNT(*) FROM payg WHERE tg_id=? AND enabled=1", uid).fetchone()[0]

    total_rows = q("SELECT COUNT(*) FROM tx WHERE tg_id=?", uid).fetchone()[0]
    page_size = 6
    total_pages = max(1, (total_rows + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))
    rows = q(
        "SELECT * FROM tx WHERE tg_id=? ORDER BY id DESC LIMIT ? OFFSET ?",
        uid,
        page_size,
        page * page_size,
    ).fetchall()
    if rows:
        hist = "\n".join(
            f"{'🟢' if r['amount'] > 0 else '🔴'} <code>{format_jalali_from_utc(r['created'])[:10]}</code> | "
            f"<b>{r['amount']:+,}</b> | {html.escape(r['note'])}"
            for r in rows
        )
    else:
        hist = "<i>تراکنشی ثبت نشده است.</i>"

    msg = (
        f"👛 <b>کیف پول من</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"💰 موجودی فعلی: <b>{money(bal)}</b>\n"
        f"⚡ برآورد PAYG: <b>~{est_gb} GB</b> (نرخ {money(ppg)}/GB)\n"
        f"🧾 سفارش‌های باز: <b>{open_orders}</b> | ⚡ PAYG فعال: <b>{active_payg}</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"📜 <b>تراکنش‌ها (صفحه {page + 1}/{total_pages})</b>:\n{hist}"
    )
    kb_rows = [
        [
            btn("➕ 300 هزار", "qchg:300000", "success"),
            btn("➕ 600 هزار", "qchg:600000", "success"),
            btn("➕ 1 میلیون", "qchg:1000000", "success"),
        ],
        [btn("✏️ مبلغ دلخواه", "chg", "primary")],
        [btn("🧾 فاکتورهای باز", "my_orders")],
    ]
    nav = []
    if page > 0:
        nav.append(btn("⬅️ قبلی", f"wtx:all:{page - 1}"))
    if page + 1 < total_pages:
        nav.append(btn("بعدی ➡️", f"wtx:all:{page + 1}"))
    if nav:
        kb_rows.append(nav)
    return msg, M(kb_rows)


def render_payg_admin():
    rows = q("SELECT * FROM payg ORDER BY enabled DESC, admin_id DESC LIMIT 15").fetchall()
    g_on = get("payg_enabled", "1") == "1"
    u_on = get("payg_user_toggle", "1") == "1"
    step_g = payg_step_gb()
    thr_g = payg_threshold_gb()
    cap_g = payg_daily_cap_gb()
    cap_txt = f"{cap_g} GB/روز" if cap_g > 0 else "نامحدود"
    lines = [
        "⚡ <b>مدیریت PAYG</b>",
        "━━━━━━━━━━━━━━",
        f"وضعیت سراسری: <b>{'🟢 روشن' if g_on else '🔴 خاموش'}</b>",
        f"اجازه تغییر به کاربر: <b>{'🟢 آزاد' if u_on else '🔒 قفل'}</b>",
        f"نرخ هر گیگ: <b>{money(payg_ppg())}</b>",
        f"پله شارژ: <b>{step_g} GB</b> | آستانه: <b>{thr_g} GB</b> | سقف روزانه: <b>{cap_txt}</b>",
    ]
    kb = [
        [btn("⏯ سراسری روشن/خاموش", "a:payg_g_toggle"), btn("🔐 قفل/آزاد کاربر", "a:payg_u_toggle")],
        [btn("💵 نرخ هر گیگ", "a:payg_rate"), btn(f"📦 پله ({step_g} GB)", "a:payg_step")],
        [btn(f"🎯 آستانه ({thr_g} GB)", "a:payg_thr"), btn(f"🛡 سقف روزانه ({cap_g or '∞'})", "a:payg_cap")],
    ]
    for r in rows:
        st = "🟢" if r["enabled"] else "⏸"
        lines.append(f"• <code>{html.escape(r['username'])}</code> ({r['tg_id']}) — {st} | کل: {r['billed_gb']} GB")
        kb.append([btn(f"{st} {r['username']} (تغییر وضعیت)", f"a:payg_flip:{r['admin_id']}")])
    kb.append([btn("🔙 بازگشت", "a:cat:sales")])
    return "\n".join(lines), M(kb)


async def gate(u: Update, c: ContextTypes.DEFAULT_TYPE):
    """ثبت کاربر، مسدودی و عضویت اجباری."""
    user, chat = u.effective_user, u.effective_chat
    if not user or not chat or chat.type != "private":
        return
    q("INSERT OR IGNORE INTO users(tg_id) VALUES(?)", user.id)
    if user.id == OWNER:
        return
    if q("SELECT blocked FROM users WHERE tg_id=?", user.id).fetchone()["blocked"]:
        raise ApplicationHandlerStop
    channel = get("channel")
    if channel:
        try:
            member = await c.bot.get_chat_member(channel, user.id)
            joined = member.status not in ("left", "kicked")
        except TelegramError:
            logging.warning("channel check failed; is the bot an admin of %s?", channel)
            joined = True
        if not joined:
            await c.bot.send_message(user.id, f"ابتدا عضو {channel} شوید، سپس /start را بزنید.")
            raise ApplicationHandlerStop


async def _watch_check_one(app, link_row) -> str:
    """بررسی آستانه حجم باقی‌مانده یک پنل بر اساس تنظیمات کاربر."""
    aid = link_row["admin_id"]
    uid = link_row["tg_id"]
    a = await panel.by_id(aid)
    lim = int(a.get("data_limit") or 0)
    if lim <= 0:
        return "unlimited"
    c = alert_cfg(aid, uid)
    if not c["alert_enabled"]:
        return "alert_off"
    thr_gb = max(1, int(c["threshold_gb"] or 5))
    thr_bytes = thr_gb * GB
    remaining = max(0, lim - int(a.get("used_traffic") or 0))
    if remaining > thr_bytes:
        q("DELETE FROM warned WHERE admin_id=?", aid)
        return "ok"
    if q("SELECT 1 FROM warned WHERE admin_id=? AND lim=?", aid, lim).fetchone():
        return "already_warned"
    kb = M([
        [btn("➕ تمدید فوری", f"renew:{aid}", "success"), btn("🔔 تغییر آستانه", f"ualert:{aid}")],
    ])
    await app.bot.send_message(
        uid,
        f"⚠️ <b>هشدار حجم پنل</b> <code>{html.escape(a['username'])}</code>\n"
        f"حجم باقی‌مانده به زیر <b>{thr_gb} GB</b> رسید.\n\n{info(a)}",
        reply_markup=kb,
        parse_mode="HTML",
    )
    q("INSERT OR REPLACE INTO warned VALUES(?,?)", aid, lim)
    return "warned"


async def watch(app):
    """هشدار کمبود حجم بر اساس آستانه تنظیم‌شده توسط کاربر (هر ۱۰ دقیقه)."""
    while True:
        try:
            await asyncio.sleep(600)
        except asyncio.CancelledError:
            break
        for x in q("SELECT * FROM links").fetchall():
            try:
                await _watch_check_one(app, x)
            except Exception as e:
                logging.warning("watch %s: %s", x["username"], e)


async def approve_order_auto(app, oid: int) -> bool:
    async with lock:
        o = q("SELECT * FROM orders WHERE id=?", oid).fetchone()
        if not o or o["status"] != "pending":
            return False
        if o["kind"] == "charge":
            with db:
                move(o["tg_id"], o["price"], f"شارژ #{ord_no(o)}")
                db.execute("UPDATE orders SET status='done' WHERE id=?", (o["id"],))
            msg = (
                f"✅ <b>سفارش #{ord_no(o)} تأیید شد.</b>\n\n"
                f"کیف پول شما شارژ شد.\n"
                f"💰 مبلغ: <b>{money(o['price'])}</b>\n"
                f"👛 موجودی فعلی: <b>{money(balance(o['tg_id']))}</b>"
            )
        else:
            try:
                body = await apply(o)
                msg = f"✅ <b>سفارش #{ord_no(o)} تأیید شد.</b>\n\n{body}"
            except Exception as e:
                q("UPDATE orders SET status='failed' WHERE id=?", o["id"])
                err_txt = f"⚠️ تأیید خودکار سفارش #{ord_no(o)} خطا داد: {e}"
                try:
                    await app.bot.send_message(OWNER, err_txt, reply_markup=order_buttons(o["id"]))
                except TelegramError:
                    pass
                await log_event(app, "alerts", html.escape(err_txt), reply_markup=order_buttons(o["id"]))
                return False
            q("UPDATE orders SET status='done' WHERE id=?", o["id"])
    try:
        await app.bot.send_message(o["tg_id"], msg, parse_mode="HTML")
    except TelegramError:
        pass
    q("UPDATE orders SET password=NULL WHERE id=?", o["id"])
    txt_log = (
        f"🤖✅ سفارش <b>#{ord_no(o)}</b> ({kind_fa(o['kind'])}) برای کاربر "
        f"<code>{o['tg_id']}</code> به‌صورت خودکار تأیید شد. مبلغ: <b>{money(o['price'])}</b>"
    )
    await log_event(app, "orders", txt_log)
    try:
        await app.bot.send_message(OWNER, txt_log, parse_mode="HTML")
    except TelegramError:
        pass
    return True


async def reject_order_auto(app, oid: int, reason: str) -> bool:
    async with lock:
        o = q("SELECT * FROM orders WHERE id=?", oid).fetchone()
        if not o or o["status"] not in ("pending", "receipt"):
            return False
        with db:
            db.execute("UPDATE orders SET status='rejected' WHERE id=?", (oid,))
            if o["paid"]:
                move(o["tg_id"], o["price"], f"برگشت سفارش #{ord_no(o)}")
    try:
        await app.bot.send_message(
            o["tg_id"],
            f"❌ <b>سفارش #{ord_no(o)} به‌صورت خودکار لغو شد.</b>\n"
            f"دلیل: {html.escape(reason)}\n"
            "در صورت نیاز می‌توانید دوباره ثبت سفارش کنید.",
            parse_mode="HTML",
        )
    except TelegramError:
        pass
    log_txt = (
        f"⏰ سفارش <b>#{ord_no(o)}</b> ({kind_fa(o['kind'])}) — کاربر <code>{o['tg_id']}</code> — "
        f"به دلیل گذشت بیش از {AUTO_REJECT_MINUTES} دقیقه به‌صورت خودکار لغو شد."
    )
    await log_event(app, "orders", log_txt)
    try:
        await app.bot.send_message(OWNER, log_txt, parse_mode="HTML")
    except TelegramError:
        pass
    return True


async def orders_background_loop(app):
    if not get("last_daily_report_day", ""):
        put("last_daily_report_day", jalali_today_str())
    while True:
        try:
            # 1) گزارش خودکار روزانه هنگام تغییر روز ایران (۰۰:۰۰ تهران)
            today = jalali_today_str()
            last_day = get("last_daily_report_day", "")
            if last_day and last_day != today:
                rep = build_daily_report(last_day)
                try:
                    await app.bot.send_message(OWNER, rep, parse_mode="HTML")
                except TelegramError:
                    pass
                await log_event(app, "orders", rep)
                put("last_daily_report_day", today)

            # 2) تأیید خودکار سفارش‌های pending در صورت روشن بودن
            if get("auto_approve_enabled", "0") == "1":
                aa_min = max(0, min(AUTO_REJECT_MINUTES - 1, _cfg_int("auto_approve_minutes", 5, 0)))
                rows_aa = q(
                    "SELECT id FROM orders WHERE status='pending' "
                    "AND (julianday('now') - julianday(COALESCE(pending_at, created))) * 1440.0 >= ?",
                    aa_min,
                ).fetchall()
                for r in rows_aa:
                    await approve_order_auto(app, r["id"])

            # 3) رد و لغو خودکار سفارش‌های معطل بالای ۳۰ دقیقه
            rows_exp = q(
                "SELECT id FROM orders WHERE status IN ('receipt', 'pending') "
                "AND (julianday('now') - julianday(COALESCE(pending_at, created))) * 1440.0 >= ?",
                float(AUTO_REJECT_MINUTES),
            ).fetchall()
            for r in rows_exp:
                await reject_order_auto(app, r["id"], f"گذشت بیش از {AUTO_REJECT_MINUTES} دقیقه در حالت انتظار")
        except asyncio.CancelledError:
            break
        except Exception:
            logging.exception("orders_background_loop error")
        try:
            await asyncio.sleep(20)
        except asyncio.CancelledError:
            break



async def _payg_process_one(app, aid: int, now_ts: int) -> str:
    """پردازش امن یک پنل PAYG (قابل تست و ایزوله)."""
    r = payg_row(aid)
    if not r or not r["enabled"]:
        return "disabled"

    uid = r["tg_id"]
    uname = r["username"]
    step_gb = payg_step_gb()
    thr_bytes = payg_threshold_gb() * GB
    cap_gb = payg_daily_cap_gb()
    ppg = payg_ppg()
    cost = step_gb * ppg
    warn_amt = _cfg_int("payg_warn_amt", 30000, 0)
    cooldown_s = _cfg_int("payg_warn_cooldown_h", 6, 1) * 3600
    max_err = max(1, _cfg_int("payg_max_err", 3, 1))
    today = jalali_today_str()

    # بررسی اولیه بدون قفل برای کاهش زمان نگه داشتن lock
    try:
        a = await panel.by_id(aid)
    except PanelError as e:
        logging.warning("payg_watch by_id %s (%s): %s", uname, aid, e)
        return "api_err"

    if a.get("status") == "disabled":
        return "panel_disabled"

    lim = int(a.get("data_limit") or 0)
    used = int(a.get("used_traffic") or 0)
    if lim <= 0:
        return "unlimited"

    remaining = max(0, lim - used)
    if int(r["last_limit"] or 0) != lim:
        q("UPDATE payg SET last_limit=? WHERE admin_id=?", lim, aid)

    if remaining > thr_bytes:
        if r["warned_low"]:
            q("UPDATE payg SET warned_low=0 WHERE admin_id=?", aid)
        return "ok_headroom"

    # ورود به بخش بحرانی با بررسی مجدد برای جلوگیری از Race Condition و کسر تکراری
    async with lock:
        r = payg_row(aid)
        if not r or not r["enabled"]:
            return "disabled"

        # بررسی سقف مصرف روزانه اختیاری
        daily_gb = int(r["daily_gb"] or 0) if (r["daily_day"] == today) else 0
        if cap_gb > 0 and (daily_gb + step_gb) > cap_gb:
            if (now_ts - int(r["last_warn_ts"] or 0)) >= cooldown_s:
                q("UPDATE payg SET warned_low=1, last_warn_ts=? WHERE admin_id=?", now_ts, aid)
                cap_msg = (
                    f"🛡 <b>سقف روزانه PAYG تکمیل شد</b>\n"
                    f"پنل: <code>{html.escape(uname)}</code>\n"
                    f"مصرف امروز PAYG: <b>{daily_gb} / {cap_gb} GB</b>\n"
                    f"تا شروع روز جدید، تمدید خودکار متوقف است."
                )
                try:
                    await app.bot.send_message(uid, cap_msg, parse_mode="HTML")
                except TelegramError:
                    pass
                await log_event(app, "payg", cap_msg)
            return "daily_cap"

        ac = alert_cfg(aid, uid)
        cur_bal = balance(uid)
        if cur_bal < cost:
            if (now_ts - int(r["last_warn_ts"] or 0)) >= cooldown_s:
                q("UPDATE payg SET warned_low=1, last_warn_ts=? WHERE admin_id=?", now_ts, aid)
                if ac["low_bal_notify"]:
                    kb_low = M([[btn("👛 شارژ کیف پول", "chg", "success"), btn("🔔 تنظیم هشدار", f"ualert:{aid}")]])
                    try:
                        await app.bot.send_message(
                            uid,
                            f"⚠️ <b>هشدار موجودی PAYG</b>\n"
                            f"پنل: <code>{html.escape(uname)}</code>\n"
                            f"حجم باقی‌مانده: <b>{remaining / GB:.2f} GB</b>\n"
                            f"موجودی کیف پول: <b>{money(cur_bal)}</b>\n"
                            f"برای تمدید خودکار ({step_gb} GB)، حداقل <b>{money(cost)}</b> نیاز است. لطفاً کیف پول خود را شارژ کنید.",
                            reply_markup=kb_low,
                            parse_mode="HTML",
                        )
                    except TelegramError:
                        pass
                await log_event(
                    app,
                    "payg",
                    f"⚠️ کمبود موجودی PAYG برای <code>{html.escape(uname)}</code> (کاربر <code>{uid}</code>) | باقی‌مانده: {remaining / GB:.2f} GB | موجودی: {money(cur_bal)}",
                )
            return "low_balance"

        # خواندن مجدد از پنل زیر lock تا از overwrite شدن تمدید دستی جلوگیری شود
        try:
            a_fresh = await panel.by_id(aid)
        except PanelError as e:
            logging.warning("payg_watch fresh by_id %s: %s", uname, e)
            return "api_err"

        if a_fresh.get("status") == "disabled":
            return "panel_disabled"

        fresh_lim = int(a_fresh.get("data_limit") or 0)
        fresh_used = int(a_fresh.get("used_traffic") or 0)
        if fresh_lim <= 0 or max(0, fresh_lim - fresh_used) > thr_bytes:
            return "ok_headroom"

        new_lim = fresh_lim + step_gb * GB
        err_map = app.bot_data.setdefault("payg_errs", {})
        try:
            await panel.modify(aid, data_limit=new_lim)
        except Exception as e:
            errs = int(err_map.get(aid, 0)) + 1
            err_map[aid] = errs
            logging.error("payg_watch modify %s failed (%s/%s): %s", uname, errs, max_err, e)
            if errs >= max_err:
                q("UPDATE payg SET enabled=0 WHERE admin_id=?", aid)
                err_map[aid] = 0
                pause_msg = (
                    f"⏸ <b>PAYG برای پنل <code>{html.escape(uname)}</code> موقتاً خاموش شد</b>\n"
                    f"دلیل: {errs} خطای پیاپی در ارتباط با پنل."
                )
                try:
                    await app.bot.send_message(uid, pause_msg, parse_mode="HTML")
                except TelegramError:
                    pass
                await log_event(app, "alerts", pause_msg)
            else:
                await log_event(
                    app,
                    "alerts",
                    f"⚠️ خطای تمدید خودکار PAYG ({errs}/{max_err}) برای <code>{html.escape(uname)}</code>: {html.escape(str(e)[:200])}",
                )
            return "modify_err"

        err_map[aid] = 0
        new_daily_gb = daily_gb + step_gb
        with db:
            move(uid, -cost, f"PAYG +{step_gb}GB ({uname})")
            db.execute(
                "UPDATE payg SET billed_gb=billed_gb+?, last_limit=?, warned_low=0, daily_gb=?, daily_day=? WHERE admin_id=?",
                (step_gb, new_lim, new_daily_gb, today, aid),
            )
            audit(uid, "payg_charge", uname, f"+{step_gb}GB -{cost}")

        new_bal = balance(uid)

    if ac["payg_notify"]:
        kb_done = M([[btn("📊 وضعیت پنل", f"my:{aid}"), btn("🔔 تنظیم هشدار", f"ualert:{aid}")]])
        try:
            await app.bot.send_message(
                uid,
                f"⚡ <b>تمدید خودکار PAYG انجام شد</b>\n"
                f"━━━━━━━━━━━━━━\n"
                f"👤 پنل: <code>{html.escape(uname)}</code>\n"
                f"➕ حجم اضافه‌شده: <b>{step_gb} GB</b>\n"
                f"💳 مبلغ کسرشده: <b>{money(cost)}</b>\n"
                f"👛 موجودی باقی‌مانده: <b>{money(new_bal)}</b>",
                reply_markup=kb_done,
                parse_mode="HTML",
            )
        except TelegramError:
            pass

    await log_event(
        app,
        "payg",
        f"⚡ تمدید خودکار <b>+{step_gb} GB</b> برای <code>{html.escape(uname)}</code> (کاربر <code>{uid}</code>) | کسر: <b>{money(cost)}</b> | موجودی: <b>{money(new_bal)}</b>",
    )

    if ac["low_bal_notify"] and warn_amt > 0 and new_bal < warn_amt and (now_ts - int(r["last_warn_ts"] or 0)) >= cooldown_s:
        q("UPDATE payg SET last_warn_ts=? WHERE admin_id=?", now_ts, aid)
        kb_hint = M([[btn("👛 شارژ کیف پول", "chg", "success"), btn("🔔 تنظیم هشدار", f"ualert:{aid}")]])
        try:
            await app.bot.send_message(
                uid,
                f"💡 موجودی کیف پول شما به <b>{money(new_bal)}</b> رسیده است. برای جلوگیری از توقف PAYG، کیف پول خود را شارژ کنید.",
                reply_markup=kb_hint,
                parse_mode="HTML",
            )
        except TelegramError:
            pass

    return "charged"


async def payg_watch(app):
    """حلقه خودکار PAYG: پایش دوره‌ای پنل‌های فعال."""
    await asyncio.sleep(15)
    while True:
        try:
            if get("payg_enabled", "1") == "1":
                now_ts = int(time.time())
                rows = q("SELECT admin_id FROM payg WHERE enabled=1").fetchall()
                for r in rows:
                    await _payg_process_one(app, r["admin_id"], now_ts)
        except asyncio.CancelledError:
            break
        except Exception:
            logging.exception("payg_watch loop error")

        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            break

async def post_init(app):
    if not verify_attribution():
        logging.warning("ATTRIBUTION_TAMPERED: %s", integrity_badge())
    else:
        logging.info("Started %s v%s by %s (@%s)", PROJECT_NAME, BOT_VERSION, PROJECT_AUTHOR, PROJECT_CHANNEL)
    app.bot_data["watch"] = asyncio.create_task(watch(app))
    app.bot_data["orders_loop"] = asyncio.create_task(orders_background_loop(app))
    app.bot_data["payg_watch"] = asyncio.create_task(payg_watch(app))
    app.bot_data["test_watch"] = asyncio.create_task(test_watch(app))
    start_watchdog_if_enabled(app, log_cb=log_event)


async def post_shutdown(app):
    for k in ("watch", "orders_loop", "tunnel_watch", "payg_watch", "test_watch"):
        task = app.bot_data.get(k)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


# ---------- فرم‌های مرحله‌ای ----------
def number(t, low=0, high=10 ** 10):
    t = clean_digits(t)
    if not t.isdecimal() or not low <= int(t) <= high:
        raise ValueError(f"عدد واردشده باید بین {low:,} تا {high:,} باشد.")
    return int(t)


def valid_name(t):
    t = t.lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]{3,31}", t):
        raise ValueError("یوزرنیم باید ۴ تا ۳۲ کاراکتر باشد: حروف انگلیسی، عدد و _ (شروع با حرف).")
    return t


def code_name(t):
    t = t.upper()
    if not re.fullmatch(r"[A-Z0-9_]{3,20}", t):
        raise ValueError("کد باید ۳ تا ۲۰ حرف انگلیسی یا عدد باشد.")
    return t


def signed(t):
    t = clean_digits(t)
    if not re.fullmatch(r"[+\-]\d+", t):
        raise ValueError("مبلغ را با علامت بفرستید؛ مثل +50000 یا -20000")
    return int(t)


def panel_url(t):
    t = t.strip()
    if not t or any(ch.isspace() for ch in t):
        raise ValueError("آدرس پنل نباید فاصله یا کاراکتر اضافی داشته باشد.")
    p = urlparse(t)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("آدرس باید با https:// (یا http://) شروع شود و دامنه یا IP معتبر داشته باشد.")
    if p.username or p.password:
        raise ValueError("یوزرنیم و پسورد را داخل آدرس نگذارید.")
    if p.query or p.fragment:
        raise ValueError("آدرس پنل نباید شامل query یا fragment باشد.")
    base = f"{p.scheme}://{p.netloc}{p.path}".rstrip("/")
    return re.sub(r"/(dashboard.*)?$", "", base)


FORMS = {
    "link": [
        ("user", "👤 یوزرنیم پنل خود را بفرستید:", str),
        ("pw", "🔑 حالا پسورد پنل را بفرستید (پیام فوراً پاک می‌شود):", str),
    ],
    "conn": [
        ("url", "🌐 آدرس پنل را بفرستید، همان که در مرورگر باز می‌کنید.\nمثال: https://panel.example.com:8000/dashboard", panel_url),
        ("user", "👤 یوزرنیم Owner را بفرستید:", str),
        ("pw", "🔑 پسورد Owner را بفرستید (پیام فوراً پاک می‌شود):", str),
    ],
    "mk": [
        ("user", "👤 یوزرنیم ادمین جدید:", valid_name),
        ("gb", "📦 حجم به گیگ (0 = نامحدود):", number),
    ],
    "bal": [
        ("id", "🆔 آیدی عددی کاربر:", number),
        ("amount", "💵 مبلغ به تومان، با علامت + یا -\nمثال: +50000", signed),
    ],
    "plan": [
        ("title", "🏷 اسم پلن را بفرستید (مثلاً: طلایی):", str),
        ("gb", "📦 حجم پلن چند گیگ باشد؟ (مثلاً 500)", lambda t: number(t, 1, 1000000)),
        ("ppg", "💵 قیمت هر گیگ این پلن چند تومان است؟ (مثلاً 2800)", lambda t: number(t, 1, 10 ** 7)),
    ],
    "code": [
        ("code", "🎟 کد تخفیف (انگلیسی و عدد):", code_name),
        ("percent", "٪ درصد تخفیف (1 تا 90):", lambda t: number(t, 1, 90)),
        ("max", "🔢 حداکثر چند بار استفاده شود؟", lambda t: number(t, 1, 10 ** 6)),
    ],
    "ppg": [
        ("price", "💵 قیمت هر گیگ برای حجم دلخواه (تومان)، مثلاً 3000\n0 = غیرفعال", lambda t: number(t, 0, 10 ** 7)),
    ],
}


async def start_form(say, d, name, **data):
    d.clear()
    d.update(step="form", form=name, i=0, data=data)
    await say(FORMS[name][0][1], reply_markup=BACK)


async def on_form(u: Update, c: ContextTypes.DEFAULT_TYPE):
    m, uid, d = u.message, u.effective_user.id, c.user_data
    name, data = d["form"], d["data"]
    key, _, check = FORMS[name][d["i"]]
    text = (m.text or "").strip()
    send = lambda t, **kw: c.bot.send_message(uid, t, reply_markup=menu(uid), **kw)
    if key == "pw":
        try:
            await m.delete()
        except TelegramError:
            pass
    if not text:
        return await c.bot.send_message(uid, "لطفاً متن بفرستید.", reply_markup=BACK)
    try:
        data[key] = check(text)
    except ValueError as e:
        return await c.bot.send_message(uid, f"⚠️ {e}", reply_markup=BACK)
    d["i"] += 1
    if d["i"] < len(FORMS[name]):
        return await c.bot.send_message(uid, FORMS[name][d["i"]][1], reply_markup=BACK)
    d.clear()

    if name == "link":
        if not get("url"):
            return await send("⏳ پنل هنوز توسط مدیریت متصل نشده است.")
        now_ts = int(time.time())
        fails = c.bot_data.setdefault("fails", {})
        rec = fails.get(uid)
        cnt, lock_until = (rec if isinstance(rec, tuple) else (int(rec or 0), 0))
        if lock_until > now_ts:
            rem_min = max(1, (lock_until - now_ts + 59) // 60)
            return await send(f"⛔ به دلیل تلاش‌های ناموفق، اتصال تا {rem_min} دقیقه دیگر قفل است.")
        if lock_until and lock_until <= now_ts:
            cnt = 0
            lock_until = 0
        try:
            await panel.login(get("url"), data["user"], data["pw"])
        except PanelError:
            cnt += 1
            if cnt >= LINK_MAX_FAILS:
                fails[uid] = (0, now_ts + LINK_LOCK_SECONDS)
                audit(uid, "link_lockout", data["user"], f"locked {LINK_LOCK_SECONDS}s")
                return await send("⛔ تلاش ناموفق زیاد بود. اتصال برای ۳۰ دقیقه قفل شد.")
            fails[uid] = (cnt, 0)
            return await send(f"❌ یوزرنیم یا پسورد درست نیست ({cnt}/{LINK_MAX_FAILS}).")
        a = await panel.find(data["user"])
        if not a or (a.get("role") or {}).get("is_owner"):
            return await send("⛔ این حساب امکان اتصال به عنوان نمایندگی را ندارد. لطفاً یوزرنیم پنل نمایندگی خود را وارد کنید.")
        link(a["username"], uid, a["id"])
        fails.pop(uid, None)
        audit(uid, "panel_linked", a["username"], f"admin_id={a['id']}")
        return await send("✅ پنل شما وصل شد.\nحالا می‌توانید مصرف را ببینید و حجم را تمدید کنید.")

    if uid != OWNER:
        return

    if name == "conn":
        url = data["url"]
        await c.bot.send_message(uid, "⏳ در حال تست اتصال به پنل…")
        retry = M([[B("🔁 تلاش دوباره", callback_data="a:conn")], [B("🔙 بازگشت", callback_data="a:cat:set")]])
        fail = lambda why: c.bot.send_message(uid, f"❌ اتصال برقرار نشد\n\n{why}", reply_markup=retry)
        try:
            async with httpx.AsyncClient(timeout=30, verify=PANEL_VERIFY_SSL, follow_redirects=False) as cl:
                r = await cl.post(f"{url}/api/admin/token", data={"username": data["user"], "password": data["pw"]})
                if r.status_code in (401, 403):
                    return await fail("یوزرنیم یا پسورد اشتباه است، یا ورود این حساب مسدود شده.")
                if r.status_code != 200:
                    return await fail(f"پنل کد {r.status_code} برگرداند. آدرس را بررسی کنید.")
                token = r.json()["access_token"]
                head = {"Authorization": f"Bearer {token}"}
                me = (await cl.get(f"{url}/api/admin", headers=head)).raise_for_status().json()
                if not (me.get("role") or {}).get("is_owner"):
                    return await fail("ورود موفق بود، اما این حساب Owner نیست.")
                total = (await cl.get(f"{url}/api/admins", headers=head, params={"limit": 1})).raise_for_status().json()["total"]
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            return await fail(f"سرور پنل در دسترس نیست. آدرس، پورت و http/https را بررسی کنید.\n({type(e).__name__})")
        except (ValueError, KeyError):
            return await fail("پاسخ این آدرس شبیه API پنل پاسارگارد نیست.")
        if get("url") and get("url") != url:
            q("DELETE FROM links")
            q("UPDATE orders SET status='rejected' WHERE status IN ('receipt','pending','failed') AND kind!='charge' AND paid=0")
            put("role", "")
        put("url", url)
        put("user", data["user"])
        put_secret("pass", data["pw"])
        panel.token = token
        return await send(
            f"✅ اتصال با موفقیت تست شد\n━━━━━━━━━━━━━━\n"
            f"🌐 {url}\n👤 Owner: {data['user']}\n👥 تعداد ادمین‌ها: {total}\n"
            "━━━━━━━━━━━━━━\nقدم بعدی: نقش نماینده، پلن‌ها و متن پرداخت را تنظیم کنید."
        )

    if name == "mk":
        if not get("role"):
            return await send("⚠️ ابتدا از بخش مدیریت ادمین‌ها، نقش پیش‌فرض نماینده را انتخاب کنید.")
        password = new_password(data["user"])
        try:
            await panel.call(
                "POST",
                "/api/admin",
                json={
                    "username": data["user"],
                    "password": password,
                    "role_id": int(get("role")),
                    "data_limit": data["gb"] * GB,
                },
            )
        except PanelError as e:
            return await send(f"❌ ساخت ادمین ناموفق بود:\n{e}")
        return await c.bot.send_message(
            uid,
            f"✅ ادمین ساخته شد\n\n🌐 {get('url')}/dashboard/\n"
            f"👤 <code>{html.escape(data['user'])}</code>\n🔑 <code>{html.escape(password)}</code>",
            parse_mode="HTML",
            reply_markup=menu(uid),
        )

    if name == "bal":
        async with lock:
            if balance(data["id"]) + data["amount"] < 0:
                return await send("موجودی منفی می‌شود؛ انجام نشد.")
            with db:
                move(data["id"], data["amount"], "اصلاح توسط مدیر")
                audit(uid, "balance_adjust", data["id"], f"{data['amount']:+,}")
        return await send(f"✅ موجودی جدید کاربر <code>{data['id']}</code>: <b>{money(balance(data['id']))}</b>", parse_mode="HTML")

    if name == "plan":
        price = data["gb"] * data["ppg"]
        if "id" in data:
            q("UPDATE plans SET gb=?, price=?, title=? WHERE id=?", data["gb"], price, data["title"], data["id"])
        else:
            q(
                "INSERT INTO plans(kind,gb,price,title,pos) VALUES('any',?,?,?,(SELECT COALESCE(MAX(pos),0)+1 FROM plans))",
                data["gb"],
                price,
                data["title"],
            )
        return await send(f"✅ پلن «{data['title']}» ذخیره شد.\n📦 {data['gb']} گیگ\n💰 {money(price)}")

    if name == "code":
        q("INSERT OR REPLACE INTO codes VALUES(?,?,?)", data["code"], data["percent"], data["max"])
        return await send(f"✅ کد {data['code']} با {data['percent']}٪ تخفیف ذخیره شد.")

    if name == "ppg":
        put(f"ppg_{data['kind']}", data["price"] or "")
        return await send("✅ قیمت حجم دلخواه ذخیره شد.")


# ---------- پیام‌ها ----------
def default_welcome() -> str:
    ppg = payg_ppg()
    min_n = min_gb("new")
    min_r = min_gb("renew")
    raw = (
        f"👋 {{name}} عزیز، به {BRAND_NAME} خوش آمدید!\n"
        "━━━━━━━━━━━━━━\n"
        "سامانه مدیریت، شارژ و تمدید پنل‌های نمایندگی PasarGuard\n\n"
        "🛒 خرید پنل نمایندگی\n"
        f"• فعال‌سازی پنل اختصاصی با پلن‌های آماده یا حجم دلخواه (حداقل {min_n} گیگ)\n"
        "• تحویل سریع، امن و منظم مشخصات ورود\n\n"
        "➕ تمدید حجم و PAYG\n"
        f"• تمدید پلنی یا حجم دلخواه (حداقل {min_r} گیگ)\n"
        f"• نرخ پایه PAYG: {money(ppg)} به ازای هر گیگ\n\n"
        "📊 مشاهده مصرف پنل‌ها\n"
        "• بررسی لحظه‌ای وضعیت، حجم کل، مصرف‌شده، باقی‌مانده و درصد مصرف\n\n"
        "👛 کیف پول هوشمند\n"
        "• شارژ سریع (۳۰۰، ۶۰۰، ۱٬۰۰۰ هزار تومان یا مبلغ دلخواه)\n"
        "• مشاهده تراکنش‌ها و دسترسی به فاکتورهای باز\n\n"
        "☎️ پشتیبانی مستقیم\n"
        "• ارتباط مستقیم با ادمین از طریق دکمه شیشه‌ای\n"
        "━━━━━━━━━━━━━━\n"
        "👇 از منوی پایین گزینه موردنظر خود را انتخاب کنید."
    )
    return rtl(raw)


async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    c.user_data.clear()
    if c.args and u.effective_user:
        arg0 = c.args[0].strip()
        if arg0.startswith("ref_"):
            ref_code = arg0[4:].strip().upper()
            inviter = q("SELECT tg_id FROM referrals WHERE ref_code=?", ref_code).fetchone()
            if inviter and inviter["tg_id"] != u.effective_user.id:
                existing = q("SELECT invited_by FROM referrals WHERE tg_id=?", u.effective_user.id).fetchone()
                if not existing:
                    my_code = generate_ref_code(u.effective_user.id)
                    q(
                        "INSERT OR IGNORE INTO referrals(tg_id, ref_code, invited_by) VALUES(?,?,?)",
                        u.effective_user.id,
                        my_code,
                        inviter["tg_id"],
                    )
                elif not existing["invited_by"]:
                    q("UPDATE referrals SET invited_by=? WHERE tg_id=?", inviter["tg_id"], u.effective_user.id)
    name = u.effective_user.first_name
    text = get("welcome") or default_welcome()
    text = text.replace("{name}", name).replace("{brand}", BRAND_NAME)
    await u.message.reply_text(text, reply_markup=menu(u.effective_user.id))
    user = u.effective_user
    if user and user.id != OWNER:
        now_ts = int(time.time())
        prev = q("SELECT last_ts FROM seen_starts WHERE tg_id=?", user.id).fetchone()
        is_new = prev is None
        if is_new or (now_ts - (prev["last_ts"] or 0) >= 43200):
            q("INSERT OR REPLACE INTO seen_starts(tg_id, last_ts) VALUES(?,?)", user.id, now_ts)
            uname = f"@{html.escape(user.username)}" if user.username else "ندارد"
            tag = "🆕 <b>ورود کاربر جدید</b>" if is_new else "🔄 <b>ورود مجدد کاربر</b>"
            log_txt = (
                f"{tag}\n"
                f"━━━━━━━━━━━━━━\n"
                f"👤 نام: <b>{html.escape(user.full_name or '-')}</b>\n"
                f"🆔 آیدی: <code>{user.id}</code>\n"
                f"🔗 یوزرنیم: {uname}\n"
                f"💰 موجودی: <b>{money(balance(user.id))}</b>"
            )
            c.application.create_task(log_event(c.application, "users", log_txt, reply_markup=user_manage_kb(user.id)))


async def on_text(u: Update, c: ContextTypes.DEFAULT_TYPE):
    m, uid, d = u.message, u.effective_user.id, c.user_data
    text = (m.text or "").strip()
    say = m.reply_text
    buttons = {
        "🛒 خرید پنل نمایندگی",
        "➕ تمدید حجم",
        "📊 پنل‌های من",
        "🔗 اتصال پنل قبلی",
        "⚙️ مدیریت",
        "🎁 کانفیگ تست",
        "👛 کیف پول",
        "☎️ پشتیبانی",
    }
    if text in buttons:
        d.clear()
    if text == "🛒 خرید پنل نمایندگی":
        if get("closed") and uid != OWNER:
            return await say("⏸ فروش موقتاً متوقف است. به‌زودی دوباره فعال می‌شود.")
        rows = plan_buttons("buy")
        if get("ppg_new"):
            rows.append([B(f"✏️ حجم دلخواه | گیگی {money(int(get('ppg_new')))}", callback_data="cnew")])
        if not rows or not get("role") or not get("card"):
            return await say("⏳ فروش هنوز فعال نشده است. کمی بعد دوباره سر بزنید.")
        rows.append([B("🔙 بازگشت", callback_data="back")])
        return await say(
            "🛒 خرید پنل نمایندگی\n\nبا پنل اختصاصی خودتان کاربر بسازید و مدیریت کنید.\n"
            "✅ تحویل یوزرنیم و پسورد پس از تأیید پرداخت\n✅ امکان تمدید حجم از همین ربات\n\n"
            "👇 یکی از پلن‌ها را انتخاب کنید:",
            reply_markup=M(rows),
        )
    if text in ("➕ تمدید حجم", "📊 پنل‌های من"):
        links = mine(uid)
        if not links:
            return await say(
                "📭 هنوز پنلی به حساب شما وصل نیست.\n\nاز «🛒 خرید پنل نمایندگی» پنل جدید بگیرید، یا اگر پنل دارید «🔗 اتصال پنل قبلی» را بزنید."
            )
        if text == "➕ تمدید حجم":
            return await say(
                "➕ تمدید حجم\n\nحجم جدید به حجم فعلی شما اضافه می‌شود.\n👇 کدام پنل را تمدید می‌کنید؟",
                reply_markup=M([[B(x["username"], callback_data=f"renew:{x['admin_id']}")] for x in links]),
            )
        for x in links:
            try:
                await say(info(await panel.by_id(x["admin_id"])), reply_markup=card_buttons(x["admin_id"]), parse_mode="HTML")
            except PanelError:
                await say(f"⚠️ پنل <code>{html.escape(x['username'])}</code> در پنل یافت نشد.", parse_mode="HTML")
        return
    if text == "🔗 اتصال پنل قبلی":
        return await start_form(say, d, "link")
    if text == "⚙️ مدیریت" and uid == OWNER:
        return await say("⚙️ پنل مدیریت ربات\n━━━━━━━━━━━━━━\nاز این بخش می‌توانید فروش، کاربران، ادمین‌ها، تنظیمات و تونل را مدیریت کنید.\n👇 بخش موردنظر خود را انتخاب کنید:", reply_markup=admin_menu())
    if text == "🎁 کانفیگ تست":
        txt, kb = render_test_menu(uid)
        return await say(txt, reply_markup=kb, parse_mode="HTML")
    if text == "👛 کیف پول":
        msg, kb = render_wallet_view(uid, "all", 0)
        return await say(msg, reply_markup=kb, parse_mode="HTML")
    if text in ("☎️ پشتیبانی", "پشتیبانی"):
        return await send_direct_support_ui(say, uid, d)

    step = d.get("step")
    if step == "form":
        return await on_form(u, c)
    if step == "newgb":
        min_n = min_gb("new")
        try:
            gb = number(text, min_n, 10000)
        except ValueError:
            msg = rtl(
                f"⚠️ حجم واردشده کمتر از حد مجاز یا نامعتبر است.\n"
                f"📏 حداقل حجم خرید جدید: <b>{min_n:,} GB</b> (بازه مجاز: {min_n:,} تا 10,000 GB)."
            )
            return await say(msg, reply_markup=BACK, parse_mode="HTML")
        d.update(step="username", plan=None, gb=gb)
        return await say(
            f"📦 {gb} گیگ | 💰 {money(gb * int(get('ppg_new') or 0))}\n\n"
            "👤 یوزرنیم دلخواه پنل را بفرستید (انگلیسی، حداقل ۴ حرف):",
            reply_markup=BACK,
        )
    if step == "set_support_contact":
        if uid != OWNER:
            d.clear()
            return
        raw = text.lstrip("@")
        if not (raw.isdigit() or re.fullmatch(r"[A-Za-z0-9_]{5,32}", raw)):
            return await say("❌ آیدی عددی یا یوزرنیم معتبر بفرستید.", reply_markup=BACK)
        put("support_contact", raw)
        d.clear()
        return await say(
            f"✅ آیدی پشتیبانی روی <code>{html.escape(raw)}</code> ذخیره شد.",
            reply_markup=support_link_kb(True),
            parse_mode="HTML",
        )
    if step == "set_aa_minutes":
        if uid != OWNER:
            d.clear()
            return
        raw = clean_digits(text)
        if not raw.isdecimal() or not (0 <= int(raw) <= AUTO_REJECT_MINUTES - 1):
            return await say(
                f"❌ لطفاً یک عدد صحیح بین 0 تا {AUTO_REJECT_MINUTES - 1} (دقیقه) بفرستید.",
                reply_markup=BACK,
            )
        put("auto_approve_minutes", str(int(raw)))
        d.clear()
        return await say(auto_approve_text(), reply_markup=auto_approve_kb(), parse_mode="HTML")
    if step == "payg_ppg":
        if uid != OWNER:
            d.clear()
            return
        try:
            v = number(text, 100, 10 ** 7)
        except ValueError as e:
            return await say(f"⚠️ {e}", reply_markup=BACK)
        put("payg_ppg", v)
        d.clear()
        txt, kb = render_payg_admin()
        return await say(f"✅ نرخ PAYG روی {money(v)}/GB ذخیره شد.\n\n{txt}", reply_markup=kb, parse_mode="HTML")
    if step == "payg_step":
        if uid != OWNER:
            d.clear()
            return
        try:
            v = number(text, 1, 100)
        except ValueError as e:
            return await say(f"⚠️ {e}", reply_markup=BACK)
        put("payg_step_gb", v)
        d.clear()
        txt, kb = render_payg_admin()
        return await say(f"✅ پله تمدید خودکار PAYG روی {v} GB ذخیره شد.\n\n{txt}", reply_markup=kb, parse_mode="HTML")
    if step == "payg_thr":
        if uid != OWNER:
            d.clear()
            return
        try:
            v = number(text, 1, 50)
        except ValueError as e:
            return await say(f"⚠️ {e}", reply_markup=BACK)
        put("payg_threshold_gb", v)
        d.clear()
        txt, kb = render_payg_admin()
        return await say(f"✅ آستانه تمدید خودکار PAYG روی {v} GB ذخیره شد.\n\n{txt}", reply_markup=kb, parse_mode="HTML")
    if step == "ualert_thr":
        aid = int(d.get("aid") or 0)
        links_map = {x["admin_id"]: x["username"] for x in mine(uid)}
        if aid not in links_map and uid != OWNER:
            d.clear()
            return
        try:
            v = number(text, 1, 10000)
        except ValueError as e:
            return await say(f"⚠️ {e}", reply_markup=BACK)
        alert_cfg(aid, uid)
        q("UPDATE panel_alerts SET threshold_gb=?, alert_enabled=1 WHERE admin_id=?", v, aid)
        q("DELETE FROM warned WHERE admin_id=?", aid)
        uname = links_map.get(aid) or str(aid)
        d.clear()
        txt, kb = render_user_alert_menu(aid, uid, uname)
        return await say(f"✅ آستانه هشدار روی <b>{v} GB</b> تنظیم شد.\n\n{txt}", reply_markup=kb, parse_mode="HTML")
    if step == "payg_cap":
        if uid != OWNER:
            d.clear()
            return
        try:
            v = number(text, 0, 10000)
        except ValueError as e:
            return await say(f"⚠️ {e}", reply_markup=BACK)
        put("payg_daily_cap_gb", v)
        d.clear()
        txt, kb = render_payg_admin()
        lbl = f"{v} GB/روز" if v > 0 else "نامحدود"
        return await say(f"✅ سقف روزانه PAYG روی {lbl} ذخیره شد.\n\n{txt}", reply_markup=kb, parse_mode="HTML")
    if step == "amount":
        raw = clean_digits(text)
        if not raw.isdecimal() or not 10_000 <= int(raw) <= 500_000_000:
            return await say("مبلغ را به تومان و فقط عدد بفرستید (حداقل ۱۰٬۰۰۰).", reply_markup=BACK)
        if not get("card"):
            return await say("⏳ درگاه شارژ کیف پول موقتاً در دسترس نیست. لطفاً برای هماهنگی با پشتیبانی تماس بگیرید.")
        if too_many_open_receipts(uid):
            return await say(f"⚠️ شما {MAX_OPEN_RECEIPTS} فاکتور باز در انتظار رسید دارید. ابتدا یکی را تکمیل یا لغو کنید.")
        oid = create_order(uid, "charge", 0, int(raw), "-", status="receipt")
        d.update(step="receipt", order=oid)
        return await invoice(say, uid, oid)
    if step == "gb":
        raw = clean_digits(text)
        min_r = min_gb("renew")
        if not raw.isdecimal() or not min_r <= int(raw) <= 10_000:
            msg = rtl(
                f"⚠️ حجم واردشده کمتر از حد مجاز یا نامعتبر است.\n"
                f"📏 حداقل حجم تمدید: <b>{min_r:,} GB</b> (بازه مجاز: {min_r:,} تا 10,000 GB)."
            )
            return await say(msg, reply_markup=BACK, parse_mode="HTML")
        x = next((x for x in mine(uid) if x["admin_id"] == d["aid"]), None)
        if not x or not get("card") or not get("ppg_renew"):
            return await say("⏸ قابلیت تمدید با حجم دلخواه در حال حاضر غیرفعال است. از پلن‌های آماده یا PAYG استفاده کنید.")
        return await make_order(say, c, uid, "renew", None, x["username"], x["admin_id"], int(raw))
    if step == "username":
        name = text.lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{3,31}", name):
            return await say("۴ تا ۳۲ کاراکتر: حروف انگلیسی، عدد و _ (شروع با حرف).", reply_markup=BACK)
        taken = q(
            "SELECT 1 FROM orders WHERE username=? AND kind='new' AND status IN ('pending','failed')",
            name,
        ).fetchone()
        if taken or await panel.find(name):
            return await say("⚠️ این یوزرنیم قبلاً گرفته شده. یک نام دیگر بفرستید.", reply_markup=BACK)
        return await make_order(say, c, uid, "new", d["plan"], username=name, gb=d.get("gb"))
    if step == "receipt":
        if not (m.photo or m.document):
            return await say("🧾 لطفاً عکس یا فایل رسید واریز را بفرستید.", reply_markup=BACK)
        oid = d["order"]
        ok = await submit_receipt(c, u.effective_user, oid, m.message_id)
        d.clear()
        return await say(build_received_msg(oid) if ok else "این سفارش دیگر در انتظار رسید نیست.", parse_mode="HTML")
    if step == "code":
        error = await apply_code(uid, d["order"], text.upper())
        if error:
            return await say(f"⚠️ {error}", reply_markup=M([[btn("🧾 برگشت به فاکتور", f"inv:{d['order']}")]]))
        oid = d["order"]
        d.update(step="receipt")
        return await invoice(say, uid, oid)
    if (m.photo or m.document) and (uid != OWNER or not step):
        rows = q("SELECT * FROM orders WHERE tg_id=? AND status='receipt' ORDER BY id DESC LIMIT 3", uid).fetchall()
        if rows:
            d.clear()
            d["photo"] = m.message_id
            return await say(
                "این عکس رسید کدام سفارش است؟",
                reply_markup=M([[btn(f"#{ord_no(o)} | {money(o['price'])}", f"rcpt:{o['id']}", "success")] for o in rows]),
            )
    if uid != OWNER or not step:
        return await say("👇 لطفاً یکی از گزینه‌های منو را انتخاب کنید.", reply_markup=menu(uid))

    # ---- ورودی‌های مدیر ----
    if step == "gift_custom_money":
        raw = clean_digits(text)
        if not raw.isdecimal() or not 1_000 <= int(raw) <= 500_000_000:
            return await say("مبلغ را به تومان و فقط عدد تایپ کنید (حداقل ۱٬۰۰۰).", reply_markup=BACK)
        amt = int(raw)
        gift_id = f"gm_{secrets.token_hex(6)}"
        q("INSERT INTO gifts(gift_id, kind, amount, active, created_by) VALUES(?,?,?,1,?)", gift_id, "money", amt, uid)
        d.clear()
        kb = M([[btn(f"💵 دریافت {money(amt)}", f"claim_gift:{gift_id}", "success")]])
        msg_user = rtl(
            f"🎁 <b>هدیه ویژه همگانی!</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"هدیه <b>{money(amt)}</b> کیف پول برای شما ثبت شد."
        )
        sent, failed = await broadcast_to_users(c.application, msg_user, reply_markup=kb)
        audit(uid, "gift_broadcast_money", gift_id, f"amt={amt} sent={sent} failed={failed}")
        await log_event(c.application, "users", f"🎁 هدیه پول <b>{money(amt)}</b> به <b>{sent}</b> کاربر ارسال شد (ناموفق: {failed}).")
        return await say(f"✅ هدیه پول {money(amt)} به {sent} کاربر ارسال شد (ناموفق: {failed}).", reply_markup=menu(uid))
    if step == "gift_custom_gb":
        raw = clean_digits(text)
        if not raw.isdecimal() or not 1 <= int(raw) <= 100_000:
            return await say("مقدار حجم را به گیگ و فقط عدد تایپ کنید (حداقل ۱).", reply_markup=BACK)
        gb = int(raw)
        gift_id = f"gg_{secrets.token_hex(6)}"
        q("INSERT INTO gifts(gift_id, kind, amount, active, created_by) VALUES(?,?,?,1,?)", gift_id, "gb", gb, uid)
        d.clear()
        kb = M([[btn(f"📦 دریافت {gb} GB", f"claim_gift:{gift_id}", "success")]])
        msg_user = rtl(
            f"🎁 <b>هدیه حجم همگانی!</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"هدیه <b>{gb:,} GB</b> حجم پنل برای شما ثبت شد."
        )
        sent, failed = await broadcast_to_users(c.application, msg_user, reply_markup=kb)
        audit(uid, "gift_broadcast_gb", gift_id, f"gb={gb} sent={sent} failed={failed}")
        await log_event(c.application, "users", f"🎁 هدیه حجم <b>{gb:,} GB</b> به <b>{sent}</b> کاربر ارسال شد (ناموفق: {failed}).")
        return await say(f"✅ هدیه حجم {gb:,} GB به {sent} کاربر ارسال شد (ناموفق: {failed}).", reply_markup=menu(uid))
    if step in ("test_custom_gb", "test_custom_hours"):
        try:
            v = parse_volume_mb(text) if step == "test_custom_gb" else number(text, 1, 8760)
        except ValueError as e:
            return await say(f"⚠️ {e}", reply_markup=BACK)
        put("test_mb" if step == "test_custom_gb" else "test_hours", v)
        d.clear()
        txt, kb = render_test_admin()
        return await say(txt, reply_markup=kb, parse_mode="HTML")
    if step == "mingb_new":
        try:
            v = number(text, 1, 100000)
        except ValueError as e:
            return await say(f"⚠️ {e}", reply_markup=BACK)
        put("min_gb_new", v)
        d.clear()
        return await say(f"✅ حداقل حجم خرید جدید روی {v} گیگ ذخیره شد.", reply_markup=menu(uid))
    if step == "mingb_renew":
        try:
            v = number(text, 1, 100000)
        except ValueError as e:
            return await say(f"⚠️ {e}", reply_markup=BACK)
        put("min_gb_renew", v)
        d.clear()
        return await say(f"✅ حداقل حجم تمدید روی {v} گیگ ذخیره شد.", reply_markup=menu(uid))
    if step == "card":
        if len(text) > 1500:
            return await say("⚠️ متن پرداخت بیش از حد طولانی است (حداکثر ۱۵۰۰ کاراکتر).", reply_markup=BACK)
        put("card", text)
        reply = "✅ تغییرات با موفقیت در سامانه ذخیره و اعمال شد."
    elif step == "add":  # تغییر حجم: +50 یا -10 یا =100
        cleaned = clean_digits(text)
        match = re.fullmatch(r"([+\-=])(\d+)", cleaned)
        if not match:
            return await say("مثال: +50 یا -10 یا =100 (گیگ). =0 یعنی نامحدود.", reply_markup=BACK)
        op, n = match[1], int(match[2]) * GB
        async with lock:
            cur = (await panel.by_id(d["aid"])).get("data_limit") or 0
            if op != "=" and not cur:
                return await say("حجم این ادمین نامحدود است؛ از =عدد استفاده کنید.", reply_markup=BACK)
            new = n if op == "=" else cur + n if op == "+" else cur - n
            if op == "-" and new <= 0:
                return await say("حاصل صفر یا منفی می‌شود (یعنی نامحدود)؛ انجام نشد.", reply_markup=BACK)
            await panel.modify(d["aid"], data_limit=new)
        aid = d["aid"]
        d.clear()
        return await say(info(await panel.by_id(aid)), reply_markup=menu(uid), parse_mode="HTML")
    elif step == "tg":
        raw = clean_digits(text)
        if not raw.isdecimal():
            return await say("آیدی عددی معتبر تلگرام بفرستید.", reply_markup=BACK)
        a = await panel.by_id(d["aid"])
        link(a["username"], int(raw), a["id"])
        reply = "✅ اتصال حساب کاربری به پنل نمایندگی با موفقیت انجام شد."
    elif step in ("welcome", "help", "invnote"):
        key_map = {"invnote": "invoice_note"}
        put(key_map.get(step, step), "" if clean_digits(text) == "0" else text)
        reply = "✅ تغییرات با موفقیت در سامانه ذخیره و اعمال شد."
    elif step == "reason":
        reply = await reject(c, d["oid"], text)
    elif step == "channel":
        cleaned_ch = clean_digits(text)
        if cleaned_ch == "0":
            put("channel", "")
        elif re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{4,31}", text) or re.fullmatch(r"-100\d{6,16}", cleaned_ch):
            put("channel", cleaned_ch if cleaned_ch.startswith("-100") else text)
        else:
            return await say("⚠️ آیدی کانال معتبر بفرستید (مثلاً @mychannel یا -100... یا 0 برای غیرفعال).", reply_markup=BACK)
        reply = "✅ تغییرات با موفقیت در سامانه ذخیره و اعمال شد."
    elif step == "block":
        raw = clean_digits(text)
        if not raw.isdecimal():
            return await say("آیدی عددی معتبر کاربر را بفرستید.", reply_markup=BACK)
        target_id = int(raw)
        q("INSERT OR IGNORE INTO users(tg_id) VALUES(?)", target_id)
        q("UPDATE users SET blocked=1-blocked WHERE tg_id=?", target_id)
        blocked = q("SELECT blocked FROM users WHERE tg_id=?", target_id).fetchone()[0]
        audit(uid, "user_block_toggle", target_id, f"blocked={blocked}")
        reply = (
            "🚫 حساب کاربری موردنظر مسدود شد و دسترسی او به ربات محدود گردید."
            if blocked
            else "✅ مسدودیت حساب کاربری برداشته شد و دسترسی او به ربات بازگشت."
        )
    elif step == "cast":
        ids = [r[0] for r in q("SELECT tg_id FROM users WHERE blocked=0")]

        async def broadcast():
            sent = 0
            for i in ids:
                try:
                    await m.copy(i)
                    sent += 1
                except TelegramError:
                    pass
                await asyncio.sleep(0.05)
            try:
                await c.bot.send_message(uid, f"📢 ارسال همگانی تمام شد: {sent} از {len(ids)} کاربر.")
            except TelegramError:
                pass

        c.application.create_task(broadcast())
        reply = f"ارسال به {len(ids)} کاربر شروع شد."
    elif step == "reply":
        try:
            await m.copy(d["to"])
            reply = "✅ پیام شما با موفقیت برای کاربر ارسال شد."
        except TelegramError as e:
            reply = f"❌ ارسال به کاربر ناموفق بود: {e}"
    else:
        return
    d.clear()
    await say(reply, reply_markup=menu(uid))


def too_many_open_receipts(uid: int) -> bool:
    if uid == OWNER:
        return False
    cnt = q("SELECT COUNT(*) FROM orders WHERE tg_id=? AND status='receipt'", uid).fetchone()[0]
    return int(cnt or 0) >= MAX_OPEN_RECEIPTS


async def make_order(say, c, uid, kind, plan_id, username, admin_id=None, gb=None):
    if get("closed") and uid != OWNER:
        return await say("⏸ فروش موقتاً متوقف است. به‌زودی دوباره فعال می‌شود.")
    if too_many_open_receipts(uid):
        return await say(f"⚠️ شما {MAX_OPEN_RECEIPTS} فاکتور باز در انتظار رسید دارید. ابتدا یکی را تکمیل یا لغو کنید.")
    if gb:
        if not get(f"ppg_{kind}"):
            return await say("فروش حجم دلخواه فعال نیست.")
        price = gb * int(get(f"ppg_{kind}"))
    else:
        p = q("SELECT * FROM plans WHERE id=?", plan_id).fetchone()
        if not p:
            return await say("این پلن دیگر موجود نیست. لطفاً دوباره از منو انتخاب کنید.")
        gb, price = p["gb"], p["price"]
    oid = create_order(uid, kind, gb, price, username, admin_id=admin_id, full=price, status="receipt")
    c.user_data.clear()
    c.user_data.update(step="receipt", order=oid)
    await invoice(say, uid, oid)


def build_received_msg(oid: int) -> str:
    extra = ""
    if get("auto_approve_enabled", "0") == "1":
        mins = max(0, min(AUTO_REJECT_MINUTES - 1, _cfg_int("auto_approve_minutes", 5, 0)))
        tm = "چند لحظه دیگر" if mins == 0 else f"حدود {mins} دقیقه دیگر"
        extra = f"\n🤖 تأیید خودکار فعال است؛ در صورت عدم مغایرت تا {tm} تأیید می‌شود."
    return (
        f"✅ <b>رسید سفارش #{ord_no(oid)} با موفقیت ثبت شد</b>\n"
        "━━━━━━━━━━━━━━\n"
        "⏳ رسید در صف بررسی قرار گرفت و نتیجه با همین شماره سفارش به شما اطلاع داده می‌شود."
        f"{extra}"
    )


async def invoice(say, uid, oid):
    o = q("SELECT * FROM orders WHERE id=? AND tg_id=?", oid, uid).fetchone()
    if not o or o["status"] != "receipt":
        return await say("⚠️ این سفارش دیگر منقضی یا بسته شده است؛ لطفاً از منوی اصلی سفارش جدید ثبت کنید.")
    charge = o["kind"] == "charge"
    gb = o["gb"] or 0
    full_price = o["full"] or o["price"]
    discount = max(0, full_price - o["price"])
    unit_price = (full_price // gb) if (not charge and gb) else 0
    wallet = balance(uid)
    payable = o["price"] if charge else max(0, o["price"] - wallet)

    lines = [
        f"🧾 <b>پیش‌فاکتور رسمی #{ord_no(o)}</b>",
        "━━━━━━━━━━━━━━",
        f"📌 نوع سفارش: <b>{kind_fa(o['kind'])}</b>",
    ]
    if not charge:
        lines += [
            f"👤 نام پنل: <code>{html.escape(o['username'] or '-')}</code>",
            f"📦 حجم انتخابی: <b>{gb:,} GB</b>",
        ]
        if unit_price:
            lines.append(f"🏷 نرخ هر گیگ: {money(unit_price)}")
    if o["created"]:
        lines.append(f"🗓 تاریخ ثبت: <code>{format_jalali_from_utc(o['created'])}</code>")
    lines += [
        f"⏰ مهلت ارسال رسید: <b>{AUTO_REJECT_MINUTES} دقیقه</b>",
        "━━━━━━━━━━━━━━",
        f"💵 مبلغ اصلی: {money(full_price)}",
    ]
    if o["code"] or discount > 0:
        code_txt = f" ({html.escape(o['code'])})" if o["code"] else ""
        lines.append(f"🎟 تخفیف{code_txt}: <b>-{money(discount)}</b>")
    lines += [
        f"💳 مبلغ نهایی فاکتور: <b>{money(o['price'])}</b>",
        f"👛 موجودی کیف پول شما: {money(wallet)}",
    ]
    if not charge:
        lines.append(f"🧮 مابه‌التفاوت قابل واریز: <b>{money(payable)}</b>")

    raw_card = get("card") or ""
    card = re.sub(r"\d(?:[ -]?\d){15}", lambda x: f"<code>{x[0]}</code>", html.escape(raw_card))
    footer = html.escape(get("invoice_note") or "پس از واریز، عکس واضح رسید را همین‌جا ارسال کنید تا بررسی شود.")
    lines += [
        "━━━━━━━━━━━━━━",
        "🏦 <b>اطلاعات پرداخت و ارسال رسید:</b>",
        card or "شماره کارت تنظیم نشده است.",
        "",
        f"💡 <i>{footer}</i>",
    ]
    rows = [[btn("📤 ارسال رسید", f"rcpt:{oid}", "success")]]
    if not charge:
        if wallet >= o["price"]:
            rows.append([btn("👛 پرداخت آنی از کیف پول", f"w:{oid}", "primary")])
        if not o["code"] and q("SELECT 1 FROM codes").fetchone():
            rows.append([btn("🎟 اعمال کد تخفیف", f"code:{oid}")])
    rows.append([btn("✖️ انصراف از سفارش", f"cancel:{oid}", "danger")])
    await say("\n".join(lines), reply_markup=M(rows), parse_mode="HTML")


def code_error(uid, code):
    r = q("SELECT * FROM codes WHERE code=?", code).fetchone()
    if not r:
        return "این کد معتبر نیست."
    used = "SELECT COUNT(*) FROM orders WHERE code=? AND status IN ('pending','failed','done')"
    if q(used, code).fetchone()[0] >= r["max"]:
        return "ظرفیت این کد تمام شده است."
    if q(used + " AND tg_id=?", code, uid).fetchone()[0]:
        return "شما قبلاً از این کد استفاده کرده‌اید."


async def apply_code(uid, oid, code):
    async with lock:
        with db:
            r = db.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            if not r:
                return "این کد معتبر نیست."
            used_sql = "SELECT COUNT(*) FROM orders WHERE code=? AND status IN ('pending','failed','done')"
            if db.execute(used_sql, (code,)).fetchone()[0] >= r["max"]:
                return "ظرفیت این کد تمام شده است."
            if db.execute(used_sql + " AND tg_id=?", (code, uid)).fetchone()[0]:
                return "شما قبلاً از این کد استفاده کرده‌اید."
            percent = max(1, min(90, int(r["percent"])))
            db.execute(
                "UPDATE orders SET code=?, price=MAX(0, full - (full * ? / 100)) "
                "WHERE id=? AND tg_id=? AND status='receipt' AND kind!='charge'",
                (code, percent, oid, uid),
            )


async def submit_receipt(c, user, oid, message_id):
    async with lock:
        o = q("SELECT * FROM orders WHERE id=? AND tg_id=? AND status='receipt'", oid, user.id).fetchone()
        if not o:
            return False
        code = f"\nکد تخفیف: {o['code']}" if o["code"] else ""
        rcpt_txt = (
            f"🧾 سفارش #{ord_no(o)} ({o['jalali_day'] or jalali_today_str()})\n"
            f"کاربر: {user.id} @{user.username or '-'}\n"
            f"نوع: {kind_fa(o['kind'])}\n"
            f"پنل: {o['username']}\nحجم: {o['gb']}GB\nمبلغ: {money(o['price'])}{code}"
        )
        # ارسال هم‌زمان به گروه لاگ و پی‌وی ادمین
        if get_log_chat_id():
            await log_event(
                c.application,
                "receipts",
                rcpt_txt,
                reply_markup=order_buttons(oid),
                copy_from_chat=user.id,
                copy_msg_id=message_id,
                parse_mode=None,
            )
        try:
            await c.bot.copy_message(OWNER, user.id, message_id)
            await c.bot.send_message(OWNER, rcpt_txt, reply_markup=order_buttons(oid))
        except TelegramError as e:
            logging.warning("submit_receipt notify OWNER failed: %s", e)
        q("UPDATE orders SET status='pending', pending_at=CURRENT_TIMESTAMP WHERE id=?", oid)
        return True


async def reject(c, oid, reason):
    async with lock:
        o = q("SELECT * FROM orders WHERE id=?", oid).fetchone()
        if not o or o["status"] not in ("pending", "failed"):
            return "ℹ️ این سفارش پیش‌تر تعیین تکلیف شده و امکان تغییر وضعیت مجدد آن وجود ندارد."
        with db:
            db.execute("UPDATE orders SET status='rejected' WHERE id=?", (oid,))
            if o["paid"]:
                move(o["tg_id"], o["price"], f"برگشت سفارش #{ord_no(o)}")
    try:
        await c.bot.send_message(
            o["tg_id"],
            f"❌ <b>سفارش #{ord_no(o)} تأیید نشد.</b>\n"
            f"دلیل: {html.escape(reason)}\n"
            "برای پیگیری از دکمه «☎️ پشتیبانی» پیام دهید.",
            parse_mode="HTML",
        )
    except TelegramError:
        pass
    await log_event(
        c.application,
        "orders",
        f"❌ سفارش <b>#{ord_no(o)}</b> ({kind_fa(o['kind'])}) برای کاربر <code>{o['tg_id']}</code> رد شد.\nدلیل: {html.escape(reason)}",
    )
    return f"سفارش #{ord_no(o)} رد شد."


def card_buttons(aid):
    r = payg_row(aid)
    p_lbl = "⚡ PAYG: روشن" if (r and r["enabled"]) else "⏸ PAYG: خاموش"
    return M([
        [btn("➕ تمدید", f"renew:{aid}", "success"), btn("🔄 به‌روزرسانی", f"my:{aid}")],
        [btn(p_lbl, f"payg:{aid}"), btn("🔔 هشدار و آستانه", f"ualert:{aid}")],
    ])


# ---------- اعمال سفارش ----------
async def apply(o):
    if o["kind"] == "new":
        if int(o["gb"] or 0) < 1:
            raise PanelError("حجم سفارش نامعتبر است.")
        existing_pw = decrypt_secret(o["password"]) if o["password"] else ""
        password = existing_pw or new_password(o["username"])
        q("UPDATE orders SET password=? WHERE id=?", encrypt_secret(password), o["id"])
        a = await panel.find(o["username"]) if existing_pw else None
        if a:
            await panel.login(get("url"), o["username"], password)
        else:
            a = await panel.call(
                "POST",
                "/api/admin",
                json={
                    "username": o["username"],
                    "password": password,
                    "role_id": int(get("role")),
                    "data_limit": o["gb"] * GB,
                    "note": f"amoza order #{ord_no(o)} tg:{o['tg_id']}",
                },
            )
        link(a["username"], o["tg_id"], a["id"])
        return (
            f"🎉 پنل نمایندگی شما آماده است\n━━━━━━━━━━━━━━\n"
            f"🌐 آدرس: {get('url')}/dashboard/\n"
            f"یوزرنیم: <code>{html.escape(a['username'])}</code>\n"
            f"پسورد: <code>{html.escape(password)}</code>\n"
            f"📦 حجم: {o['gb']} گیگ\n━━━━━━━━━━━━━━\n"
            "🔐 این اطلاعات را نزد خود نگه دارید و به کسی ندهید."
        )
    cur = (await panel.by_id(o["admin_id"])).get("data_limit") or 0
    if not cur:
        raise PanelError("حجم این پنل نامحدود است؛ تمدید معنی ندارد.")
    base, target = o["base"], o["target"]
    if target is None:
        base, target = cur, cur + o["gb"] * GB
        q("UPDATE orders SET base=?,target=? WHERE id=?", base, target, o["id"])
    if cur == base:
        await panel.modify(o["admin_id"], data_limit=target)
    elif cur != target:
        raise PanelError("حجم پنل از زمان تلاش قبلی تغییر کرده؛ دستی بررسی کنید و سپس سفارش را رد کنید.")
    return (
        f"🎉 تمدید انجام شد\n━━━━━━━━━━━━━━\n"
        f"👤 پنل: <code>{html.escape(o['username'])}</code>\n"
        f"📦 حجم اضافه‌شده: {o['gb']} گیگ\n━━━━━━━━━━━━━━\n"
        "از همراهی شما سپاسگزاریم 🌹"
    )


# ---------- دکمه‌ها ----------
async def on_button(u: Update, c: ContextTypes.DEFAULT_TYPE):
    cq, uid, d = u.callback_query, u.effective_user.id, c.user_data
    answered = False

    async def ans(text=None, show_alert=False):
        nonlocal answered
        if answered:
            return
        answered = True
        try:
            await cq.answer(text, show_alert=show_alert)
        except TelegramError:
            pass

    async def say(text, **kw):
        if isinstance(kw.get("reply_markup"), ReplyKeyboardMarkup):
            return await cq.message.reply_text(text, **kw)
        try:
            return await cq.edit_message_text(text, **kw)
        except TelegramError as e:
            if "not modified" not in str(e).lower():
                return await cq.message.reply_text(text, **kw)

    reply = cq.message.reply_text
    if not cq.data:
        return await ans()
    key, *args = cq.data.split(":")
    _chat = u.effective_chat
    _admin_group_keys = {"ok", "no", "keep", "rj", "rc", "u_block", "u_bal", "u_info", "a"}
    if _chat and _chat.type != "private":
        if uid != OWNER or key not in _admin_group_keys:
            return await ans("⛔ دسترسی مجاز نیست.", show_alert=True)

    try:
        if key == "home":
            d.clear()
            return await say("🏠 به منوی اصلی برگشتید.", reply_markup=menu(uid))

        if key == "back":
            if d.get("step") == "form" and d["i"] > 0:
                d["i"] -= 1
                return await say(FORMS[d["form"]][d["i"]][1], reply_markup=BACK)
            if d.get("step") == "receipt" and "order" in d:
                q("UPDATE orders SET status='cancelled' WHERE id=? AND tg_id=? AND status='receipt'", d["order"], uid)
            d.clear()
            return await say("🏠 به منوی اصلی برگشتید.", reply_markup=menu(uid))

        if key == "test":
            act = args[0] if args else "menu"
            if act == "menu":
                txt, kb = render_test_menu(uid)
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act == "links":
                row = test_claim_row(uid)
                if not row or not row["sub_url"]:
                    return await ans("لینکی ثبت نشده است.", show_alert=True)
                sub_url = decrypt_secret(row["sub_url"])
                links = await fetch_test_links(sub_url)
                cfg = {"mb": row["volume_mb"] or (row["gb"] or 1) * 1024, "hours": row["hours"]}
                return await say(
                    test_links_text(row["username"], sub_url, links, cfg),
                    reply_markup=test_links_kb(sub_url, links, [[btn("🔙 بازگشت", "test:menu")]]),
                    parse_mode="HTML",
                )
            if act == "claim":
                cfg = test_cfg()
                if not cfg["enabled"]:
                    return await ans("⏸ دریافت کانفیگ تست موقتاً غیرفعال است.", show_alert=True)
                _b = q("SELECT blocked FROM users WHERE tg_id=?", uid).fetchone()
                if _b and _b["blocked"]:
                    return await ans("⛔ حساب شما مسدود است.", show_alert=True)
                if test_claim_row(uid) and uid != OWNER:
                    txt, kb = render_test_menu(uid)
                    return await say(txt, reply_markup=kb, parse_mode="HTML")
                if not get("url"):
                    return await ans("⏳ تست هنوز فعال نشده است. کمی بعد دوباره سر بزنید.", show_alert=True)
                await ans("⏳ در حال ساخت کانفیگ تست...")
                username = f"test_{uid}"
                expires_ts = int(time.time()) + cfg["hours"] * 3600
                async with lock:
                    gid = _cfg_int("test_group_id", 0, 0)
                    if not gid:
                        groups = (await panel.call("GET", "/api/groups")).get("groups") or []
                        if not groups:
                            raise PanelError("گروهی در پنل تعریف نشده است.")
                        gid = groups[0]["id"]
                    if uid == OWNER:
                        try:
                            await panel.call("DELETE", f"/api/user/{username}")
                        except PanelError:
                            pass
                    a = await panel.call(
                        "POST", "/api/user",
                        json={
                            "username": username,
                            "data_limit": cfg["mb"] * 1024 * 1024,
                            "expire": expires_ts,
                            "group_ids": [gid],
                            "note": f"amoza test tg:{uid}",
                            "status": "active",
                            "data_limit_reset_strategy": "no_reset",
                        },
                    )
                    sub_url = a.get("subscription_url") or ""
                    q(
                        "INSERT OR REPLACE INTO test_claims"
                        "(tg_id, username, admin_id, gb, volume_mb, hours, expires_ts, status, sub_url) "
                        "VALUES(?,?,?,?,?,?,?,'active',?)",
                        uid, username, a["id"], max(1, round(cfg["mb"] / 1024)), cfg["mb"],
                        cfg["hours"], expires_ts, encrypt_secret(sub_url),
                    )
                audit(uid, "test_claim", username, f"mb={cfg['mb']} hours={cfg['hours']}")
                c.application.create_task(log_event(
                    c.application, "users",
                    f"🎁 کانفیگ تست داده شد: <code>{html.escape(username)}</code> "
                    f"({fmt_volume_mb(cfg['mb'])} / {cfg['hours']} ساعت) به <code>{uid}</code>",
                ))
                links = await fetch_test_links(sub_url) if sub_url else []
                return await say(
                    test_links_text(username, sub_url, links, cfg),
                    reply_markup=test_links_kb(sub_url, links, [
                        [btn("🔗 مشاهده دوباره لینک‌ها", "test:links", "primary")],
                        [btn("🔙 بازگشت به منو", "home")],
                    ]),
                    parse_mode="HTML",
                )
            return

        if key == "my":
            if int(args[0]) in [x["admin_id"] for x in mine(uid)]:
                await say(info(await panel.by_id(int(args[0]))), reply_markup=card_buttons(int(args[0])), parse_mode="HTML")
            return

        if key == "inv":
            d.clear()
            d.update(step="receipt", order=int(args[0]))
            return await invoice(say, uid, int(args[0]))

        if key == "cancel":
            q("UPDATE orders SET status='cancelled' WHERE id=? AND tg_id=? AND status='receipt'", int(args[0]), uid)
            d.clear()
            return await say("✖️ سفارش شما با موفقیت لغو شد. در صورت نیاز می‌توانید هر زمان سفارش جدیدی ثبت کنید.")

        if key == "code":
            d.clear()
            d.update(step="code", order=int(args[0]))
            return await say("🎟 کد تخفیف را بفرستید:", reply_markup=M([[btn("🔙 برگشت به فاکتور", f"inv:{args[0]}")]]))

        if key == "rcpt":
            oid, photo = int(args[0]), d.get("photo")
            if photo:
                ok = await submit_receipt(c, u.effective_user, oid, photo)
                d.clear()
                return await say(build_received_msg(oid) if ok else "این سفارش دیگر در انتظار رسید نیست.", parse_mode="HTML")
            d.clear()
            d.update(step="receipt", order=oid)
            return await reply(f"📤 عکس رسید سفارش #{ord_no(oid)} را همین‌جا بفرستید.")

        if key == "buy":
            if get("closed") and uid != OWNER:
                await ans("⏸ فروش موقتاً متوقف است.", show_alert=True)
                return
            d.clear()
            d.update(step="username", plan=int(args[0]))
            return await say(
                "👤 یوزرنیم دلخواه پنل را بفرستید.\n\nفقط حروف انگلیسی، عدد و _ (حداقل ۴ کاراکتر)\nپسورد امن خودکار ساخته می‌شود.",
                reply_markup=BACK,
            )

        if key == "my_panels":
            links = mine(uid)
            if not links:
                return await say("📭 هنوز پنلی به حساب شما وصل نیست.", reply_markup=BACK)
            try:
                await cq.message.delete()
            except TelegramError:
                pass
            for x in links:
                try:
                    a = await panel.by_id(x["admin_id"])
                    await reply(info(a), reply_markup=card_buttons(x["admin_id"]), parse_mode="HTML")
                except PanelError:
                    await reply(f"⚠️ پنل <code>{html.escape(x['username'])}</code> در پنل یافت نشد.", parse_mode="HTML")
            return

        if key in ("ualert", "uatog", "uathr", "uathrc"):
            aid = int(args[0])
            links_map = {x["admin_id"]: x["username"] for x in mine(uid)}
            if aid not in links_map and uid != OWNER:
                return
            uname = links_map.get(aid)
            if not uname:
                try:
                    uname = (await panel.by_id(aid))["username"]
                except PanelError:
                    uname = str(aid)
            alert_cfg(aid, uid)
            if key == "ualert":
                txt, kb = render_user_alert_menu(aid, uid, uname)
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if key == "uatog":
                col_map = {"alert": "alert_enabled", "payg": "payg_notify", "bal": "low_bal_notify"}
                col = col_map.get(args[1])
                if not col:
                    return
                q(f"UPDATE panel_alerts SET {col}=1-{col} WHERE admin_id=?", aid)
                if col == "alert_enabled":
                    q("DELETE FROM warned WHERE admin_id=?", aid)
                await ans("✅ ذخیره شد")
                txt, kb = render_user_alert_menu(aid, uid, uname)
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if key == "uathr":
                v = max(1, min(10000, int(args[1])))
                q("UPDATE panel_alerts SET threshold_gb=?, alert_enabled=1 WHERE admin_id=?", v, aid)
                q("DELETE FROM warned WHERE admin_id=?", aid)
                await ans(f"آستانه روی {v} GB تنظیم شد")
                txt, kb = render_user_alert_menu(aid, uid, uname)
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if key == "uathrc":
                d.clear()
                d.update(step="ualert_thr", aid=aid)
                return await say(
                    f"✏️ <b>آستانه دلخواه برای پنل</b> <code>{html.escape(uname)}</code>\n"
                    "عدد حجم باقی‌مانده به گیگابایت را بفرستید (مثلاً <code>15</code>):",
                    reply_markup=M([[btn("🔙 بازگشت", f"ualert:{aid}")]]),
                    parse_mode="HTML",
                )

        if key == "payg":
            aid = int(args[0])
            links_ids = [x["admin_id"] for x in mine(uid)]
            if aid not in links_ids and uid != OWNER:
                return
            a = await panel.by_id(aid)
            if get("payg_enabled", "1") != "1" and uid != OWNER:
                return await ans("⏸ سیستم PAYG موقتاً غیرفعال است.", show_alert=True)
            r = payg_row(aid)
            cur_on = bool(r and r["enabled"])
            if cur_on:
                if get("payg_user_toggle", "1") != "1" and uid != OWNER:
                    return await ans("🔒 خاموش کردن PAYG فقط توسط مدیریت انجام می‌شود.", show_alert=True)
                new_st = 0
            else:
                if balance(uid) < payg_ppg() and uid != OWNER:
                    return await ans(f"⚠️ حداقل {money(payg_ppg())} موجودی نیاز است.", show_alert=True)
                new_st = 1
            if r:
                q("UPDATE payg SET enabled=?, username=?, tg_id=?, warned_low=0 WHERE admin_id=?", new_st, a["username"], uid, aid)
            else:
                q(
                    "INSERT INTO payg(admin_id, tg_id, username, enabled, billed_gb, last_limit, warned_low, last_warn_ts) "
                    "VALUES(?,?,?,?,0,?,0,0)",
                    aid,
                    uid,
                    a["username"],
                    new_st,
                    a.get("data_limit") or 0,
                )
            await ans("🟢 PAYG روشن شد" if new_st else "⏸ PAYG خاموش شد")
            try:
                await cq.edit_message_reply_markup(reply_markup=card_buttons(aid))
            except TelegramError:
                pass
            return

        if key == "renew":
            aid = int(args[0])
            if aid not in [x["admin_id"] for x in mine(uid)]:
                return
            p_btns = plan_buttons(f"rp:{aid}")
            rows = list(p_btns)
            if get("ppg_renew"):
                rows.append([B(f"✏️ حجم دلخواه | گیگی {money(int(get('ppg_renew')))}", callback_data=f"gb:{aid}")])
            rows.append([B("⚡ مدیریت PAYG پنل‌ها", callback_data="my_panels")])
            rows.append([B("🔙 بازگشت", callback_data="back")])
            txt = (
                "هنوز پلنی تعریف نشده است."
                if (not p_btns and not get("ppg_renew"))
                else "➕ تمدید حجم\n\n👇 یک پلن را انتخاب کنید یا برای مدیریت PAYG وارد پنل‌های من شوید:"
            )
            return await say(txt, reply_markup=M(rows))

        if key == "gb":
            d.clear()
            d.update(step="gb", aid=int(args[0]))
            min_r = min_gb("renew")
            ppg_r = int(get("ppg_renew") or 0)
            rate_line = f"\n💵 نرخ هر گیگ: <b>{money(ppg_r)}</b>" if ppg_r else ""
            msg = rtl(
                f"➕ <b>تمدید با حجم دلخواه</b>\n"
                f"━━━━━━━━━━━━━━\n"
                f"📏 حداقل حجم مجاز: <b>{min_r:,} GB</b>{rate_line}\n"
                f"✍️ مقدار حجم اضافی را (فقط عدد، مثلاً <code>50</code>) ارسال کنید."
            )
            return await say(msg, reply_markup=BACK, parse_mode="HTML")

        if key == "cnew":
            d.clear()
            d["step"] = "newgb"
            min_n = min_gb("new")
            ppg_n = int(get("ppg_new") or 0)
            rate_line = f"\n💵 نرخ هر گیگ: <b>{money(ppg_n)}</b>" if ppg_n else ""
            msg = rtl(
                f"📦 <b>خرید پنل با حجم دلخواه</b>\n"
                f"━━━━━━━━━━━━━━\n"
                f"📏 حداقل حجم مجاز: <b>{min_n:,} GB</b>{rate_line}\n"
                f"✍️ مقدار حجم موردنظر را (فقط عدد، مثلاً <code>100</code>) ارسال کنید."
            )
            return await say(msg, reply_markup=BACK, parse_mode="HTML")

        if key == "qchg":
            amt = _safe_int(args[0] if args else None)
            if amt not in ALLOWED_QUICK_CHARGES:
                return await ans("⚠️ مبلغ انتخابی نامعتبر است.", show_alert=True)
            if not get("card"):
                return await reply("⏳ درگاه شارژ کیف پول موقتاً در دسترس نیست. لطفاً برای هماهنگی با پشتیبانی تماس بگیرید.")
            if too_many_open_receipts(uid):
                return await reply(f"⚠️ شما {MAX_OPEN_RECEIPTS} فاکتور باز در انتظار رسید دارید. ابتدا یکی را تکمیل یا لغو کنید.")
            oid = create_order(uid, "charge", 0, amt, "-", status="receipt")
            d.clear()
            d.update(step="receipt", order=oid)
            return await invoice(say, uid, oid)

        if key == "wtx":
            filt = args[0] if args else "all"
            page = int(args[1]) if len(args) > 1 else 0
            msg, kb = render_wallet_view(uid, filt, page)
            return await say(msg, reply_markup=kb, parse_mode="HTML")

        if key == "payg_status":
            rows = q("SELECT * FROM payg WHERE tg_id=?", uid).fetchall()
            bal = balance(uid)
            est = approx_payg_gb(bal)
            if not rows:
                return await say(f"⚡ هیچ پنلی در حالت PAYG نیست.\nموجودی شما: {money(bal)} (~{est} GB)")
            lines = [f"⚡ <b>وضعیت PAYG شما</b> (موجودی: {money(bal)} | ~{est} GB)", "━━━━━━━━━━━━━━"]
            for r in rows:
                st = "🟢 روشن" if r["enabled"] else "⏸ خاموش"
                lines.append(f"• <code>{html.escape(r['username'])}</code>: {st} | تمدیدشده: {r['billed_gb']} GB")
            return await say("\n".join(lines), parse_mode="HTML")

        if key == "my_orders":
            rows = q(
                "SELECT * FROM orders WHERE tg_id=? AND status IN ('receipt','pending','failed') ORDER BY id DESC LIMIT 6",
                uid,
            ).fetchall()
            if not rows:
                return await say("🧾 سفارش بازی ندارید.")
            kb = [[btn(f"#{ord_no(o)} | {kind_fa(o['kind'])} | {money(o['price'])}", f"inv:{o['id']}")] for o in rows if o["status"] == "receipt"]
            txt = "\n".join(
                f"• #{ord_no(o)} | {kind_fa(o['kind'])} | {money(o['price'])} | {status_fa(o['status'])}"
                for o in rows
            )
            return await say(f"🧾 <b>سفارش‌های باز شما:</b>\n{txt}", reply_markup=M(kb) if kb else None, parse_mode="HTML")

        if key == "chg":
            d.clear()
            d["step"] = "amount"
            return await say("👛 شارژ کیف پول\n\nمبلغ را به تومان بفرستید (حداقل ۱۰٬۰۰۰):", reply_markup=BACK)

        if key == "claim_gift":
            gift_id = (args[0] if args else "").strip()
            if not gift_id:
                return await ans("⚠️ هدیه نامعتبر است.", show_alert=True)
            g_row = q("SELECT * FROM gifts WHERE gift_id=? AND active=1", gift_id).fetchone()
            if not g_row:
                return await ans("⛔ این هدیه نامعتبر یا منقضی شده است.", show_alert=True)
            amt = int(g_row["amount"])
            gkind = g_row["kind"]
            if amt <= 0 or gkind not in ("money", "gb"):
                return await ans("⚠️ هدیه نامعتبر است.", show_alert=True)
            if gkind == "gb":
                links = mine(uid)
                if not links:
                    return await ans("⚠️ هیچ پنلی به حساب شما وصل نیست.", show_alert=True)
                if len(links) > 1:
                    cash_amt = amt * payg_ppg()
                    async with lock:
                        if q("SELECT 1 FROM gift_claims WHERE gift_id=? AND tg_id=?", gift_id, uid).fetchone():
                            return await ans("ℹ️ این هدیه را قبلاً دریافت کرده‌اید.", show_alert=True)
                        with db:
                            db.execute(
                                "INSERT OR IGNORE INTO gift_claims(gift_id, tg_id, amount, gift_kind) VALUES(?,?,?,?)",
                                (gift_id, uid, cash_amt, "gb_money"),
                            )
                            move(uid, cash_amt, f"معادل هدیه {amt} GB (چند پنل - {gift_id})")
                    return await ans(f"🎉 معادل {amt:,} GB ({money(cash_amt)}) به کیف پول شما شارژ شد!", show_alert=True)
                aid = links[0]["admin_id"]
                async with lock:
                    if q("SELECT 1 FROM gift_claims WHERE gift_id=? AND tg_id=?", gift_id, uid).fetchone():
                        return await ans("ℹ️ این هدیه را قبلاً دریافت کرده‌اید.", show_alert=True)
                    try:
                        a = await panel.by_id(aid)
                        cur = a.get("data_limit") or 0
                        if not cur:
                            return await ans("ℹ️ حجم پنل شما نامحدود است.", show_alert=True)
                        await panel.modify(aid, data_limit=cur + amt * GB)
                    except Exception as e:
                        return await ans(f"⚠️ خطا در اعمال حجم: {str(e)[:120]}", show_alert=True)
                    with db:
                        db.execute(
                            "INSERT OR IGNORE INTO gift_claims(gift_id, tg_id, amount, gift_kind) VALUES(?,?,?,?)",
                            (gift_id, uid, amt, "gb"),
                        )
                return await ans(f"🎉 {amt:,} GB به پنل شما اضافه شد!", show_alert=True)
            async with lock:
                if q("SELECT 1 FROM gift_claims WHERE gift_id=? AND tg_id=?", gift_id, uid).fetchone():
                    return await ans("ℹ️ این هدیه را قبلاً دریافت کرده‌اید.", show_alert=True)
                with db:
                    db.execute(
                        "INSERT OR IGNORE INTO gift_claims(gift_id, tg_id, amount, gift_kind) VALUES(?,?,?,?)",
                        (gift_id, uid, amt, "money"),
                    )
                    move(uid, amt, f"هدیه همگانی ({gift_id})")
            return await ans(f"🎉 {money(amt)} به کیف پول شما اضافه شد!", show_alert=True)

        if key == "w":
            async with lock:
                o = q("SELECT * FROM orders WHERE id=? AND tg_id=?", int(args[0]), uid).fetchone()
                if not o or o["status"] != "receipt" or o["kind"] == "charge" or int(o["price"] or 0) <= 0:
                    return await reply("⚠️ این سفارش در وضعیت قابل پرداخت از کیف پول نیست. لطفاً فاکتور را بررسی کنید.")
                if get("closed") and uid != OWNER:
                    return await reply("⏸ فروش موقتاً متوقف است. به‌زودی دوباره فعال می‌شود.")
                if balance(uid) < o["price"]:
                    return await reply("⚠️ موجودی کیف پول شما برای تکمیل این عملیات کافی نیست. ابتدا کیف پول خود را شارژ کنید.")
                if o["kind"] == "new" and (
                    await panel.find(o["username"])
                    or q("SELECT 1 FROM orders WHERE username=? AND kind='new' AND status IN ('pending','failed')", o["username"]).fetchone()
                ):
                    return await reply("این یوزرنیم دیگر آزاد نیست؛ دوباره سفارش دهید.")
                if o["code"] and code_error(uid, o["code"]):
                    return await reply("کد تخفیف دیگر قابل استفاده نیست؛ دوباره سفارش دهید.")
                with db:
                    move(uid, -o["price"], f"سفارش #{ord_no(o)}")
                    db.execute("UPDATE orders SET status='pending', paid=1, pending_at=CURRENT_TIMESTAMP WHERE id=?", (o["id"],))
                d.clear()
                try:
                    body = await apply(o)
                except Exception as e:
                    q("UPDATE orders SET status='failed' WHERE id=?", o["id"])
                    err_txt = f"⚠️ سفارش #{ord_no(o)} (کیف پول) انجام نشد: {e}\nرد = برگشت وجه"
                    await c.bot.send_message(OWNER, err_txt, reply_markup=order_buttons(o["id"]))
                    await log_event(c.application, "alerts", html.escape(err_txt), reply_markup=order_buttons(o["id"]))
                    return await reply("پرداخت ثبت شد ولی اعمال آن نیاز به بررسی مدیر دارد.")
                q("UPDATE orders SET status='done' WHERE id=?", o["id"])
            await say(f"✅ سفارش #{ord_no(o)} از کیف پول پرداخت و انجام شد.")
            await c.bot.send_message(uid, f"✅ <b>سفارش #{ord_no(o)} تأیید شد.</b>\n\n{body}", parse_mode="HTML")
            q("UPDATE orders SET password=NULL WHERE id=?", o["id"])
            log_txt = (
                f"👛✅ سفارش <b>#{ord_no(o)}</b> ({kind_fa(o['kind'])}) با کیف پول توسط کاربر "
                f"<code>{uid}</code> پرداخت و انجام شد. مبلغ: <b>{money(o['price'])}</b>"
            )
            c.application.create_task(log_event(c.application, "orders", log_txt))
            try:
                await c.bot.send_message(OWNER, log_txt, parse_mode="HTML")
            except TelegramError:
                pass
            return

        if key == "rp":
            aid = int(args[0])
            x = next((x for x in mine(uid) if x["admin_id"] == aid), None)
            if not x or not get("card"):
                return
            if not (await panel.by_id(aid)).get("data_limit"):
                return await say("ℹ️ حجم این پنل به‌صورت نامحدود تنظیم شده و نیازی به تمدید حجم ندارد.")
            return await make_order(say, c, uid, "renew", int(args[1]), x["username"], aid)

        # ---- اکشن‌های فقط ادمین ----
        if uid != OWNER:
            return

        if key == "u_block":
            target = int(args[0])
            q("INSERT OR IGNORE INTO users(tg_id) VALUES(?)", target)
            q("UPDATE users SET blocked=1-blocked WHERE tg_id=?", target)
            blocked = q("SELECT blocked FROM users WHERE tg_id=?", target).fetchone()[0]
            audit(uid, "user_block_toggle", target, f"blocked={blocked}")
            await ans("🚫 مسدود شد" if blocked else "✅ آزاد شد")
            try:
                await cq.edit_message_reply_markup(reply_markup=user_manage_kb(target))
            except TelegramError:
                pass
            return

        if key == "u_bal":
            target = int(args[0])
            d.clear()
            d.update(step="form", form="bal", i=1, data={"id": target})
            return await reply(
                f"💰 تغییر موجودی کاربر <code>{target}</code>\nمبلغ را با علامت + یا - بفرستید (مثال: <code>+50000</code>):",
                reply_markup=BACK,
                parse_mode="HTML",
            )

        if key == "u_info":
            target = int(args[0])
            links = mine(target)
            bal = balance(target)
            payg_rows = q("SELECT * FROM payg WHERE tg_id=?", target).fetchall()
            p_txt = "\n".join(
                f"• {html.escape(r['username'])} ({'🟢' if r['enabled'] else '⏸'} | {r['billed_gb']} GB)"
                for r in payg_rows
            ) or "ندارد"
            l_txt = ", ".join(html.escape(x["username"]) for x in links) or "ندارد"
            txt = (
                f"👤 <b>وضعیت کاربر</b> <code>{target}</code>\n"
                f"💰 موجودی: <b>{money(bal)}</b>\n"
                f"🔗 پنل‌ها: {l_txt}\n"
                f"⚡ PAYG:\n{p_txt}"
            )
            return await reply(txt, reply_markup=user_manage_kb(target), parse_mode="HTML")

        async def done(result, markup=None):
            base_txt = cq.message.text or cq.message.caption or ""
            await say(f"{base_txt}\n\n{result}", reply_markup=markup)

        if key == "no":
            rows = [[btn(r, f"rj:{args[0]}:{i}", "danger")] for i, r in enumerate(REASONS)]
            rows += [[btn("✏️ دلیل دلخواه", f"rc:{args[0]}")], [btn("↩️ انصراف", f"keep:{args[0]}")]]
            return await cq.edit_message_reply_markup(M(rows))

        if key == "keep":
            return await cq.edit_message_reply_markup(order_buttons(int(args[0])))

        if key == "rj":
            return await done(await reject(c, int(args[0]), REASONS[int(args[1])]))

        if key == "rc":
            d.clear()
            d.update(step="reason", oid=int(args[0]))
            return await reply("دلیل رد را بنویسید:", reply_markup=BACK)

        if key == "ok":
            async with lock:
                o = q("SELECT * FROM orders WHERE id=?", int(args[0])).fetchone()
                if not o or o["status"] not in ("pending", "failed"):
                    return await reply("ℹ️ این سفارش پیش‌تر تعیین تکلیف شده و امکان تغییر وضعیت مجدد آن وجود ندارد.")
                if o["kind"] == "charge":
                    with db:
                        move(o["tg_id"], o["price"], f"شارژ #{ord_no(o)}")
                        db.execute("UPDATE orders SET status='done' WHERE id=?", (o["id"],))
                    msg = (
                        f"✅ <b>سفارش #{ord_no(o)} تأیید شد.</b>\n\n"
                        f"کیف پول شما شارژ شد.\n"
                        f"💰 مبلغ: <b>{money(o['price'])}</b>\n"
                        f"👛 موجودی فعلی: <b>{money(balance(o['tg_id']))}</b>"
                    )
                else:
                    try:
                        body = await apply(o)
                        msg = f"✅ <b>سفارش #{ord_no(o)} تأیید شد.</b>\n\n{body}"
                    except Exception as e:
                        q("UPDATE orders SET status='failed' WHERE id=?", o["id"])
                        return await reply(f"انجام نشد: {e}", reply_markup=order_buttons(o["id"]))
                    q("UPDATE orders SET status='done' WHERE id=?", o["id"])
            try:
                await c.bot.send_message(o["tg_id"], msg, parse_mode="HTML")
            except TelegramError:
                pass
            q("UPDATE orders SET password=NULL WHERE id=?", o["id"])
            c.application.create_task(
                log_event(
                    c.application,
                    "orders",
                    f"✅ سفارش <b>#{ord_no(o)}</b> ({kind_fa(o['kind'])}) برای کاربر <code>{o['tg_id']}</code> تأیید شد. مبلغ: <b>{money(o['price'])}</b>",
                )
            )
            return await done(f"✅ سفارش #{ord_no(o)} تأیید شد.")

        act = args[0]
        if key == "a":
            d.clear()
            if act == "dailyrep":
                is_prev = len(args) > 1 and args[1] == "prev"
                target_day = jalali_yesterday_str() if is_prev else jalali_today_str()
                kb_rows = [
                    [
                        btn("📅 گزارش امروز" if is_prev else "📅 گزارش دیروز", "a:dailyrep" if is_prev else "a:dailyrep:prev"),
                        btn("🔄 بروزرسانی", "a:dailyrep:prev" if is_prev else "a:dailyrep"),
                    ],
                    [btn("🔙 بازگشت", "a:cat:sales")],
                ]
                return await say(build_daily_report(target_day), reply_markup=M(kb_rows), parse_mode="HTML")
            if act == "autoapprove":
                return await say(auto_approve_text(), reply_markup=auto_approve_kb(), parse_mode="HTML")
            if act == "aa_toggle":
                cur = get("auto_approve_enabled", "0") == "1"
                put("auto_approve_enabled", "0" if cur else "1")
                await ans("تأیید خودکار خاموش شد" if cur else "تأیید خودکار روشن شد")
                return await say(auto_approve_text(), reply_markup=auto_approve_kb(), parse_mode="HTML")
            if act == "aa_set":
                mins = max(0, min(AUTO_REJECT_MINUTES - 1, int(args[1])))
                put("auto_approve_minutes", str(mins))
                await ans(f"زمان روی {mins} دقیقه تنظیم شد")
                return await say(auto_approve_text(), reply_markup=auto_approve_kb(), parse_mode="HTML")
            if act == "aa_custom":
                d["step"] = "set_aa_minutes"
                return await say(
                    f"⏱ <b>تنظیم زمان تأیید خودکار</b>\n\n"
                    f"عدد زمان را به <b>دقیقه</b> بین <code>0</code> تا <code>{AUTO_REJECT_MINUTES - 1}</code> بفرستید (<code>0</code> یعنی تأیید آنی):",
                    reply_markup=BACK,
                    parse_mode="HTML",
                )
            if act == "cat":
                return await say("⚙️ پنل مدیریت ربات\n━━━━━━━━━━━━━━\nاز این بخش می‌توانید فروش، کاربران، ادمین‌ها، تنظیمات و تونل را مدیریت کنید.\n👇 بخش موردنظر خود را انتخاب کنید:", reply_markup=M(grid(MENUS[args[1]]) + [[btn("🔙 بازگشت", "a:home")]]))
            if act == "testcfg":
                txt, kb = render_test_admin()
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act == "test_toggle":
                put("test_enabled", "0" if get("test_enabled", "1") == "1" else "1")
                txt, kb = render_test_admin()
                await ans("✅ وضعیت کانفیگ تست تغییر کرد")
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act in ("test_gb", "test_hours"):
                v = max(1, min(1024 * 1024 if act == "test_gb" else 8760, int(args[1])))
                put("test_mb" if act == "test_gb" else "test_hours", v)
                txt, kb = render_test_admin()
                await ans("✅ ذخیره شد")
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act in ("test_custom_gb", "test_custom_hours"):
                d["step"] = act
                return await say(
                    "📦 حجم هر تست چقدر باشد؟\nمثلاً: 500مگ یا 5گیگ (عدد تنها = گیگ)" if act == "test_custom_gb"
                    else "⏱ مدت هر تست چند ساعت باشد؟ (مثلاً 24)",
                    reply_markup=M([[btn("🔙 بازگشت", "a:testcfg")]]),
                )
            if act == "test_group":
                groups = (await panel.call("GET", "/api/groups")).get("groups") or []
                cur = _cfg_int("test_group_id", 0, 0)
                rows = [[btn(f"{'✅ ' if g['id'] == cur else ''}{g['name']}", f"a:test_group_set:{g['id']}")]
                        for g in groups]
                rows.append([btn("🔙 بازگشت", "a:testcfg")])
                return await say("👥 گروه کانفیگ تست را انتخاب کنید:", reply_markup=M(rows))
            if act == "test_group_set":
                put("test_group_id", int(args[1]))
                txt, kb = render_test_admin()
                await ans("✅ گروه تست ذخیره شد")
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act == "test_reset":
                return await say(
                    "♻️ سابقه تست همه کاربران پاک شود تا دوباره بتوانند تست بگیرند؟\n"
                    "پنل‌های تست فعلی حذف نمی‌شوند.",
                    reply_markup=M([
                        [btn("بله، ریست شود", "a:test_reset_ok", "danger"), btn("خیر", "a:testcfg")],
                    ]),
                )
            if act == "test_reset_ok":
                q("DELETE FROM test_claims")
                audit(uid, "test_reset_all")
                txt, kb = render_test_admin()
                await ans("✅ ریست شد")
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act == "mingb":
                return await say(
                    f"📏 <b>تنظیمات حداقل حجم دلخواه</b>\n"
                    f"━━━━━━━━━━━━━━\n"
                    f"حداقل خرید جدید: <b>{min_gb('new')} GB</b>\n"
                    f"حداقل تمدید: <b>{min_gb('renew')} GB</b>\n"
                    f"نرخ خرید دلخواه: <b>{money(int(get('ppg_new'))) if get('ppg_new') else 'غیرفعال'}</b>\n"
                    f"نرخ تمدید دلخواه: <b>{money(int(get('ppg_renew'))) if get('ppg_renew') else 'غیرفعال'}</b>",
                    reply_markup=M([
                        [btn("حداقل خرید جدید", "a:set_min_new"), btn("حداقل تمدید", "a:set_min_renew")],
                        [btn("💵 تغییر نرخ هر گیگ", "a:ppg")],
                        [btn("🔙 بازگشت", "a:cat:set")],
                    ]),
                    parse_mode="HTML",
                )
            if act == "set_min_new":
                d["step"] = "mingb_new"
                return await say("حداقل حجم خرید جدید (گیگ) را بفرستید (مثلاً 20):", reply_markup=BACK)
            if act == "set_min_renew":
                d["step"] = "mingb_renew"
                return await say("حداقل حجم تمدید (گیگ) را بفرستید (مثلاً 20):", reply_markup=BACK)
            if act == "paygctl":
                txt, kb = render_payg_admin()
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act == "payg_g_toggle":
                put("payg_enabled", "0" if get("payg_enabled", "1") == "1" else "1")
                txt, kb = render_payg_admin()
                await ans("✅ وضعیت سراسری PAYG تغییر کرد")
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act == "payg_u_toggle":
                put("payg_user_toggle", "0" if get("payg_user_toggle", "1") == "1" else "1")
                txt, kb = render_payg_admin()
                await ans("✅ دسترسی کاربر تغییر کرد")
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act == "payg_rate":
                d["step"] = "payg_ppg"
                return await say(
                    f"💵 نرخ فعلی PAYG: <b>{money(payg_ppg())}/GB</b>\nنرخ جدید (تومان به ازای هر گیگ) را بفرستید:",
                    reply_markup=BACK,
                    parse_mode="HTML",
                )
            if act == "payg_step":
                d["step"] = "payg_step"
                return await say(
                    f"📦 پله فعلی PAYG: <b>{payg_step_gb()} GB</b>\nمقدار جدید پله (1 تا 100 گیگ) را بفرستید:",
                    reply_markup=BACK,
                    parse_mode="HTML",
                )
            if act == "payg_thr":
                d["step"] = "payg_thr"
                return await say(
                    f"🎯 آستانه فعلی PAYG: <b>{payg_threshold_gb()} GB</b>\nوقتی حجم باقی‌مانده به این عدد یا کمتر برسد، تمدید انجام می‌شود (1 تا 50 گیگ):",
                    reply_markup=BACK,
                    parse_mode="HTML",
                )
            if act == "payg_cap":
                d["step"] = "payg_cap"
                cur_cap = payg_daily_cap_gb()
                lbl = f"{cur_cap} GB" if cur_cap > 0 else "نامحدود"
                return await say(
                    f"🛡 سقف روزانه فعلی PAYG: <b>{lbl}</b>\nحداکثر گیگ قابل تمدید در روز برای هر پنل را بفرستید (<code>0</code> = نامحدود):",
                    reply_markup=BACK,
                    parse_mode="HTML",
                )
            if act == "payg_flip":
                if len(args) < 2 or not args[1].isdigit():
                    return await ans("⚠️ شناسه نامعتبر است.", show_alert=True)
                aid = int(args[1])
                r = payg_row(aid)
                if r:
                    new_st = 0 if r["enabled"] else 1
                    q("UPDATE payg SET enabled=?, warned_low=0 WHERE admin_id=?", new_st, aid)
                    await ans(f"{r['username']}: {'روشن' if new_st else 'خاموش'}")
                txt, kb = render_payg_admin()
                return await say(txt, reply_markup=kb, parse_mode="HTML")
            if act == "gift":
                kb = M([
                    [btn("💵 هدیه پول (دلخواه)", "a:gift_kind:money"), btn("📦 هدیه حجم (دلخواه)", "a:gift_kind:gb")],
                    [btn("🔙 بازگشت", "a:cat:users")],
                ])
                return await say("🎁 نوع هدیه همگانی را انتخاب کنید:", reply_markup=kb)
            if act == "gift_kind":
                gkind = args[1] if len(args) > 1 and args[1] in ("money", "gb") else "money"
                d["step"] = "gift_custom_money" if gkind == "money" else "gift_custom_gb"
                prompt = (
                    "💵 مبلغ هدیه پول (تومان) را تایپ کنید:"
                    if gkind == "money"
                    else "📦 مقدار هدیه حجم (گیگابایت) را تایپ کنید:"
                )
                return await say(prompt, reply_markup=BACK)
            if act == "setsupport":
                d["step"] = "set_support_contact"
                cur = get_support_contact()
                return await say(
                    f"⚙️ <b>تنظیم آیدی پشتیبانی</b>\nآیدی فعلی: <code>{html.escape(cur)}</code>\n\n"
                    "یوزرنیم (مثلاً <code>@Admin</code>) یا آیدی عددی خود را بفرستید:",
                    reply_markup=BACK,
                    parse_mode="HTML",
                )
            if act == "home":
                return await say("⚙️ پنل مدیریت ربات\n━━━━━━━━━━━━━━\nاز این بخش می‌توانید فروش، کاربران، ادمین‌ها، تنظیمات و تونل را مدیریت کنید.\n👇 بخش موردنظر خود را انتخاب کنید:", reply_markup=admin_menu())
            if act in ("conn", "mk", "bal", "plan", "code"):
                return await start_form(say, d, act)
            if act == "ppg" and len(args) > 1:
                return await start_form(say, d, act, kind=args[1])
            if act == "ppg":
                now = lambda k: money(int(get(k))) if get(k) else "غیرفعال"
                return await say(
                    f"💵 قیمت هر گیگ (حجم دلخواه)\nخرید: {now('ppg_new')}\nتمدید: {now('ppg_renew')}",
                    reply_markup=M([
                        [B("خرید پنل", callback_data="a:ppg:new"), B("تمدید", callback_data="a:ppg:renew")],
                        [btn("🔙 بازگشت", "a:cat:sales")],
                    ]),
                )
            prompts = {
                "cast": "پیام همگانی را بفرستید:",
                "channel": "آیدی کانال مثل @mychannel (ربات باید ادمین کانال باشد). 0 = غیرفعال",
                "block": "آیدی عددی کاربر:",
                "welcome": "متن خوش‌آمد را بفرستید ({name} = اسم کاربر، {brand} = نام برند، 0 = پیش‌فرض):",
                "help": "متن راهنمای بالای دکمه پشتیبانی را بفرستید (0 = پیش‌فرض):",
                "card": "متن پرداخت (شماره کارت و نام صاحب کارت) را بفرستید:",
                "invnote": "متن پایین پیش‌فاکتور را بفرستید (0 = پیش‌فرض):",
            }
            if act in prompts:
                d["step"] = act
                return await say(prompts[act], reply_markup=BACK)
            if act in ("reply", "rcustom"):
                target_uid = int(args[1])
                d.update(step="reply", to=target_uid)
                return await say(
                    f"✉️ پیام خود را برای کاربر <code>{target_uid}</code> بفرستید:",
                    reply_markup=BACK,
                    parse_mode="HTML",
                )
            if act == "sales":
                put("closed", "" if get("closed") else "1")
                msg = "🔴 فروش خاموش شد." if get("closed") else "🟢 فروش روشن شد."
                return await say(msg, reply_markup=M([[btn("🔙 بازگشت", "a:cat:sales")]]))
            if act == "health":
                return await say(
                    f"{format_health_report(db, BOT_VERSION)}\n━━━━━━━━━━━━━━\n{html.escape(integrity_badge())}",
                    reply_markup=M([[btn("🔙 بازگشت", "a:home")]]),
                    parse_mode="HTML",
                )
            if act == "weekrep":
                r = q(
                    "SELECT COUNT(*), COALESCE(SUM(price),0), COALESCE(SUM(gb),0) FROM orders "
                    "WHERE status='done' AND kind!='charge' AND created>=datetime('now','-7 days')"
                ).fetchone()
                chg = q(
                    "SELECT COUNT(*), COALESCE(SUM(price),0) FROM orders "
                    "WHERE status='done' AND kind='charge' AND created>=datetime('now','-7 days')"
                ).fetchone()
                payg_tx = q(
                    "SELECT COUNT(*), COALESCE(SUM(-amount),0) FROM tx "
                    "WHERE note LIKE 'PAYG +%' AND created>=datetime('now','-7 days')"
                ).fetchone()
                rej = q(
                    "SELECT COUNT(*) FROM orders "
                    "WHERE status IN ('rejected','cancelled') AND created>=datetime('now','-7 days')"
                ).fetchone()[0]
                txt = (
                    f"📆 <b>گزارش ۷ روز گذشته</b>\n"
                    f"━━━━━━━━━━━━━━\n"
                    f"✅ فروش پلن/تمدید: <b>{r[0]}</b> سفارش | <b>{money(r[1])}</b> | <b>{r[2]} GB</b>\n"
                    f"⚡ تمدید خودکار PAYG: <b>{payg_tx[0]}</b> بار | <b>{money(payg_tx[1])}</b>\n"
                    f"👛 شارژ کیف پول: <b>{chg[0]}</b> مورد | <b>{money(chg[1])}</b>\n"
                    f"❌ رد / لغوشده: <b>{rej}</b> مورد"
                )
                return await say(txt, reply_markup=M([[btn("🔙 بازگشت به آمار", "a:stats")]]), parse_mode="HTML")
            if act == "stats":
                users, wallet = q("SELECT COUNT(*), COALESCE(SUM(balance),0) FROM users").fetchone()
                open_cnt = q("SELECT COUNT(*) FROM orders WHERE status IN ('pending','failed')").fetchone()[0]

                def sales(since):
                    return q(
                        "SELECT COUNT(*), COALESCE(SUM(price),0), COALESCE(SUM(gb),0) FROM orders WHERE "
                        "status='done' AND kind!='charge' AND created>=datetime('now',?)",
                        since,
                    ).fetchone()

                lines = [
                    f"📈 <b>آمار کلی ربات</b> ({jalali_today_str()})",
                    "━━━━━━━━━━━━━━",
                    f"👤 کاربران: <b>{users:,}</b>",
                    f"👛 مجموع موجودی کیف پول‌ها: <b>{money(wallet)}</b>",
                    f"🧾 سفارش‌های باز (نیازمند بررسی): <b>{open_cnt}</b>",
                    "━━━━━━━━━━━━━━",
                ]
                for t, r in (("۲۴ ساعت", sales("-1 day")), ("۳۰ روز", sales("-30 days")), ("کل", sales("-100 years"))):
                    lines.append(f"• {t}: <b>{r[0]}</b> سفارش | <b>{money(r[1])}</b> | {r[2]}GB")
                return await say(
                    "\n".join(lines),
                    reply_markup=M([
                        [btn("📊 گزارش امروز", "a:dailyrep"), btn("📆 گزارش ۷ روز", "a:weekrep")],
                        [btn("🔙 بازگشت", "a:home")],
                    ]),
                    parse_mode="HTML",
                )
            if act == "backup":
                tmp_dir = os.path.join(BASE, "storage", "temp")
                os.makedirs(tmp_dir, exist_ok=True)
                fd, path = tempfile.mkstemp(prefix="amoza_bkp_", suffix=".db", dir=tmp_dir)
                os.close(fd)
                _chmod_600(path)
                copy = sqlite3.connect(path)
                try:
                    db.backup(copy)
                    with copy:
                        copy.execute("DELETE FROM settings WHERE k='pass'")
                        copy.execute("UPDATE orders SET password=NULL")
                    copy.execute("VACUUM")
                    copy.close()
                    _chmod_600(path)
                    with open(path, "rb") as f:
                        await c.bot.send_document(
                            uid,
                            f,
                            filename=f"amoza-backup-{jalali_today_str().replace('/', '-')}.db",
                            caption="💾 بکاپ امن دیتابیس (بدون رمز پنل و رمز سفارش‌ها).\nبرای بکاپ کامل سرور از دستور <code>amoza</code> در ترمینال استفاده کنید.",
                            parse_mode="HTML",
                        )
                finally:
                    try:
                        copy.close()
                    except Exception:
                        pass
                    if os.path.exists(path):
                        os.remove(path)
                return
            if act in ("up", "down"):
                ids = [p["id"] for p in plans()]
                if int(args[1]) in ids:
                    i = ids.index(int(args[1]))
                    j = max(0, min(len(ids) - 1, i + (-1 if act == "up" else 1)))
                    ids[i], ids[j] = ids[j], ids[i]
                    for pos, pid in enumerate(ids):
                        q("UPDATE plans SET pos=? WHERE id=?", pos, pid)
                act = "plans"
            if act == "plans":
                rows = [
                    [btn(p["title"], f"a:plan1:{p['id']}"), btn("⬆️", f"a:up:{p['id']}"), btn("⬇️", f"a:down:{p['id']}")]
                    for p in plans()
                ]
                rows += [[btn("➕ افزودن پلن", "a:plan", "success")], [btn("🔙 بازگشت", "a:cat:sales")]]
                return await say("📦 مدیریت پلن‌ها\nبرای ویرایش روی نام بزنید؛ با فلش‌ها ترتیب را عوض کنید.", reply_markup=M(rows))
            if act in ("plan1", "del"):
                p = q("SELECT * FROM plans WHERE id=?", int(args[1])).fetchone()
                if not p:
                    return await say("این پلن وجود ندارد.", reply_markup=admin_menu())
                if act == "del":
                    return await say(
                        f"پلن «{p['title']}» حذف شود؟",
                        reply_markup=M([[btn("بله، حذف شود", f"a:delok:{p['id']}", "danger"), btn("خیر", "a:plans")]]),
                    )
                return await say(
                    f"📦 {p['title']}\n{p['gb']} گیگ | {money(p['price'])}",
                    reply_markup=M([
                        [btn("✏️ ویرایش", f"a:edit:{p['id']}", "primary"), btn("🗑 حذف", f"a:del:{p['id']}", "danger")],
                        [btn("🔙 بازگشت", "a:plans")],
                    ]),
                )
            if act == "edit":
                return await start_form(say, d, "plan", id=int(args[1]))
            if act == "delok":
                q("DELETE FROM plans WHERE id=?", int(args[1]))
                return await say("🗑 پلن انتخاب‌شده با موفقیت از لیست حذف شد.", reply_markup=M([[btn("🔙 پلن‌ها", "a:plans")]]))
            if act == "codes":
                rows = [
                    [btn(f"🗑 {r['code']} | {r['percent']}٪ | سقف {r['max']}", f"a:cdel:{r['code']}")]
                    for r in q("SELECT * FROM codes")
                ]
                rows += [[btn("➕ کد جدید", "a:code", "success")], [btn("🔙 بازگشت", "a:cat:sales")]]
                return await say("🎟 کدهای تخفیف\nبرای حذف، روی کد بزنید.", reply_markup=M(rows))
            if act == "cdel":
                return await say(
                    f"کد {args[1]} حذف شود؟",
                    reply_markup=M([[btn("بله", f"a:cdelok:{args[1]}", "danger"), btn("خیر", "a:codes")]]),
                )
            if act == "cdelok":
                q("DELETE FROM codes WHERE code=?", args[1])
                return await say("🗑 کد تخفیف موردنظر با موفقیت حذف شد.", reply_markup=M([[btn("🔙 کدها", "a:codes")]]))
            if act == "roles":
                roles = (await panel.call("GET", "/api/admin-roles/simple"))["roles"]
                rows = [[B(r["name"], callback_data=f"a:role:{r['id']}")] for r in roles if not r["is_owner"]]
                rows.append([btn("🔙 بازگشت", "a:cat:admins")])
                return await say("نقشی که نماینده‌ها می‌گیرند (نقش محدود انتخاب کنید، نه Administrator):", reply_markup=M(rows))
            if act == "role":
                if len(args) < 2 or not args[1].isdigit():
                    return await ans("⚠️ نقش نامعتبر است.", show_alert=True)
                put("role", args[1])
                audit(uid, "role_set", args[1], "")
                return await say("✅ نقش پیش‌فرض نمایندگان با موفقیت ذخیره شد.", reply_markup=M([[btn("🔙 بازگشت", "a:cat:admins")]]))
            if act == "orders":
                rows = q("SELECT * FROM orders WHERE status IN ('pending','failed') ORDER BY id ASC LIMIT 20").fetchall()
                if not rows:
                    return await say(
                        "📭 در حال حاضر هیچ سفارش در انتظار بررسی یا نیازمند اقدام وجود ندارد.",
                        reply_markup=M([[btn("🔙 بازگشت", "a:cat:sales")]]),
                    )
                for o in rows:
                    wait_m = elapsed_minutes_from_utc(o["pending_at"] or o["created"])
                    await reply(
                        f"🧾 #{ord_no(o)} | {o['jalali_day'] or '-'} | {kind_fa(o['kind'])}\n"
                        f"پنل: {o['username']} | {o['gb']}GB | {money(o['price'])}\n"
                        f"وضعیت: {status_fa(o['status'])} | انتظار: {wait_m} دقیقه",
                        reply_markup=order_buttons(o["id"]),
                    )
                return
            if act == "list":
                off = int(args[1])
                res = await panel.admins(offset=off, limit=10)
                rows = [
                    [B(f"{a['username']} ({a['status']})", callback_data=f"m:view:{a['id']}")]
                    for a in res["admins"]
                    if not (a.get("role") or {}).get("is_owner")
                ]
                nav = (
                    ([B("قبلی", callback_data=f"a:list:{off - 10}")] if off else [])
                    + ([B("بعدی", callback_data=f"a:list:{off + 10}")] if off + 10 < res["total"] else [])
                )
                kb = rows + ([nav] if nav else []) + [[btn("🔙 بازگشت", "a:cat:admins")]]
                return await say(f"👥 ادمین‌ها ({res['total']}):", reply_markup=M(kb))

        if key == "m":
            aid = int(args[1])
            a = await panel.by_id(aid)
            d.clear()
            if act in ("reset", "uoff"):
                what = "ریست مصرف" if act == "reset" else "قطع کاربران"
                return await say(
                    f"{what} برای {a['username']} انجام شود؟",
                    reply_markup=M([[btn("بله", f"m:{act}ok:{aid}", "danger"), btn("خیر", f"m:view:{aid}")]]),
                )
            act = {"resetok": "reset", "uoffok": "uoff"}.get(act, act)
            if act in ("add", "tg"):
                d.update(step=act, aid=aid)
                return await say("+50 / -10 / =100 (گیگ)" if act == "add" else "آیدی عددی تلگرام مشتری:", reply_markup=BACK)
            if act == "reset":
                await panel.call("POST", f"/api/admin/by-id/{aid}/reset")
            elif act == "toggle":
                off = a["status"] == "disabled"
                await panel.modify(aid, status="active" if off else "disabled")
            elif act in ("uoff", "uon"):
                op = "disable" if act == "uoff" else "activate"
                await panel.call("POST", f"/api/admin/by-id/{aid}/users/{op}")
                return await say("✅ انجام شد.", reply_markup=M([[btn("🔙 بازگشت", f"m:view:{aid}")]]))
            elif act == "pw":
                p = new_password(a["username"])
                await panel.modify(aid, password=p)
                return await say(
                    f"پسورد جدید:\n<code>{html.escape(p)}</code>",
                    reply_markup=M([[btn("🔙 بازگشت", f"m:view:{aid}")]]),
                    parse_mode="HTML",
                )
            elif act == "rm":
                return await say(
                    f"حذف {a['username']} قطعی است؟",
                    reply_markup=M([[btn("بله، حذف شود", f"m:rmok:{aid}", "danger"), btn("خیر", f"m:view:{aid}")]]),
                )
            elif act == "rmok":
                await panel.call("DELETE", f"/api/admin/by-id/{aid}")
                q("DELETE FROM links WHERE admin_id=?", aid)
                return await say("🗑 حذف شد.", reply_markup=M([[btn("🔙 لیست ادمین‌ها", "a:list:0")]]))
            mb = lambda t, x: btn(t, f"m:{x}:{aid}")
            return await say(
                info(await panel.by_id(aid)),
                reply_markup=M([
                    [mb("📶 تغییر حجم", "add"), mb("♻️ ریست مصرف", "reset")],
                    [mb("⏯ فعال/غیرفعال", "toggle"), mb("🔑 پسورد جدید", "pw")],
                    [mb("⛔ قطع کاربران", "uoff"), mb("✅ وصل کاربران", "uon")],
                    [mb("🔗 اتصال به مشتری", "tg"), mb("🗑 حذف", "rm")],
                    [btn("🔙 لیست ادمین‌ها", "a:list:0")],
                ]),
                parse_mode="HTML",
            )
    finally:
        await ans()


async def on_error(u, c):
    logging.error("error", exc_info=c.error)
    if isinstance(u, Update) and u.effective_chat:
        is_owner = bool(u.effective_user and u.effective_user.id == OWNER)
        msg = (
            f"⚠️ خطا (ادمین): <code>{html.escape(type(c.error).__name__)}: {html.escape(str(c.error)[:300])}</code>"
            if is_owner
            else "⚠️ مشکلی پیش آمد. چند لحظه بعد دوباره تلاش کنید یا از دکمه «☎️ پشتیبانی» پیام بدهید."
        )
        try:
            await c.bot.send_message(u.effective_chat.id, msg, parse_mode="HTML" if is_owner else None)
        except TelegramError:
            pass


# ---------- گروه لاگ و تاپیک‌ها ----------
TOPICS = {
    "receipts": "💳 پرداخت‌ها و رسیدها",
    "orders": "🛒 سفارش‌ها و تمدیدها",
    "payg": "⚡ PAYG و شارژ خودکار",
    "alerts": "⚠️ هشدارها و خطاها",
    "support": "☎️ پشتیبانی",
    "users": "👤 کاربران و ورودها",
}


def get_log_chat_id():
    v = (get("log_chat_id", "") or "").strip()
    return int(v) if v.lstrip("-").isdigit() else None


def get_topic_icon_id(key: str):
    v = (get(f"topic_icon_{key}", "") or "").strip()
    return v if v else None


async def apply_topic_icon(bot, chat_id: int, thread_id: int, key: str):
    icon_id = get_topic_icon_id(key)
    if not icon_id:
        return
    try:
        await bot.edit_forum_topic(
            chat_id=chat_id,
            message_thread_id=thread_id,
            icon_custom_emoji_id=icon_id,
        )
    except Exception as e:
        logging.warning("edit_forum_topic icon %s failed: %s", key, e)


async def ensure_topics(bot, chat_id: int, sync_icons: bool = False):
    mapping = {}
    for key, title in TOPICS.items():
        saved = (get(f"topic_{key}", "") or "").strip()
        if saved.isdigit():
            tid = int(saved)
            mapping[key] = tid
            if sync_icons:
                await apply_topic_icon(bot, chat_id, tid, key)
            continue
        icon_id = get_topic_icon_id(key)
        kwargs = {"chat_id": chat_id, "name": title}
        if icon_id:
            kwargs["icon_custom_emoji_id"] = icon_id
        topic = await bot.create_forum_topic(**kwargs)
        tid = topic.message_thread_id
        put(f"topic_{key}", str(tid))
        mapping[key] = tid
    return mapping


async def log_event(app, key: str, text: str, reply_markup=None, copy_from_chat=None, copy_msg_id=None, parse_mode="HTML"):
    chat_id = get_log_chat_id()
    if not chat_id:
        return
    try:
        topics = await ensure_topics(app.bot, chat_id)
        tid = topics.get(key)
        if copy_from_chat and copy_msg_id:
            await app.bot.copy_message(
                chat_id=chat_id,
                from_chat_id=copy_from_chat,
                message_id=copy_msg_id,
                message_thread_id=tid,
            )
        await app.bot.send_message(
            chat_id=chat_id,
            text=text,
            message_thread_id=tid,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )
    except Exception as e:
        logging.warning("log_event %s failed: %s", key, e)


async def setlog_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not u.effective_user or u.effective_user.id != OWNER:
        return
    chat_id = u.effective_chat.id if u.effective_chat else None
    if c.args:
        try:
            chat_id = int(c.args[0])
        except ValueError:
            return await u.effective_message.reply_text("آیدی گروه باید عددی باشد؛ مثال: /setlog -1001234567890")
    if not chat_id or chat_id >= 0:
        return await u.effective_message.reply_text("این دستور را داخل سوپرگروه دارای Topics بزنید یا آیدی منفی گروه را بدهید.")
    put("log_chat_id", str(chat_id))
    try:
        topics = await ensure_topics(c.bot, chat_id, sync_icons=True)
        txt = "✅ گروه لاگ همگام‌سازی شد:\n" + "\n".join(f"• {TOPICS[k]}: {v}" for k, v in topics.items())
        await u.effective_message.reply_text(txt)
    except Exception as e:
        await u.effective_message.reply_text(f"⚠️ خطا در همگام‌سازی تاپیک‌ها: {e}")


async def broadcast_to_users(app, text: str, reply_markup=None, parse_mode="HTML", exclude_owner=True):
    rows = q("SELECT tg_id FROM users WHERE blocked=0").fetchall()
    sent = 0
    failed = 0
    for r in rows:
        uid = r["tg_id"]
        if exclude_owner and uid == OWNER:
            continue
        try:
            await app.bot.send_message(uid, text, reply_markup=reply_markup, parse_mode=parse_mode)
            sent += 1
        except TelegramError:
            failed += 1
        await asyncio.sleep(0.05)
    return sent, failed


async def ref_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    user = u.effective_user
    if not user:
        return
    row = q("SELECT * FROM referrals WHERE tg_id=?", user.id).fetchone()
    if not row:
        code = generate_ref_code(user.id)
        q("INSERT OR IGNORE INTO referrals(tg_id, ref_code) VALUES(?,?)", user.id, code)
        row = q("SELECT * FROM referrals WHERE tg_id=?", user.id).fetchone()
    cnt = q("SELECT COUNT(*) FROM referrals WHERE invited_by=?", user.id).fetchone()[0]
    bot_me = await c.bot.get_me()
    link_url = f"https://t.me/{bot_me.username}?start=ref_{row['ref_code']}"
    msg = rtl(
        f"🤝 <b>سیستم معرفی و زیرمجموعه‌گیری</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"🎟 کد دعوت شما: <code>{html.escape(str(row['ref_code']))}</code>\n"
        f"👥 تعداد دعوت‌شده‌ها: <b>{cnt}</b>\n"
        f"💰 پاداش کسب‌شده: <b>{money(row['bonus_earned'] or 0)}</b>\n"
        f"🔗 لینک اختصاصی:\n<code>{html.escape(link_url)}</code>"
    )
    await u.message.reply_text(msg, parse_mode="HTML")


async def health_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not u.effective_user or u.effective_user.id != OWNER:
        return
    await u.message.reply_text(
        f"{format_health_report(db, BOT_VERSION)}\n━━━━━━━━━━━━━━\n{html.escape(integrity_badge())}",
        parse_mode="HTML",
    )


async def about_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not u.effective_user:
        return
    txt = (
        f"ℹ️ <b>درباره {html.escape(PROJECT_NAME)}</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"🏷 برند فروشگاه: <b>{html.escape(BRAND_NAME)}</b>\n"
        f"📦 نسخه: <code>v{html.escape(BOT_VERSION)}</code>\n"
        f"👨‍💻 سازنده: <b>{html.escape(PROJECT_AUTHOR)}</b>\n"
        f"📣 کانال رسمی: @{html.escape(PROJECT_CHANNEL)}\n"
        f"📜 مجوز: {html.escape(PROJECT_LICENSE)}\n"
        f"━━━━━━━━━━━━━━\n"
        f"{html.escape(integrity_badge())}"
    )
    await u.message.reply_text(txt, parse_mode="HTML")


async def payg_cmd(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if not u.effective_user or u.effective_user.id != OWNER:
        return
    txt, kb = render_payg_admin()
    await u.message.reply_text(txt, reply_markup=kb, parse_mode="HTML")


from backpack_handlers import register_backpack_handlers, start_watchdog_if_enabled

def main():
    b = Application.builder().token(TOKEN).post_init(post_init).post_shutdown(post_shutdown)
    if PROXY:
        b = b.proxy(PROXY).get_updates_proxy(PROXY)
    app = b.build()
    private = filters.ChatType.PRIVATE
    app.add_handler(TypeHandler(Update, gate), group=-1)
    app.add_handler(CommandHandler("start", start, filters=private))
    app.add_handler(CommandHandler("setlog", setlog_cmd))
    app.add_handler(CommandHandler("setsupport", setsupport_cmd, filters=private))
    app.add_handler(CommandHandler("ref", ref_cmd, filters=private))
    app.add_handler(CommandHandler("health", health_cmd, filters=private))
    app.add_handler(CommandHandler("payg", payg_cmd, filters=private))
    app.add_handler(CommandHandler("about", about_cmd, filters=private))
    app.add_handler(MessageHandler(private & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_error_handler(on_error)
    register_backpack_handlers(app)
    app.run_polling()


if __name__ == "__main__":
    main()

# Bot implementation documentation
