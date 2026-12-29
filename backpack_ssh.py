"""SSH management, Iran<->Kharej ping, live speed, and tunnel alerts config."""

import asyncio
import json
import os
import re
import shlex
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "backpack_config.json"
ENV_PATH = BASE_DIR / ".env"
SSH_DIR = BASE_DIR / ".ssh"
PRIVATE_KEY = SSH_DIR / "id_ed25519"
PUBLIC_KEY = SSH_DIR / "id_ed25519.pub"

DEFAULT_ALERTS: Dict[str, Any] = {
    "enabled": False,
    "interval": 60,
    "cooldown": 300,
    "auto_restart_down": True,
    "auto_restart_slow": False,
    "min_dl_kbps": 0,
    "min_ul_kbps": 0,
    "max_ping_ms": 0,
    "min_active_kbps": 50,
    "slow_strikes": 2,
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "admin_ids": [],
    "alerts": deepcopy(DEFAULT_ALERTS),
    "servers": {
        "iran": {"label": "ایران", "host": "", "port": 22, "user": "root", "service": ""},
        "kharej": {"label": "خارج", "host": "", "port": 22, "user": "root", "service": ""},
    },
}

SERVICE_IGNORE_RE = re.compile(r"(monitor|webui|proxy)", re.IGNORECASE)


def _safe_int(val: Any, default: int, low: int = 0) -> int:
    try:
        n = int(float(str(val).strip()))
        return max(low, n)
    except (TypeError, ValueError):
        return default


def _merge_defaults(data: Dict[str, Any]) -> Dict[str, Any]:
    cfg = deepcopy(DEFAULT_CONFIG)
    if not isinstance(data, dict):
        return cfg
    if isinstance(data.get("admin_ids"), list):
        cfg["admin_ids"] = sorted({int(x) for x in data["admin_ids"] if str(x).isdigit()})

    # مهاجرت تنظیمات قدیمی واچ‌داگ به alerts
    raw_alerts = data.get("alerts") if isinstance(data.get("alerts"), dict) else {}
    if not raw_alerts and ("watchdog_enabled" in data or "watchdog_interval" in data):
        cfg["alerts"]["enabled"] = bool(data.get("watchdog_enabled", False))
        cfg["alerts"]["interval"] = _safe_int(data.get("watchdog_interval", 60), 60, 15)
    else:
        cfg["alerts"]["enabled"] = bool(raw_alerts.get("enabled", False))
        cfg["alerts"]["interval"] = _safe_int(raw_alerts.get("interval", 60), 60, 15)
        cfg["alerts"]["cooldown"] = _safe_int(raw_alerts.get("cooldown", 300), 300, 30)
        cfg["alerts"]["auto_restart_down"] = bool(raw_alerts.get("auto_restart_down", True))
        cfg["alerts"]["auto_restart_slow"] = bool(raw_alerts.get("auto_restart_slow", False))
        cfg["alerts"]["min_dl_kbps"] = _safe_int(raw_alerts.get("min_dl_kbps", 0), 0, 0)
        cfg["alerts"]["min_ul_kbps"] = _safe_int(raw_alerts.get("min_ul_kbps", 0), 0, 0)
        cfg["alerts"]["max_ping_ms"] = _safe_int(raw_alerts.get("max_ping_ms", 0), 0, 0)
        cfg["alerts"]["min_active_kbps"] = _safe_int(raw_alerts.get("min_active_kbps", 50), 50, 5)
        cfg["alerts"]["slow_strikes"] = _safe_int(raw_alerts.get("slow_strikes", 2), 2, 1)

    servers = data.get("servers", {})
    if isinstance(servers, dict):
        for key in ("iran", "kharej"):
            srv = servers.get(key, {})
            if not isinstance(srv, dict):
                continue
            cfg["servers"][key]["host"] = str(srv.get("host", "")).strip()
            port = _safe_int(srv.get("port", 22), 22, 1)
            cfg["servers"][key]["port"] = port if port <= 65535 else 22
            cfg["servers"][key]["user"] = str(srv.get("user", "root")).strip() or "root"
            cfg["servers"][key]["service"] = str(srv.get("service", "")).strip()
    return cfg


