#!/usr/bin/env bash
# AMOZA Installer - Copyright (c) 2026 HajAmir (@AmoHaji). All Rights Reserved.
set -euo pipefail
umask 077

REPO_SLUG="${AMOZA_REPO:-AmoHajiorg/AMOZA}"
BRANCH="${AMOZA_BRANCH:-main}"
GH_TOKEN="${AMOZA_TOKEN:-}"
STRICT_SHA="${AMOZA_STRICT_SHA:-0}"
RAW_URL="https://raw.githubusercontent.com/${REPO_SLUG}/${BRANCH}"

APP_DIR="/opt/amoza"
SERVICE="amoza"
APP_USER="amoza"
SELF_BIN="/usr/local/bin/amoza"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

if [[ $EUID -ne 0 ]]; then
    echo -e "${RED}Ba sudo ya root ejra kon: sudo bash <(curl -fsSL --proto '=https' --tlsv1.2 ${RAW_URL}/install.sh)${NC}"
    exit 1
fi

echo -e "${CYAN}================================================${NC}"
echo -e "         AMOZA Quick Installer (GitHub)         "
echo -e "          by HajAmir  |  Channel: AmoHaji       "
echo -e "${CYAN}================================================${NC}"

if [[ "$REPO_SLUG" == *"YOUR_USER"* ]]; then
    echo -e "${RED}AMOZA_REPO ro ba address vaghei (user/repo) tanzim kon.${NC}"
    exit 1
