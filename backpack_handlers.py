"""Telegram inline UI handlers for the AMOZA Backpack module."""

import asyncio
import html
import logging
import re
import time
from typing import Awaitable, Callable, Dict, Optional

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.error import BadRequest, TelegramError
from telegram.ext import Application, ApplicationHandlerStop, CallbackQueryHandler, ContextTypes, MessageHandler, filters

import backpack_ssh as bp

logger = logging.getLogger("amoza.backpack")
_PENDING: Dict[int, Dict[str, str]] = {}
_MON_TASK: Optional[asyncio.Task] = None
_LOG_CB: Optional[Callable[[Application, str, str], Awaitable[None]]] = None
_LAST_ALERT_TS: Dict[str, float] = {}
_SLOW_STRIKES: Dict[str, int] = {}
RLM = "\u200f"
SEP = "━━━━━━━━━━━━━━"


def _rtl(text: str) -> str:
    tag_re = re.compile(r"(<[^>]+>)")
    word_re = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_./:-]{1,30})(?![A-Za-z0-9_])")
    out, in_raw = [], False
    for ln in str(text).splitlines():
        if "<pre>" in ln:
            in_raw = True
        if not ln.strip():
            out.append("")
        elif in_raw:
            out.append(ln)
        else:
            parts = tag_re.split(ln)
            buf = []
            in_code = False
            for part in parts:
                if not part:
                    continue
                if part.startswith("<") and part.endswith(">"):
                    low = part.lower()
                    if low.startswith("<code"):
                        in_code = True
                    elif low.startswith("</code"):
                        in_code = False
                    buf.append(part)
                elif in_code:
                    buf.append(part)
                else:
                    buf.append(word_re.sub(lambda m: f"{RLM}{m.group(1)}{RLM}", part))
            out.append(f"{RLM}{''.join(buf)}")
        if "</pre>" in ln:
            in_raw = False
    return "\n".join(out)

def _lbl(sk: str) -> str:
    return "ایران" if sk == "iran" else "خارج"


def _flag(sk: str) -> str:
    return "🇮🇷" if sk == "iran" else "🌍"


async def _edit(query, text: str, kb: Optional[M] = None) -> None:
    try:
        await query.edit_message_text(_rtl(text), reply_markup=kb, parse_mode="HTML")
    except BadRequest as e:
        if "not modified" not in str(e).lower():
            logger.warning("Backpack edit BadRequest: %s", e)


def _kb_main() -> M:
    return M([
        [B("📊 وضعیت زنده", callback_data="bp:sys:status"), B("⚡ پینگ و سرعت", callback_data="bp:sys:speed")],
        [B("🔌 تست اتصال", callback_data="bp:test:all"), B("⚙️ تنظیمات و اتصال", callback_data="bp:cfg:menu")],
        [B("🔄 ری‌استارت تانل", callback_data="bp:ask:tunnel")],
        [B("📜 لاگ ایران", callback_data="bp:logs:iran"), B("📜 لاگ خارج", callback_data="bp:logs:kharej")],
        [B("🔙 بازگشت", callback_data="a:home")],
    ])


def _kb_cfg() -> M:
    return M([
        [B("🇮🇷 اتصال ایران", callback_data="bp:conn:iran"), B("🌍 اتصال خارج", callback_data="bp:conn:kharej")],
        [B("⚙️ سرویس ایران", callback_data="bp:srv:iran"), B("⚙️ سرویس خارج", callback_data="bp:srv:kharej")],
        [B("🔑 کلید SSH", callback_data="bp:sys:key"), B("🚨 هشدارها", callback_data="bp:al:menu")],
        [B("📖 راهنما", callback_data="bp:sys:guide"), B("🔙 بازگشت", callback_data="bp:sys:menu")],
    ])


def _kb_alerts(cfg: dict) -> M:
    al = cfg["alerts"]
    en_txt = "🟢 پایش: روشن" if al.get("enabled") else "🔴 پایش: خاموش"
    rd_txt = "🟢 ری‌استارت خودکار هنگام قطعی سرویس: روشن" if al.get("auto_restart_down") else "🔴 ری‌استارت خودکار هنگام قطعی سرویس: خاموش"
    rs_icon = "🟢" if al.get("auto_restart_slow") else "🔴"
    iv = al.get("interval", 60)
    cd = al.get("cooldown", 300)
    return M([
        [B(en_txt, callback_data="bp:al:toggle:enabled")],
        [B(rd_txt, callback_data="bp:al:toggle:auto_restart_down")],
        [B(f"{rs_icon} ری‌استارت خودکار هنگام کندی سرویس: {'روشن' if al.get('auto_restart_slow') else 'خاموش'}", callback_data="bp:al:slowmenu")],
        [B(f"⏱ بازه: {iv}s", callback_data="bp:al:edit:interval"), B(f"🔕 کول‌داون: {cd}s", callback_data="bp:al:edit:cooldown")],
        [B("🔙 بازگشت", callback_data="bp:cfg:menu")],
    ])