def load_config() -> Dict[str, Any]:
    if not CONFIG_PATH.exists():
        cfg = deepcopy(DEFAULT_CONFIG)
        save_config(cfg)
        return cfg
    try:
        return _merge_defaults(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except Exception:
        return deepcopy(DEFAULT_CONFIG)


def save_config(cfg: Dict[str, Any]) -> None:
    clean = _merge_defaults(cfg)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CONFIG_PATH.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, CONFIG_PATH)


def _read_env_admin_ids() -> List[int]:
    ids: List[int] = []
    raw_sources: List[str] = []
    for k in ("ADMIN_IDS", "OWNER_ID"):
        v = os.getenv(k, "")
        if v:
            raw_sources.append(v)
    if ENV_PATH.exists():
        try:
            for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() in ("ADMIN_IDS", "OWNER_ID"):
                    raw_sources.append(v.strip().strip('"').strip("'"))
        except Exception:
            pass
    for src in raw_sources:
        for part in re.split(r"[\s,;]+", src):
            if part.isdigit() and int(part) not in ids:
                ids.append(int(part))
    return ids


def get_all_admin_ids() -> List[int]:
    return sorted(set(load_config().get("admin_ids", [])) | set(_read_env_admin_ids()))


def is_admin(user_id: Optional[int]) -> bool:
    if user_id is None:
        return False
    return int(user_id) in get_all_admin_ids()


def ensure_ssh_key() -> Tuple[bool, str]:
    try:
        SSH_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(SSH_DIR, 0o700)
        if not PRIVATE_KEY.exists():
            res = subprocess.run(
                ["ssh-keygen", "-t", "ed25519", "-N", "", "-C", "amoza-backpack", "-f", str(PRIVATE_KEY)],
                capture_output=True, text=True, timeout=15,
            )
            if res.returncode != 0:
                return False, (res.stderr or res.stdout or "خطا در ساخت کلید SSH").strip()
        os.chmod(PRIVATE_KEY, 0o600)
        if not PUBLIC_KEY.exists():
            res_pub = subprocess.run(
                ["ssh-keygen", "-y", "-f", str(PRIVATE_KEY)],
                capture_output=True, text=True, timeout=10,
            )
            if res_pub.returncode != 0 or not res_pub.stdout.strip():
                return False, (res_pub.stderr or "خطا در تولید کلید عمومی").strip()
            PUBLIC_KEY.write_text(res_pub.stdout.strip() + "\n", encoding="utf-8")
        os.chmod(PUBLIC_KEY, 0o644)
        pub_text = PUBLIC_KEY.read_text(encoding="utf-8").strip()
        return (True, pub_text) if pub_text else (False, "فایل کلید عمومی خالی است.")
    except Exception as exc:
        return False, str(exc)


def get_install_oneliner() -> Tuple[bool, str]:
    ok, pub_or_err = ensure_ssh_key()
    if not ok:
        return False, pub_or_err
    q_pub = shlex.quote(pub_or_err)
    cmd = (
        f"mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && "
        f"(grep -qxF {q_pub} ~/.ssh/authorized_keys || echo {q_pub} >> ~/.ssh/authorized_keys) && "
        f"chmod 600 ~/.ssh/authorized_keys && echo OK"
    )
    return True, cmd