fi
if [[ ! "$REPO_SLUG" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || [[ ! "$BRANCH" =~ ^[A-Za-z0-9_./-]+$ ]] || [[ "$BRANCH" == *".."* ]]; then
    echo -e "${RED}REPO ya BRANCH namotabar ast.${NC}"
    exit 1
fi

tmp_dir=$(mktemp -d)
chmod 700 "$tmp_dir"
LOG_FILE="$tmp_dir/install.log"
: > "$LOG_FILE"
trap 'rm -rf "$tmp_dir"' EXIT

draw_bar() {
    local pct=$1
    local label="$2"
    local width=24
    local filled=$(( pct * width / 100 ))
    local empty=$(( width - filled ))
    local bar=""
    for ((i=0; i<filled; i++)); do bar+="█"; done
    for ((i=0; i<empty; i++)); do bar+="░"; done
    printf "\r\033[K${CYAN}[${GREEN}%s${CYAN}]${NC} %3d%%  %s" "$bar" "$pct" "$label"
}

run_step() {
    local start_pct=$1
    local end_pct=$2
    local label="$3"
    shift 3

    local cur=$start_pct
    local max_wait=$(( end_pct > start_pct ? end_pct - 1 : start_pct ))

    (
        export DEBIAN_FRONTEND=noninteractive
        "$@"
    ) >> "$LOG_FILE" 2>&1 &
    local pid=$!

    while kill -0 "$pid" 2>/dev/null; do
        draw_bar "$cur" "$label"
        sleep 0.25
        if (( cur < max_wait )); then
            cur=$(( cur + 1 ))
        fi
    done

    local rc=0
    wait "$pid" || rc=$?
    if (( rc != 0 )); then
        draw_bar "$cur" "$label"
        echo ""
        echo -e "${RED}Khata dar marhale: ${label}${NC}"
        echo -e "${YELLOW}Akharin khat haye log:${NC}"
        tail -n 25 "$LOG_FILE" || true
        exit "$rc"
    fi

    draw_bar "$end_pct" "$label"
}

finish_steps() {
    draw_bar 100 "Nasb tamam shod!"
    echo ""
}

# 1. Pish-niaz ha (0% -> 15%)
install_prereqs() {
    if ! command -v curl >/dev/null 2>&1 || ! command -v python3 >/dev/null 2>&1; then
        apt-get update -qq
        apt-get install -y -qq -o Dpkg::Use-Pty=0 curl python3
    fi
    id -u "$APP_USER" &>/dev/null || useradd -r -m -d "$APP_DIR" -s /usr/sbin/nologin "$APP_USER"
    mkdir -p "$APP_DIR" "$APP_DIR/storage/backups" "$APP_DIR/storage/logs" "$APP_DIR/storage/temp"
}
run_step 0 15 "Check pish-niaz ha..." install_prereqs

curl_cfg=""
if [[ -n "$GH_TOKEN" ]]; then
    curl_cfg="$tmp_dir/.curl_auth"
    printf 'header = "Authorization: Bearer %s"\n' "$GH_TOKEN" > "$curl_cfg"
    chmod 600 "$curl_cfg"
fi

curl_get() {
    if [[ -n "$curl_cfg" ]]; then
        curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 --max-redirs 3 --retry 2 --max-time 45 --config "$curl_cfg" "$1" -o "$2"
    else
        curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 --max-redirs 3 --retry 2 --max-time 45 "$1" -o "$2"
    fi
}

# 2. Download file ha (15% -> 35%)
download_files() {
    curl_get "${RAW_URL}/amoza_bot.py" "$tmp_dir/amoza_bot.py"
    curl_get "${RAW_URL}/amoza_menu.sh" "$tmp_dir/amoza_menu.sh"
    curl_get "${RAW_URL}/requirements.txt" "$tmp_dir/requirements.txt"
    curl_get "${RAW_URL}/LICENSE" "$tmp_dir/LICENSE" || true
    curl_get "${RAW_URL}/NOTICE" "$tmp_dir/NOTICE" || true
    curl_get "${RAW_URL}/VERSION" "$tmp_dir/VERSION" || true
    curl_get "${RAW_URL}/SHA256SUMS" "$tmp_dir/SHA256SUMS" || true
}
run_step 15 35 "Download file haye AMOZA..." download_files

# 3. Check SHA256 (35% -> 45%)
verify_files() {
    if [[ -f "$tmp_dir/SHA256SUMS" ]]; then
        (cd "$tmp_dir" && sha256sum -c --ignore-missing SHA256SUMS)
    elif [[ "$STRICT_SHA" == "1" ]]; then
        echo "SHA256SUMS peyda nashod! (Baraye rad kardan: AMOZA_STRICT_SHA=0)"
        return 1
    fi
    python3 -m py_compile "$tmp_dir/amoza_bot.py"
    bash -n "$tmp_dir/amoza_menu.sh"
}
run_step 35 45 "Check esalat (SHA256) va syntax..." verify_files

# 4. Copy file ha (45% -> 52%)
copy_files() {
    if [[ -f "$APP_DIR/bot.py" ]]; then
        cp -p "$APP_DIR/bot.py" "$APP_DIR/bot.py.bak.$(date +%F_%H%M%S)"
    fi
    cp -f "$tmp_dir/amoza_bot.py" "$APP_DIR/bot.py"
    cp -f "$tmp_dir/requirements.txt" "$APP_DIR/requirements.txt"
    [[ -f "$tmp_dir/LICENSE" ]] && cp -f "$tmp_dir/LICENSE" "$APP_DIR/LICENSE"
    [[ -f "$tmp_dir/NOTICE" ]] && cp -f "$tmp_dir/NOTICE" "$APP_DIR/NOTICE"
    [[ -f "$tmp_dir/VERSION" ]] && cp -f "$tmp_dir/VERSION" "$APP_DIR/VERSION"
    install -m 755 "$tmp_dir/amoza_menu.sh" "$SELF_BIN"
}
run_step 45 52 "Enteghal file ha be /opt/amoza..." copy_files

# 5. Sakht venv (52% -> 72%)
setup_venv() {
    if [[ ! -d "$APP_DIR/venv" ]]; then
        apt-get update -qq
        apt-get install -y -qq -o Dpkg::Use-Pty=0 python3-venv python3-pip
        python3 -m venv "$APP_DIR/venv"
    fi
}
run_step 52 72 "Sakht venv va package haye system..." setup_venv

# 6. Nasb package haye Python (72% -> 88%)
install_python_deps() {
    "$APP_DIR/venv/bin/pip" install -q --no-input --upgrade pip
    "$APP_DIR/venv/bin/pip" install -q --no-input -r "$APP_DIR/requirements.txt"
}
run_step 72 88 "Nasb package haye Python..." install_python_deps

# Finish bar line before interactive prompts
echo ""

clean_val() { printf '%s' "$1" | tr -d '\r\n'; }

if [[ ! -f "$APP_DIR/.env" ]]; then
    echo -e "${YELLOW}Tanzim file .env:${NC}"
    read -rp "  BOT_TOKEN: " tok < /dev/tty
    read -rp "  OWNER_ID (adad): " own < /dev/tty
    read -rp "  BRAND_NAME [AMOZA]: " bname < /dev/tty
    bname="${bname:-AMOZA}"
    read -rp "  TELEGRAM_PROXY (khali = nadare): " prx < /dev/tty
    read -rp "  PANEL_VERIFY_SSL [1]: " vssl < /dev/tty
    vssl="${vssl:-1}"

    tok="$(clean_val "$tok")"
    own="$(clean_val "$own")"
    bname="$(clean_val "$bname")"
    prx="$(clean_val "$prx")"
    vssl="$(clean_val "$vssl")"

    if [[ -z "$tok" || ! "$own" =~ ^[0-9]+$ ]]; then
        echo -e "${RED}Token ya Owner ID eshtebahe.${NC}"
        exit 1
    fi

    printf "BOT_TOKEN=%s\nOWNER_ID=%s\nBRAND_NAME=%s\nTELEGRAM_PROXY=%s\nPANEL_VERIFY_SSL=%s\nUPDATE_REPO=%s\nUPDATE_BRANCH=%s\n" \
        "$tok" "$own" "$bname" "$prx" "$vssl" "$REPO_SLUG" "$BRANCH" > "$APP_DIR/.env"
    if [[ -n "$GH_TOKEN" ]]; then
        printf "GITHUB_TOKEN=%s\n" "$(clean_val "$GH_TOKEN")" >> "$APP_DIR/.env"
    fi
fi

# 7. Tanzim service systemd va start (88% -> 100%)
setup_service() {
    cat > "/etc/systemd/system/${SERVICE}.service" <<SRVEOF
[Unit]
Description=AMOZA PasarGuard Telegram Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
EnvironmentFile=-$APP_DIR/.env
ExecStart=$APP_DIR/venv/bin/python $APP_DIR/bot.py
Restart=always
RestartSec=3
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=$APP_DIR
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
RestrictRealtime=true
LockPersonality=true

[Install]
WantedBy=multi-user.target
SRVEOF

    chown -R "$APP_USER:$APP_USER" "$APP_DIR"
    chmod 700 "$APP_DIR/storage" "$APP_DIR/storage/backups" "$APP_DIR/storage/temp"
    chmod 600 "$APP_DIR/.env"
    [[ -f "$APP_DIR/.secret.key" ]] && chmod 600 "$APP_DIR/.secret.key"
    [[ -f "$APP_DIR/bot.db" ]] && chmod 600 "$APP_DIR/bot.db"

    systemctl daemon-reload
    systemctl enable "$SERVICE" >/dev/null 2>&1
    systemctl restart "$SERVICE"
    sleep 2
}
run_step 88 99 "Rah-andazi service systemd..." setup_service

if systemctl is-active --quiet "$SERVICE"; then
    finish_steps
    echo -e "${GREEN}AMOZA nasb shod va roshane.${NC}"
    echo -e "${CYAN}Dar hale baz kardan menu modiriat...${NC}"
    sleep 1
    if [[ -t 0 || -e /dev/tty ]]; then
        exec "$SELF_BIN" < /dev/tty
    fi
    echo -e "${CYAN}Modiriat: ${GREEN}sudo amoza${NC}"
else
    echo ""
    echo -e "${RED}Service bala nayomad. Log:${NC}"
    journalctl -u "$SERVICE" -n 20 --no-pager
    exit 1
fi