def _kb_slow(cfg: dict) -> M:
    al = cfg["alerts"]
    rs_txt = "🟢 ری‌استارت خودکار هنگام کندی سرویس: روشن" if al.get("auto_restart_slow") else "🔴 ری‌استارت خودکار هنگام کندی سرویس: خاموش"
    dl = al.get("min_dl_kbps", 0)
    ul = al.get("min_ul_kbps", 0)
    act = al.get("min_active_kbps", 50)
    stk = al.get("slow_strikes", 2)
    pg = al.get("max_ping_ms", 0)
    return M([
        [B(rs_txt, callback_data="bp:al:toggle:auto_restart_slow")],
        [B(f"⬇️ حداقل دانلود: {dl or 'خاموش'}", callback_data="bp:al:edit:min_dl_kbps"), B(f"⬆️ حداقل آپلود: {ul or 'خاموش'}", callback_data="bp:al:edit:min_ul_kbps")],
        [B(f"📊 ترافیک فعال: {act} KB/s", callback_data="bp:al:edit:min_active_kbps"), B(f"🔁 تکرار پیاپی: {stk}", callback_data="bp:al:edit:slow_strikes")],
        [B(f"📶 حداکثر پینگ: {pg or 'خاموش'}", callback_data="bp:al:edit:max_ping_ms")],
        [B("🔙 بازگشت به هشدارها", callback_data="bp:al:menu")],
    ])

def _kb_step2(sk: str) -> M:
    return M([
        [B("✅ تأیید (پورت 22 و root)", callback_data=f"bp:done:{sk}")],
        [B("🔢 تغییر پورت", callback_data=f"bp:port:{sk}"), B("👤 تغییر یوزر", callback_data=f"bp:user:{sk}")],
        [B("🔙 بازگشت به تنظیمات", callback_data="bp:cfg:menu")],
    ])


def _txt_main(cfg: dict, note: str = "") -> str:
    ir, kh, al = cfg["servers"]["iran"], cfg["servers"]["kharej"], cfg["alerts"]
    mon = "🟢 روشن" if al.get("enabled") else "🔴 خاموش"
    lines = [
        "🛠 <b>مدیریت تونل (Backpack)</b>",
        SEP,
        f"• 🇮🇷 ایران: <code>{html.escape(ir.get('host') or '-')}</code> | <code>{html.escape(ir.get('service') or '-')}</code>",
        f"• 🌍 خارج: <code>{html.escape(kh.get('host') or '-')}</code> | <code>{html.escape(kh.get('service') or '-')}</code>",
        f"• 🚨 پایش و هشدارها: <b>{mon}</b> ({al.get('interval', 60)} ثانیه)",
        SEP,
    ]
    lines.append(note if note else "👇 از دکمه‌های شیشه‌ای زیر استفاده کنید:")
    return "\n".join(lines)


def _txt_cfg(cfg: dict, note: str = "") -> str:
    ir, kh, al = cfg["servers"]["iran"], cfg["servers"]["kharej"], cfg["alerts"]
    mon = "🟢 روشن" if al.get("enabled") else "🔴 خاموش"
    lines = [
        "⚙️ <b>تنظیمات و اتصال Backpack</b>",
        SEP,
        f"• 🇮🇷 ایران: <code>{html.escape(ir.get('host') or '-')}</code> ({ir.get('port', 22)} / <code>{html.escape(ir.get('user', 'root'))}</code>)",
        f"• سرویس ایران: <code>{html.escape(ir.get('service') or '-')}</code>",
        f"• 🌍 خارج: <code>{html.escape(kh.get('host') or '-')}</code> ({kh.get('port', 22)} / <code>{html.escape(kh.get('user', 'root'))}</code>)",
        f"• سرویس خارج: <code>{html.escape(kh.get('service') or '-')}</code>",
        f"• 🚨 پایش و هشدارها: <b>{mon}</b>",
        SEP,
    ]
    lines.append(note if note else "👇 از دکمه‌های شیشه‌ای زیر تنظیم کنید:")
    return "\n".join(lines)