async def revoke_ssh_key() -> Tuple[bool, str]:
    """Remove current public key from configured servers (if reachable) and delete local key pair."""
    pub_text = ""
    if PUBLIC_KEY.exists():
        try:
            pub_text = PUBLIC_KEY.read_text(encoding="utf-8").strip()
        except Exception:
            pub_text = ""

    results: List[str] = []
    if pub_text and PRIVATE_KEY.exists():
        q_pub = shlex.quote(pub_text)
        remote_rm = (
            f"if [ -f ~/.ssh/authorized_keys ]; then "
            f"tmp=$(mktemp) && grep -vxF {q_pub} ~/.ssh/authorized_keys > \"$tmp\" || true; "
            f"mv \"$tmp\" ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys; "
            f"fi && echo OK"
        )
        cfg = load_config()["servers"]
        for sk in ("iran", "kharej"):
            lbl = "ایران" if sk == "iran" else "خارج"
            if not (cfg.get(sk, {}).get("host") or "").strip():
                results.append(f"• {lbl}: IP تنظیم نشده")
                continue
            ok, out = await run_ssh_command(sk, remote_rm, timeout=10)
            if ok:
                results.append(f"• {lbl}: 🟢 کلید از سرور حذف شد")
            else:
                results.append(f"• {lbl}: 🟡 حذف خودکار ناموفق ({out[:50]})")

    removed_local = False
    for fp in (PRIVATE_KEY, PUBLIC_KEY):
        try:
            if fp.exists():
                fp.unlink()
                removed_local = True
        except Exception as exc:
            return False, f"خطا در حذف کلید محلی: {exc}"

    if not removed_local and not results:
        return True, "کلید فعالی برای ابطال وجود نداشت."

    msg = "🗑 <b>کلید SSH باطل و حذف شد.</b>"
    if results:
        msg += "\n" + "\n".join(results)
    msg += "\n• کلید محلی ربات: 🟢 پاک شد"
    if any("ناموفق" in r for r in results):
        msg += "\n\nبرای حذف دستی از سرورِ ناموفق:\n<code>sed -i '/amoza-backpack/d' ~/.ssh/authorized_keys</code>"
    return True, msg


def _build_ssh_base(server_cfg: Dict[str, Any], connect_timeout: int = 8) -> List[str]:
    return [
        "ssh", "-i", str(PRIVATE_KEY), "-p", str(int(server_cfg.get("port", 22))),
        "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
        "-o", f"ConnectTimeout={connect_timeout}",
        "-o", "ControlMaster=auto", "-o", "ControlPath=/tmp/bp_ssh_%C", "-o", "ControlPersist=120",
        f"{server_cfg.get('user', 'root').strip() or 'root'}@{server_cfg.get('host', '').strip()}",
    ]


async def run_ssh_command(server_key: str, remote_cmd: str, timeout: int = 15) -> Tuple[bool, str]:
    srv = load_config()["servers"].get(server_key)
    if not srv or not srv.get("host"):
        return False, "IP تنظیم نشده"
    ok_key, err = ensure_ssh_key()
    if not ok_key:
        return False, f"خطای کلید SSH: {err}"
    if not shutil.which("ssh"):
        return False, "ssh نصب نیست"
    cmd = _build_ssh_base(srv) + [remote_cmd]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        out = (stdout or b"").decode("utf-8", errors="replace").strip()
        err_out = (stderr or b"").decode("utf-8", errors="replace").strip()
        if proc.returncode == 0:
            return True, out or "OK"
        return False, err_out or out or f"کد خطا: {proc.returncode}"
    except asyncio.TimeoutError:
        return False, "Timeout"
    except Exception as exc:
        return False, str(exc)


async def test_connection(server_key: str) -> Tuple[bool, str]:
    return await run_ssh_command(server_key, "hostname && uptime -p", timeout=10)


def _parse_ping_value(out: str) -> Optional[float]:
    m = re.search(r"rtt [^=]+=\s*([0-9.]+)/([0-9.]+)/([0-9.]+)/", out)
    if m:
        return float(m.group(2))
    m2 = re.search(r"time=([0-9.]+)\s*ms", out)
    if m2:
        return float(m2.group(1))
    return None


async def ping_between(src_key: str, dst_key: str) -> Tuple[bool, Optional[float], str]:
    cfg = load_config()["servers"]
    src_host = (cfg[src_key].get("host") or "").strip()
    dst_host = (cfg[dst_key].get("host") or "").strip()
    if not src_host or not dst_host:
        return False, None, "IP ناقص"
    ok, out = await run_ssh_command(src_key, f"ping -c 2 -W 2 {shlex.quote(dst_host)}", timeout=10)
    if not ok:
        return False, None, "Timeout"
    val = _parse_ping_value(out)
    if val is None:
        return True, None, "OK"
    return True, val, f"{val:.1f} ms"


def _fmt_bps(bytes_per_sec: float) -> str:
    mbps = (bytes_per_sec * 8.0) / 1_000_000.0
    if mbps >= 1.0:
        return f"{mbps:.2f} Mbps"
    return f"{bytes_per_sec / 1024.0:.1f} KB/s"


async def get_live_speed_raw(server_key: str) -> Tuple[bool, float, float, str]:
    cfg = load_config()["servers"]
    peer_key = "kharej" if server_key == "iran" else "iran"
    peer_host = (cfg.get(peer_key, {}).get("host") or "").strip()

    # 1) اندازه‌گیری دقیق ترافیک TCP بین ایران و خارج با ss -tni
    if peer_host:
        safe_peer = shlex.quote(peer_host)
        tcp_cmd = (
            f"python3 -c 'import subprocess, re, time\n"
            f"def snap():\n"
            f"    out = subprocess.check_output([\"ss\", \"-tni\", \"dst\", {safe_peer!r}], text=True, errors=\"ignore\")\n"
            f"    rx = sum(int(x) for x in re.findall(r\"bytes_received:(\\d+)\", out))\n"
            f"    tx = sum(int(x) for x in re.findall(r\"bytes_sent:(\\d+)\", out))\n"
            f"    return rx, tx, (\"bytes_received:\" in out or \"bytes_sent:\" in out)\n"
            f"r1, t1, ok1 = snap()\n"
            f"if not ok1: print(\"NO_TCP\"); raise SystemExit(0)\n"
            f"time.sleep(1)\n"
            f"r2, t2, ok2 = snap()\n"
            f"if not ok2: print(\"NO_TCP\"); raise SystemExit(0)\n"
            f"print(\"TCP\", max(0, r2 - r1), max(0, t2 - t1))\n"
            f"'"
        )
        ok, out = await run_ssh_command(server_key, tcp_cmd, timeout=10)
        if ok and out.startswith("TCP "):
            parts = out.split()
            if len(parts) == 3:
                rx_s, tx_s = float(parts[1]), float(parts[2])
                return True, rx_s / 1024.0, tx_s / 1024.0, f"↓ {_fmt_bps(rx_s)} | ↑ {_fmt_bps(tx_s)} (تانل)"

    # 2) بررسی اینترفیس مجازی تانل (tun/tap/wg/gre/ipip) در /proc/net/dev
    if_cmd = (
        "awk 'NR>2 {gsub(/:/,\"\",$1); if ($1 ~ /^(tun|tap|wg|gre|ipip|bp)/) {print $1, $2, $10; exit}}' /proc/net/dev; "
        "sleep 1; "
        "awk 'NR>2 {gsub(/:/,\"\",$1); if ($1 ~ /^(tun|tap|wg|gre|ipip|bp)/) {print $1, $2, $10; exit}}' /proc/net/dev"
    )
    ok_if, out_if = await run_ssh_command(server_key, if_cmd, timeout=10)
    if ok_if:
        lines = [ln.strip() for ln in out_if.splitlines() if ln.strip()]
        if len(lines) == 2:
            p1, p2 = lines[0].split(), lines[1].split()
            if len(p1) == 3 and len(p2) == 3 and p1[0] == p2[0]:
                rx_s = float(max(0, int(p2[1]) - int(p1[1])))
                tx_s = float(max(0, int(p2[2]) - int(p1[2])))
                return True, rx_s / 1024.0, tx_s / 1024.0, f"↓ {_fmt_bps(rx_s)} | ↑ {_fmt_bps(tx_s)} ({p1[0]})"

    # 3) فالبک به کل ترافیک سرور (در صورت نبود ss/اینترفیس مجازی)
    cmd = (
        "awk 'NR>2 && $1!~/lo:/ {rx+=$2; tx+=$10} END {print rx, tx}' /proc/net/dev; "
        "sleep 1; "
        "awk 'NR>2 && $1!~/lo:/ {rx+=$2; tx+=$10} END {print rx, tx}' /proc/net/dev"
    )
    ok, out = await run_ssh_command(server_key, cmd, timeout=10)
    if not ok:
        return False, 0.0, 0.0, out[:60]
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    if len(lines) < 2:
        return False, 0.0, 0.0, "داده ناقص"
    try:
        rx1, tx1 = map(int, lines[0].split()[:2])
        rx2, tx2 = map(int, lines[1].split()[:2])
        rx_s = float(max(0, rx2 - rx1))
        tx_s = float(max(0, tx2 - tx1))
        return True, rx_s / 1024.0, tx_s / 1024.0, f"↓ {_fmt_bps(rx_s)} | ↑ {_fmt_bps(tx_s)} (کل سرور)"
    except Exception:
        return False, 0.0, 0.0, "خطا در محاسبه"