def _txt_alerts(cfg: dict, note: str = "") -> str:
    al = cfg["alerts"]
    dl = f"{al['min_dl_kbps']} KB/s" if al.get("min_dl_kbps") else "خاموش"
    ul = f"{al['min_ul_kbps']} KB/s" if al.get("min_ul_kbps") else "خاموش"
    pg = f"{al['max_ping_ms']} ms" if al.get("max_ping_ms") else "خاموش"
    lines = [
        "🚨 <b>هشدارها و کنترل تانل</b>",
        SEP,
        f"• وضعیت پایش: <b>{'🟢 روشن' if al.get('enabled') else '🔴 خاموش'}</b>",
        f"• بازه بررسی: <b>{al.get('interval', 60)} ثانیه</b> | کول‌داون: <b>{al.get('cooldown', 300)} ثانیه</b>",
        f"• ری‌استارت خودکار هنگام قطعی سرویس (غیر از active): <b>{'روشن' if al.get('auto_restart_down') else 'خاموش'}</b>",
        f"• ری‌استارت خودکار هنگام کندی سرویس: <b>{'روشن' if al.get('auto_restart_slow') else 'خاموش'}</b>",
        f"• آستانه‌ها: دانلود <b>{dl}</b> | آپلود <b>{ul}</b> | پینگ <b>{pg}</b>",
        SEP,
    ]
    lines.append(note if note else "👇 برای تنظیم آستانه سرعت، ترافیک فعال و پینگ وارد «تنظیمات ری‌استارت خودکار هنگام کندی سرویس» شوید.")
    return "\n".join(lines)


def _txt_slow(cfg: dict, note: str = "") -> str:
    al = cfg["alerts"]
    dl = f"{al['min_dl_kbps']} KB/s" if al.get("min_dl_kbps") else "خاموش"
    ul = f"{al['min_ul_kbps']} KB/s" if al.get("min_ul_kbps") else "خاموش"
    pg = f"{al['max_ping_ms']} ms" if al.get("max_ping_ms") else "خاموش"
    act = al.get("min_active_kbps", 50)
    stk = al.get("slow_strikes", 2)
    lines = [
        "🐢 <b>ری‌استارت خودکار هنگام کندی سرویس:</b>",
        SEP,
        "• تا وقتی مجموع دانلود+آپلود زیر <b>ترافیک فعال</b> باشد و پینگ عادی باشد، سیستم تانل را کم‌مصرف می‌داند و ری‌استارت نمی‌کند.",
        "• هشدار/ری‌استارت فقط بعد از تعداد مشخص <b>تکرار پیاپی</b> کندی اجرا می‌شود.",
        SEP,
        f"• ری‌استارت خودکار هنگام کندی سرویس: <b>{'🟢 روشن' if al.get('auto_restart_slow') else '🔴 خاموش'}</b>",
        f"• حداقل دانلود: <b>{dl}</b> | حداقل آپلود: <b>{ul}</b>",
        f"• ترافیک فعال: <b>{act} KB/s</b> | تکرار پیاپی: <b>{stk} بار</b>",
        f"• حداکثر پینگ ایران↔خارج: <b>{pg}</b>",
        SEP,
    ]
    if note:
        lines.append(note)
    return "\n".join(lines)

def _txt_step2(sk: str, srv: dict, note: str = "") -> str:
    lines = [
        f"🔗 <b>تنظیم اتصال {_flag(sk)} {_lbl(sk)} (مرحله ۲ از ۲)</b>",
        SEP,
        f"• IP: <code>{html.escape(srv.get('host') or '-')}</code>",
        f"• پورت: <b>{srv.get('port', 22)}</b>",
        f"• یوزر: <code>{html.escape(srv.get('user', 'root'))}</code>",
        f"• سرویس: <code>{html.escape(srv.get('service') or 'تشخیص داده نشد')}</code>",
        SEP,
    ]
    lines.append(note if note else "در صورت پیش‌فرض بودن (پورت 22 و یوزر root)، روی تأیید بزنید.")
    return "\n".join(lines)


def _txt_guide() -> str:
    return (
        "📖 <b>راهنمای سریع اتصال SSH و Backpack</b>\n"
        f"{SEP}\n"
        "۱. در «تنظیمات و اتصال» روی <b>🔑 کلید SSH</b> بزنید تا کلید خودکار ساخته شود.\n"
        "۲. دستور یک‌خطی نمایش‌داده‌شده را یک‌بار در ترمینال <b>سرور ایران</b> و <b>سرور خارج</b> بزنید.\n"
        "۳. با «اتصال ایران» و «اتصال خارج» فقط IP سرورها را بفرستید؛ سرویس <code>backpack-*</code> خودکار تشخیص داده می‌شود.\n"
        "۴. اگر پورت SSH شما 22 نیست، در مرحله ۲ پورت را تغییر دهید.\n"
        "۵. در منوی اصلی «🔌 تست اتصال» و «⚡ پینگ و سرعت» را بزنید تا ارتباط تأیید شود.\n"
        "۶. برای هشدار و ری‌استارت خودکار، بخش <b>🚨 هشدارها</b> را فعال کنید."
    )


async def handle_backpack_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if not q or not q.data:
        return
    uid = q.from_user.id if q.from_user else None
    logger.info("Backpack cb from %s: %s", uid, q.data)
    if not bp.is_admin(uid):
        await q.answer("⛔ دسترسی ندارید.", show_alert=True)
        return

    data = q.data
    _PENDING.pop(uid, None)
    cfg = bp.load_config()

    try:
        if data == "bp:sys:menu":
            await q.answer()
            await _edit(q, _txt_main(cfg), _kb_main())
        elif data == "bp:cfg:menu":
            await q.answer()
            await _edit(q, _txt_cfg(cfg), _kb_cfg())
        elif data == "bp:sys:guide":
            await q.answer()
            await _edit(q, _txt_guide(), M([[B("🔑 رفتن به کلید SSH", callback_data="bp:sys:key")], [B("🔙 بازگشت به تنظیمات", callback_data="bp:cfg:menu")]]))
        elif data == "bp:sys:status":
            await q.answer("در حال بررسی...")
            (ir_ok, ir_st), (kh_ok, kh_st) = await asyncio.gather(
                bp.get_service_status("iran"), bp.get_service_status("kharej")
            )
            note = (
                "📊 <b>وضعیت زنده</b>\n"
                f"• {'🟢' if ir_ok else '🔴'} ایران: <code>{html.escape(ir_st)}</code>\n"
                f"• {'🟢' if kh_ok else '🔴'} خارج: <code>{html.escape(kh_st)}</code>"
            )
            await _edit(q, _txt_main(cfg, note), _kb_main())
        elif data == "bp:sys:speed":
            await q.answer("در حال اندازه‌گیری پینگ و سرعت...")
            (
                (i2k_ok, _, i2k),
                (k2i_ok, _, k2i),
                (ir_s_ok, ir_s),
                (kh_s_ok, kh_s),
            ) = await asyncio.gather(
                bp.ping_between("iran", "kharej"),
                bp.ping_between("kharej", "iran"),
                bp.get_live_speed("iran"),
                bp.get_live_speed("kharej"),
            )
            note = (
                "⚡ <b>پینگ و سرعت لحظه‌ای</b>\n"
                f"• {'🟢' if i2k_ok else '🔴'} ایران ← خارج: <code>{html.escape(i2k)}</code>\n"
                f"• {'🟢' if k2i_ok else '🔴'} خارج ← ایران: <code>{html.escape(k2i)}</code>\n"
                f"• {'🟢' if ir_s_ok else '🔴'} سرعت ایران: <code>{html.escape(ir_s)}</code>\n"
                f"• {'🟢' if kh_s_ok else '🔴'} سرعت خارج: <code>{html.escape(kh_s)}</code>"
            )
            await _edit(q, _txt_main(cfg, note), _kb_main())
        elif data == "bp:test:all":
            await q.answer("در حال تست اتصال...")
            (ir_ok, ir_out), (kh_ok, kh_out) = await asyncio.gather(
                bp.test_connection("iran"), bp.test_connection("kharej")
            )
            note = (
                "🔌 <b>نتیجه تست اتصال</b>\n"
                f"• {'🟢' if ir_ok else '🔴'} ایران: <code>{html.escape(ir_out[:180])}</code>\n"
                f"• {'🟢' if kh_ok else '🔴'} خارج: <code>{html.escape(kh_out[:180])}</code>"
            )
            await _edit(q, _txt_main(cfg, note), _kb_main())
        elif data.startswith("bp:ask:"):
            await q.answer()
            kb = M([[B("✅ بله، ری‌استارت تانل", callback_data="bp:do:tunnel"), B("خیر", callback_data="bp:sys:menu")]])
            await _edit(q, "⚠️ <b>ری‌استارت تانل</b> (سرویس‌های ایران و خارج هم‌زمان) انجام شود؟", kb)
        elif data.startswith("bp:do:"):
            await q.answer("در حال ری‌استارت تانل...")
            ok, out = await bp.restart_tunnel()
            note = f"{'🟢' if ok else '🔴'} <b>ری‌استارت تانل:</b>\n<code>{html.escape(out[:300])}</code>"
            await _edit(q, _txt_main(cfg, note), _kb_main())
        elif data.startswith("bp:logs:"):
            sk = data.split(":")[2]
            await q.answer("در حال دریافت لاگ...")
            ok, out = await bp.get_service_logs(sk, lines=20)
            hdr = f"📜 <b>لاگ اخیر {_lbl(sk)}</b>" if ok else f"❌ <b>خطا در دریافت لاگ {_lbl(sk)}</b>"
            kb = M([[B("🔙 بازگشت", callback_data="bp:sys:menu")]])
            await _edit(q, f"{hdr}\n{SEP}\n<pre>{html.escape(out[-3000:])}</pre>", kb)
        elif data == "bp:sys:key":
            await q.answer("کلید آماده شد")
            ok, oneliner = bp.get_install_oneliner()
            ok_pub, pub = bp.ensure_ssh_key()
            if not ok or not ok_pub:
                await _edit(q, _txt_cfg(cfg, f"❌ خطای کلید SSH:\n<code>{html.escape(oneliner)}</code>"), _kb_cfg())
                return
            kb = M([
                [B("🗑 ابطال کلید (Revoke)", callback_data="bp:key:revoke_ask"), B("📖 راهنما", callback_data="bp:sys:guide")],
                [B("🔙 بازگشت به تنظیمات", callback_data="bp:cfg:menu")],
            ])
            await _edit(
                q,
                f"🔑 <b>کلید عمومی SSH (خودکار ساخته شد)</b>\n{SEP}\n"
                f"<code>{html.escape(pub)}</code>\n\n"
                "این دستور را روی <b>سرور ایران</b> و <b>سرور خارج</b> اجرا کنید:\n"
                f"<code>{html.escape(oneliner)}</code>",
                kb,
            )
        elif data == "bp:key:revoke_ask":
            await q.answer()
            kb = M([
                [B("✅ بله، باطل و حذف شود", callback_data="bp:key:revoke_do"), B("خیر", callback_data="bp:sys:key")],
            ])
            await _edit(
                q,
                f"⚠️ <b>ابطال کلید SSH (Revoke)</b>\n{SEP}\n"
                "با تأیید، کلید عمومی فعلی از سرورهای ایران و خارج (در صورت دسترسی) حذف شده و جفت کلید روی ربات پاک می‌شود.\n"
                "آیا مطمئن هستید؟",
                kb,
            )
        elif data == "bp:key:revoke_do":
            await q.answer("در حال ابطال کلید...")
            ok, msg = await bp.revoke_ssh_key()
            kb = M([
                [B("🔑 ساخت کلید جدید", callback_data="bp:sys:key")],
                [B("🔙 بازگشت به تنظیمات", callback_data="bp:cfg:menu")],
            ])
            prefix = "" if ok else "❌ "
            await _edit(q, f"{prefix}{msg}", kb)
        elif data.startswith("bp:conn:"):
            sk = data.split(":")[2]
            _PENDING[uid] = {"sk": sk, "field": "host"}
            await q.answer()
            kb = M([
                [B("🗑 حذف این سرور", callback_data=f"bp:clear:{sk}")],
                [B("🔙 بازگشت به تنظیمات", callback_data="bp:cfg:menu")],
            ])
            await _edit(
                q,
                f"🔗 <b>اتصال {_flag(sk)} {_lbl(sk)} (مرحله ۱ از ۲)</b>\n{SEP}\n"
                f"• IP فعلی: <code>{html.escape(cfg['servers'][sk].get('host') or '-')}</code>\n"
                "فقط IP یا دامنه سرور را ارسال کنید (بعد از ارسال، سرویس خودکار تشخیص داده می‌شود):",
                kb,
            )
        elif data.startswith("bp:done:"):
            sk = data.split(":")[2]
            await q.answer("✅ ذخیره شد")
            await _edit(q, _txt_cfg(cfg, f"✅ اتصال {_lbl(sk)} ذخیره شد."), _kb_cfg())
        elif data.startswith("bp:port:"):
            sk = data.split(":")[2]
            _PENDING[uid] = {"sk": sk, "field": "port"}
            await q.answer()
            kb = M([[B("🔙 بازگشت", callback_data=f"bp:step2:{sk}")]])
            await _edit(q, f"🔢 پورت SSH سرور <b>{_lbl(sk)}</b> را بفرستید (پیش‌فرض: <code>22</code>):", kb)
        elif data.startswith("bp:user:"):
            sk = data.split(":")[2]
            _PENDING[uid] = {"sk": sk, "field": "user"}
            await q.answer()
            kb = M([[B("🔙 بازگشت", callback_data=f"bp:step2:{sk}")]])
            await _edit(q, f"👤 نام کاربری SSH سرور <b>{_lbl(sk)}</b> را بفرستید (پیش‌فرض: <code>root</code>):", kb)
        elif data.startswith("bp:step2:"):
            sk = data.split(":")[2]
            await q.answer()
            await _edit(q, _txt_step2(sk, cfg["servers"][sk]), _kb_step2(sk))
        elif data.startswith("bp:srv:"):
            sk = data.split(":")[2]
            _PENDING[uid] = {"sk": sk, "field": "service"}
            await q.answer()
            kb = M([
                [B("🔎 تشخیص خودکار سرویس", callback_data=f"bp:detect:{sk}")],
                [B("🔙 بازگشت به تنظیمات", callback_data="bp:cfg:menu")],
            ])
            await _edit(
                q,
                f"⚙️ <b>سرویس {_flag(sk)} {_lbl(sk)}</b>\n{SEP}\n"
                f"• فعلی: <code>{html.escape(cfg['servers'][sk].get('service') or '-')}</code>\n"
                "تشخیص خودکار را بزنید یا نام سرویس را بفرستید:",
                kb,
            )
        elif data.startswith("bp:detect:"):
            sk = data.split(":")[2]
            await q.answer("در حال تشخیص...")
            ok, _, msg = await bp.detect_service(sk)
            cfg = bp.load_config()
            note = f"✅ سرویس {_lbl(sk)}: <code>{html.escape(msg)}</code>" if ok else f"⚠️ {html.escape(msg)}"
            await _edit(q, _txt_cfg(cfg, note), _kb_cfg())
        elif data.startswith("bp:clear:"):
            sk = data.split(":")[2]
            cfg["servers"][sk].update({"host": "", "port": 22, "user": "root", "service": ""})
            bp.save_config(cfg)
            await q.answer("پاک شد")
            await _edit(q, _txt_cfg(cfg, f"🗑 اطلاعات {_lbl(sk)} پاک شد."), _kb_cfg())
        elif data == "bp:al:menu":
            await q.answer()
            await _edit(q, _txt_alerts(cfg), _kb_alerts(cfg))
        elif data == "bp:al:slowmenu":
            await q.answer()
            await _edit(q, _txt_slow(cfg), _kb_slow(cfg))
        elif data.startswith("bp:al:toggle:"):
            k = data.split(":")[3]
            if k in ("enabled", "auto_restart_down", "auto_restart_slow"):
                cfg["alerts"][k] = not bool(cfg["alerts"].get(k))
                bp.save_config(cfg)
                if k == "enabled" and cfg["alerts"][k]:
                    start_watchdog_if_enabled(context.application)
                await q.answer("✅ تغییر کرد")
            if k == "auto_restart_slow":
                await _edit(q, _txt_slow(cfg), _kb_slow(cfg))
            else:
                await _edit(q, _txt_alerts(cfg), _kb_alerts(cfg))
        elif data.startswith("bp:al:edit:"):
            k = data.split(":")[3]
            prompts = {
                "min_dl_kbps": "⬇️ حداقل سرعت دانلود مجاز را به <b>KB/s</b> بفرستید:",
                "min_ul_kbps": "⬆️ حداقل سرعت آپلود مجاز را به <b>KB/s</b> بفرستید:",
                "max_ping_ms": "📶 حداکثر پینگ مجاز ایران↔خارج را به <b>ms</b> بفرستید:",
                "interval": "⏱ بازه بررسی پایش را به <b>ثانیه</b> بفرستید (حداقل 15):",
                "cooldown": "🔕 فاصله بین دو هشدار تکراری (کول‌داون) را به <b>ثانیه</b> بفرستید (حداقل 30):",
                "min_active_kbps": "📊 حداقل مجموع سرعت (دانلود+آپلود) برای فعال محسوب شدن تانل را به <b>KB/s</b> بفرستید (حداقل 5، پیشنهاد: 50 تا 150):",
                "slow_strikes": "🔁 چند بررسی پیاپی کندی دیده شود تا هشدار/ری‌استارت فعال شود؟ (حداقل 1، پیشنهاد: 2 یا 3):",
            }
            if k in prompts:
                _PENDING[uid] = {"sk": "", "field": f"al:{k}"}
                await q.answer()
                back_cb = "bp:al:slowmenu" if k in ("min_dl_kbps", "min_ul_kbps", "max_ping_ms", "min_active_kbps", "slow_strikes") else "bp:al:menu"
                await _edit(q, prompts[k], M([[B("🔙 بازگشت", callback_data=back_cb)]]))
    except Exception:
        logger.exception("Backpack callback error for %s", data)
        await q.answer("⚠️ خطا رخ داد، لاگ را بررسی کنید.", show_alert=True)