async def get_live_speed(server_key: str) -> Tuple[bool, str]:
    ok, _, _, txt = await get_live_speed_raw(server_key)
    return ok, txt


async def detect_service(server_key: str) -> Tuple[bool, List[str], str]:
    cmd = "systemctl list-units --type=service --all --no-legend 'backpack-*.service' | awk '{print $1}'"
    ok, out = await run_ssh_command(server_key, cmd, timeout=12)
    if not ok:
        return False, [], out
    found = [
        l.strip() for l in out.splitlines()
        if l.strip().startswith("backpack-") and not SERVICE_IGNORE_RE.search(l.strip())
    ]
    if not found:
        return False, [], "سرویس فعالی با الگوی backpack-* (بدون monitor/webui/proxy) پیدا نشد."
    cfg = load_config()
    cfg["servers"][server_key]["service"] = found[0]
    save_config(cfg)
    return True, found, found[0]


async def get_service_status(server_key: str) -> Tuple[bool, str]:
    srv = load_config()["servers"].get(server_key, {})
    service = (srv.get("service") or "").strip()
    if not srv.get("host"):
        return False, "IP تنظیم نشده"
    if not service:
        return False, "سرویس تنظیم نشده"
    ok, out = await run_ssh_command(server_key, f"systemctl is-active {shlex.quote(service)}", timeout=10)
    state = (out or "").strip()
    return (ok and state == "active"), (state or "unknown")


async def restart_service(server_key: str) -> Tuple[bool, str]:
    service = (load_config()["servers"].get(server_key, {}).get("service") or "").strip()
    if not service:
        return False, "نام سرویس تنظیم نشده است."
    s = shlex.quote(service)
    return await run_ssh_command(server_key, f"systemctl restart {s} && sleep 1 && systemctl is-active {s}", timeout=20)


async def restart_tunnel() -> Tuple[bool, str]:
    """Restart backpack service on both Iran and Kharej servers concurrently."""
    cfg = load_config()["servers"]
    results: List[str] = []
    ok_all = True
    keys = [sk for sk in ("iran", "kharej") if (cfg.get(sk, {}).get("host") or "").strip() and (cfg.get(sk, {}).get("service") or "").strip()]
    if not keys:
        return False, "IP یا سرویس هیچ‌کدام از سرورها تنظیم نشده است."

    outs = await asyncio.gather(*(restart_service(sk) for sk in keys))
    for sk, (ok, out) in zip(keys, outs):
        lbl = "ایران" if sk == "iran" else "خارج"
        if not ok:
            ok_all = False
        results.append(f"{lbl}: {'🟢' if ok else '🔴'} {out[:80]}")

    for sk in ("iran", "kharej"):
        if sk not in keys:
            lbl = "ایران" if sk == "iran" else "خارج"
            results.append(f"{lbl}: ⚪ تنظیم نشده")

    return ok_all, " | ".join(results)


async def get_service_logs(server_key: str, lines: int = 20) -> Tuple[bool, str]:
    service = (load_config()["servers"].get(server_key, {}).get("service") or "").strip()
    if not service:
        return False, "نام سرویس تنظیم نشده است."
    return await run_ssh_command(server_key, f"journalctl -u {shlex.quote(service)} -n {int(lines)} --no-pager", timeout=15)