async def handle_backpack_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, user = update.effective_message, update.effective_user
    if not msg or not user or user.id not in _PENDING:
        return
    if not bp.is_admin(user.id):
        _PENDING.pop(user.id, None)
        return

    state = _PENDING.pop(user.id)
    val = (msg.text or "").strip()
    cfg = bp.load_config()
    sk, field = state["sk"], state["field"]

    if field.startswith("al:"):
        k = field.split(":", 1)[1]
        min_v = 15 if k == "interval" else (30 if k == "cooldown" else (5 if k == "min_active_kbps" else (1 if k == "slow_strikes" else 0)))
        if not val.isdigit() or int(val) < min_v:
            _PENDING[user.id] = state
            await msg.reply_text(_rtl(f"⚠️ لطفاً عدد صحیح (حداقل {min_v}) ارسال کنید."))
            raise ApplicationHandlerStop
        cfg["alerts"][k] = int(val)
        bp.save_config(cfg)
        if k in ("min_dl_kbps", "min_ul_kbps", "max_ping_ms", "min_active_kbps", "slow_strikes"):
            await msg.reply_text(_rtl(_txt_slow(cfg, "✅ مقدار جدید ذخیره شد.")), reply_markup=_kb_slow(cfg), parse_mode="HTML")
        else:
            await msg.reply_text(_rtl(_txt_alerts(cfg, "✅ مقدار جدید ذخیره شد.")), reply_markup=_kb_alerts(cfg), parse_mode="HTML")
        raise ApplicationHandlerStop

    if field == "host":
        if not val or " " in val:
            _PENDING[user.id] = state
            await msg.reply_text(_rtl("⚠️ IP یا دامنه نامعتبر است."))
            raise ApplicationHandlerStop
        cfg["servers"][sk].update({"host": val, "port": 22, "user": "root"})
        bp.save_config(cfg)
        ok_det, _, det_msg = await bp.detect_service(sk)
        cfg = bp.load_config()
        note = (
            f"✅ IP ذخیره و سرویس خودکار تشخیص داده شد: <code>{html.escape(det_msg)}</code>"
            if ok_det
            else f"✅ IP ذخیره شد.\n⚠️ تشخیص خودکار سرویس ناموفق بود: <code>{html.escape(det_msg[:120])}</code>"
        )
        await msg.reply_text(_rtl(_txt_step2(sk, cfg["servers"][sk], note)), reply_markup=_kb_step2(sk), parse_mode="HTML")
        raise ApplicationHandlerStop

    if field == "port":
        if not val.isdigit() or not (1 <= int(val) <= 65535):
            _PENDING[user.id] = state
            await msg.reply_text(_rtl("⚠️ پورت باید بین 1 تا 65535 باشد."))
            raise ApplicationHandlerStop
        cfg["servers"][sk]["port"] = int(val)
        bp.save_config(cfg)
        await msg.reply_text(_rtl(_txt_step2(sk, cfg["servers"][sk], f"✅ پورت روی {int(val)} ذخیره شد.")), reply_markup=_kb_step2(sk), parse_mode="HTML")
        raise ApplicationHandlerStop

    if field == "user":
        if not val or " " in val:
            _PENDING[user.id] = state
            await msg.reply_text(_rtl("⚠️ نام کاربری نامعتبر است."))
            raise ApplicationHandlerStop
        cfg["servers"][sk]["user"] = val
        bp.save_config(cfg)
        await msg.reply_text(_rtl(_txt_step2(sk, cfg["servers"][sk], f"✅ یوزر روی <code>{html.escape(val)}</code> ذخیره شد.")), reply_markup=_kb_step2(sk), parse_mode="HTML")
        raise ApplicationHandlerStop

    if field == "service":
        cfg["servers"][sk]["service"] = val
        bp.save_config(cfg)
        await msg.reply_text(_rtl(_txt_cfg(cfg, f"✅ سرویس {_lbl(sk)} روی <code>{html.escape(val)}</code> ذخیره شد.")), reply_markup=_kb_cfg(), parse_mode="HTML")
        raise ApplicationHandlerStop


async def _notify_alert(app: Application, key: str, cooldown: int, text: str) -> None:
    now = time.time()
    if (now - _LAST_ALERT_TS.get(key, 0.0)) < cooldown:
        return
    _LAST_ALERT_TS[key] = now
    msg = _rtl(text)
    if _LOG_CB:
        try:
            await _LOG_CB(app, "alerts", msg)
        except Exception as e:
            logger.warning("Backpack alert log_event failed: %s", e)
    for aid in bp.get_all_admin_ids():
        try:
            await app.bot.send_message(aid, msg, parse_mode="HTML")
        except TelegramError:
            pass


async def _monitor_loop(app: Application) -> None:
    while True:
        cfg = bp.load_config()
        al = cfg["alerts"]
        if not al.get("enabled"):
            break
        interval = max(15, int(al.get("interval", 60)))
        cooldown = max(30, int(al.get("cooldown", 300)))
        min_dl = int(al.get("min_dl_kbps", 0))
        min_ul = int(al.get("min_ul_kbps", 0))
        min_active = max(5, int(al.get("min_active_kbps", 50)))
        strikes_needed = max(1, int(al.get("slow_strikes", 2)))
        max_ping = int(al.get("max_ping_ms", 0))
        re_down = bool(al.get("auto_restart_down", True))
        re_slow = bool(al.get("auto_restart_slow", False))
        restarted_this_cycle = False

        ping_bad = False
        ping_txt = "-"
        if max_ping > 0 and cfg["servers"]["iran"].get("host") and cfg["servers"]["kharej"].get("host"):
            p_ok, p_ms, p_txt = await bp.ping_between("iran", "kharej")
            ping_txt = p_txt
            ping_bad = (not p_ok) or (p_ms is not None and p_ms > max_ping)
            if ping_bad:
                extra = ""
                if re_slow and not restarted_this_cycle:
                    r_ok, r_out = await bp.restart_tunnel()
                    restarted_this_cycle = True
                    extra = f"\n• ری‌استارت تانل: {'🟢 موفق' if r_ok else '🔴 ناموفق'} (<code>{html.escape(r_out[:160])}</code>)"
                await _notify_alert(
                    app, "ping:i2k", cooldown,
                    f"📶 <b>هشدار پینگ ایران ← خارج</b>\n{SEP}\n"
                    f"• پینگ فعلی: <code>{html.escape(p_txt)}</code>\n"
                    f"• حداکثر مجاز: <code>{max_ping} ms</code>{extra}"
                )

        for sk in ("iran", "kharej"):
            srv = cfg["servers"].get(sk, {})
            if not srv.get("host") or not srv.get("service"):
                continue
            ok, st = await bp.get_service_status(sk)
            if not ok:
                _SLOW_STRIKES[sk] = 0
                extra = "ری‌استارت تانل خاموش است."
                if re_down:
                    if not restarted_this_cycle:
                        r_ok, r_out = await bp.restart_tunnel()
                        restarted_this_cycle = True
                        extra = f"ری‌استارت تانل: {'🟢 موفق' if r_ok else '🔴 ناموفق'} (<code>{html.escape(r_out[:160])}</code>)"
                    else:
                        extra = "ری‌استارت تانل در همین چرخه انجام شد."
                await _notify_alert(
                    app, f"down:{sk}", cooldown,
                    f"🚨 <b>قطع سرویس Backpack ({_flag(sk)} {_lbl(sk)})</b>\n{SEP}\n"
                    f"• وضعیت: <code>{html.escape(st)}</code>\n• {extra}"
                )
                continue

            if min_dl > 0 or min_ul > 0:
                s_ok, dl_kb, ul_kb, s_txt = await bp.get_live_speed_raw(sk)
                if not s_ok:
                    continue
                total_kb = dl_kb + ul_kb
                has_active_load = total_kb >= min_active
                speed_low = (min_dl > 0 and dl_kb < min_dl) or (min_ul > 0 and ul_kb < min_ul)
                if speed_low and (has_active_load or ping_bad):
                    _SLOW_STRIKES[sk] = _SLOW_STRIKES.get(sk, 0) + 1
                    if _SLOW_STRIKES[sk] >= strikes_needed:
                        _SLOW_STRIKES[sk] = 0
                        reason = (
                            f"افت سرعت روی ترافیک فعال (≥{min_active} KB/s)"
                            if has_active_load
                            else f"افت سرعت همراه با پینگ بالا ({ping_txt})"
                        )
                        extra = ""
                        if re_slow:
                            if not restarted_this_cycle:
                                r_ok, r_out = await bp.restart_tunnel()
                                restarted_this_cycle = True
                                extra = f"\n• ری‌استارت تانل: {'🟢 موفق' if r_ok else '🔴 ناموفق'} (<code>{html.escape(r_out[:160])}</code>)"
                            else:
                                extra = "\n• ری‌استارت تانل در همین چرخه انجام شد."
                        await _notify_alert(
                            app, f"speed:{sk}", cooldown,
                            f"⚠️ <b>افت سرعت ({_flag(sk)} {_lbl(sk)})</b>\n{SEP}\n"
                            f"• دلیل: {reason}\n"
                            f"• سرعت فعلی: <code>{html.escape(s_txt)}</code>\n"
                            f"• حداقل مجاز: ↓ {min_dl} KB/s | ↑ {min_ul} KB/s{extra}"
                        )
                else:
                    _SLOW_STRIKES[sk] = 0

        await asyncio.sleep(interval)

def start_watchdog_if_enabled(
    app: Application,
    log_cb: Optional[Callable[[Application, str, str], Awaitable[None]]] = None,
) -> None:
    global _MON_TASK, _LOG_CB
    if log_cb is not None:
        _LOG_CB = log_cb
    if not bp.load_config()["alerts"].get("enabled") or (_MON_TASK and not _MON_TASK.done()):
        return
    try:
        _MON_TASK = asyncio.get_running_loop().create_task(_monitor_loop(app))
        app.bot_data["tunnel_watch"] = _MON_TASK
    except RuntimeError:
        pass


def register_backpack_handlers(app: Application) -> None:
    app.add_handler(CallbackQueryHandler(handle_backpack_callback, pattern=r"^bp:"), group=-2)
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, handle_backpack_text), group=-2)
    logger.info("Backpack handlers registered on group=-2.")
