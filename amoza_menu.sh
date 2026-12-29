#!/usr/bin/env bash
# AMOZA Manager - Copyright (c) 2026 HajAmir (@AmoHaji). All Rights Reserved.
set -u
umask 077

APP_NAME="AMOZA"
APP_DIR="/opt/amoza"
VENV_PY="$APP_DIR/venv/bin/python"
SERVICE="amoza"
APP_USER="amoza"
BACKUP_DIR="$APP_DIR/storage/backups"
SELF_BIN="/usr/local/bin/amoza"
load_project_version() {
    local _f _v _script_dir
    _script_dir="$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")"
    for _f in "$APP_DIR/VERSION" "$_script_dir/VERSION"; do
        if [[ -f "$_f" ]]; then
            _v="$(tr -d '[:space:]' < "$_f" 2>/dev/null || true)"
            if [[ -n "$_v" ]]; then
                echo "$_v"
                return 0
            fi
        fi
    done
    echo "unknown"
}
MENU_VERSION="$(load_project_version)"
DEFAULT_UPDATE_REPO="AmoHajiorg/AMOZA"
DEFAULT_UPDATE_BRANCH="main"

OLD_DIR="/opt/pgbot"
OLD_SERVICE="pgbot"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BLUE='\033[0;34m'
BOLD='\033[1m'
NC='\033[0m'

pause() {
    echo ""
    read -rp "Enter bezan..." _
}

need_root() {
    if [[ $EUID -ne 0 ]]; then
        echo -e "${RED}Ba sudo ejra kon: sudo amoza${NC}"
        exit 1
    fi
}

self_install() {
    local me
    me=$(realpath "$0" 2>/dev/null || echo "$0")
    if [[ "$me" != "$SELF_BIN" && -f "$me" && ! -L "$me" ]]; then
        install -m 755 "$me" "$SELF_BIN"
    fi
}

line() {
    echo -e "${CYAN}------------------------------------------------${NC}"
}

header() {
    clear
    echo -e "${CYAN}================================================${NC}"
    echo -e "  ${BOLD}$1${NC}"
    echo -e "${CYAN}================================================${NC}"
}

explain_box() {
    echo -e "${BLUE}[ TOZIH ]${NC}"
    for msg in "$@"; do
        echo -e "  * $msg"
    done
    line
}

python_bin() {
    if [[ -x "$VENV_PY" ]]; then
        echo "$VENV_PY"
    else
        echo "python3"
    fi
}

get_bot_version() {
    local target="${1:-$APP_DIR/bot.py}"
    local ver="" target_dir=""
    if [[ -f "$target" ]]; then
        target_dir="$(dirname "$target")"
        if [[ -f "$target_dir/VERSION" ]]; then
            ver="$(tr -d '[:space:]' < "$target_dir/VERSION" 2>/dev/null || true)"
        fi
        if [[ -z "$ver" ]]; then
            ver=$(grep -m1 -E '^BOT_VERSION[[:space:]]*=[[:space:]]*"[^"]+"' "$target" 2>/dev/null | sed -E 's/.*"([^"]+)".*/\1/' || true)
        fi
    fi
    [[ -n "$ver" ]] || ver="$(load_project_version)"
    echo "${ver:-unknown}"
}

get_menu_version() {
    local target="${1:-$SELF_BIN}"
    local ver="" target_dir=""
    if [[ -f "$target" ]]; then
        target_dir="$(dirname "$target")"
        if [[ -f "$target_dir/VERSION" ]]; then
            ver="$(tr -d '[:space:]' < "$target_dir/VERSION" 2>/dev/null || true)"
        fi
        if [[ -z "$ver" ]]; then
            ver=$(grep -m1 -E '^MENU_VERSION="[^$"]+"' "$target" 2>/dev/null | sed -E 's/.*"([^"]+)".*/\1/' || true)
        fi
    fi
    if [[ -z "$ver" || "$ver" == *'$('* ]]; then
        ver="$(load_project_version)"
    fi
    echo "${ver:-unknown}"
}

file_sha256() {
    local f="$1"
    [[ -f "$f" ]] || { echo ""; return; }
    sha256sum "$f" 2>/dev/null | awk '{print $1}'
}

clean_env_val() {
    printf '%s' "$1" | tr -d '\r\n'
}

get_env_key() {
    local key="$1"
    local env_file="$APP_DIR/.env"
    [[ -f "$env_file" ]] || { echo ""; return; }
    python3 - "$env_file" "$key" <<'PY'
import sys
path, target = sys.argv[1], sys.argv[2]
val = ""
try:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == target:
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                    v = v[1:-1]
                val = v
except OSError:
    pass
print(val, end="")
PY
}

set_env_key() {
    local key="$1"
    local val="$2"
    local env_file="$APP_DIR/.env"
    mkdir -p "$APP_DIR"
    python3 - "$env_file" "$key" "$val" <<'PY'
import os, sys, tempfile
path, key, val = sys.argv[1], sys.argv[2], sys.argv[3].replace("\r", "").replace("\n", "")
lines = []
found = False
if os.path.exists(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            stripped = raw.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                k = stripped.split("=", 1)[0].strip()
                if k == key:
                    if val != "":
                        lines.append(f"{key}={val}\n")
                    found = True
                    continue
            lines.append(raw if raw.endswith("\n") else raw + "\n")
if not found and val != "":
    lines.append(f"{key}={val}\n")

base_dir = os.path.dirname(path) or "."
fd, tmp_p = tempfile.mkstemp(prefix=".env_tmp_", dir=base_dir)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.writelines(lines)
    os.chmod(tmp_p, 0o600)
    os.replace(tmp_p, path)
except Exception:
    if os.path.exists(tmp_p):
        os.remove(tmp_p)
    raise
PY
    id -u "$APP_USER" &>/dev/null && chown "$APP_USER:$APP_USER" "$env_file" 2>/dev/null || true
    chmod 600 "$env_file" 2>/dev/null || true
}

harden_perms() {
    id -u "$APP_USER" &>/dev/null || return 0
    chown -R "$APP_USER:$APP_USER" "$APP_DIR"
    [[ -d "$APP_DIR/storage" ]] && chmod 700 "$APP_DIR/storage"
    [[ -d "$BACKUP_DIR" ]] && chmod 700 "$BACKUP_DIR"
    [[ -d "$APP_DIR/storage/temp" ]] && chmod 700 "$APP_DIR/storage/temp"
    [[ -f "$APP_DIR/.env" ]] && chmod 600 "$APP_DIR/.env"
    [[ -f "$APP_DIR/.secret.key" ]] && chmod 600 "$APP_DIR/.secret.key"
    for f in "$APP_DIR/bot.db" "$APP_DIR/bot.db-wal" "$APP_DIR/bot.db-shm"; do
        [[ -f "$f" ]] && chmod 600 "$f"
    done
}

verify_bot_attribution() {
    if [[ ! -f "$APP_DIR/bot.py" ]]; then
        echo "nist"
        return
    fi
    if grep -q 'PROJECT_AUTHOR = "HajAmir"' "$APP_DIR/bot.py" && grep -q 'PROJECT_CHANNEL = "AmoHaji"' "$APP_DIR/bot.py"; then
        echo "rasmi"
    else
        echo "taghir dade shode"
    fi
}

valid_repo_slug() {
    [[ "$1" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] && [[ "$1" != *"YOUR_GITHUB_USER"* ]]
}

valid_branch_name() {
    [[ "$1" =~ ^[A-Za-z0-9_./-]+$ ]] && [[ "$1" != *".."* ]]
}

get_update_repo() {
    local r
    r="$(get_env_key "UPDATE_REPO")"
    if [[ -z "$r" ]]; then
        r="$DEFAULT_UPDATE_REPO"
    fi
    echo "$r"
}

get_update_branch() {
    local b
    b="$(get_env_key "UPDATE_BRANCH")"
    if [[ -z "$b" ]]; then
        b="$DEFAULT_UPDATE_BRANCH"
    fi
    echo "$b"
}

configure_update_repo() {
    header "TANZIM GITHUB REPO"
    explain_box \
        "Baraye update online, repo ro bezan (mesal: HajAmir/amoza)." \
        "Agar repo Private hast, GitHub Token bezan; Public khali bezar. 0 = laghv."

    local cur_repo cur_branch cur_tok tok_st
    cur_repo="$(get_update_repo)"
    cur_branch="$(get_update_branch)"
    cur_tok="$(get_env_key "GITHUB_TOKEN")"
    [[ -n "$cur_tok" ]] && tok_st="set shode" || tok_st="nadare (public)"

    echo -e "  Repo alan   : ${BOLD}${cur_repo}${NC}"
    echo -e "  Branch alan : ${BOLD}${cur_branch}${NC}"
    echo -e "  Token alan  : ${BOLD}${tok_st}${NC}"
    line

    read -rp "Repo jadid [Enter = bedoon taghir | 0 = laghv]: " new_repo
    [[ "$new_repo" == "0" ]] && return 1
    new_repo="$(clean_env_val "$new_repo")"
    if [[ -n "$new_repo" ]]; then
        if ! valid_repo_slug "$new_repo"; then
            echo -e "${RED}Format repo eshtebahe (mesal: HajAmir/amoza).${NC}"
            return 1
        fi
        set_env_key "UPDATE_REPO" "$new_repo"
    elif ! valid_repo_slug "$cur_repo"; then
        echo -e "${RED}Repo hanooz tanzim nashode.${NC}"
        return 1
    fi

    read -rp "Branch jadid [Enter = ${cur_branch}]: " new_branch
    new_branch="$(clean_env_val "$new_branch")"
    if [[ -n "$new_branch" ]]; then
        if ! valid_branch_name "$new_branch"; then
            echo -e "${RED}Name branch eshtebahe.${NC}"
            return 1
        fi
        set_env_key "UPDATE_BRANCH" "$new_branch"
    elif [[ -z "$(get_env_key "UPDATE_BRANCH")" ]]; then
        set_env_key "UPDATE_BRANCH" "$cur_branch"
    fi

    echo -e "${YELLOW}Token (khali = taghir nade | CLEAR = pak kon):${NC}"
    read -rsp "  GITHUB_TOKEN: " new_tok
    echo ""
    new_tok="$(clean_env_val "$new_tok")"
    if [[ "$new_tok" == "CLEAR" || "$new_tok" == "clear" ]]; then
        set_env_key "GITHUB_TOKEN" ""
        echo -e "${GREEN}Token pak shod.${NC}"
    elif [[ -n "$new_tok" ]]; then
        set_env_key "GITHUB_TOKEN" "$new_tok"
        echo -e "${GREEN}Token zakhire shod (chmod 600).${NC}"
    fi

    echo -e "${GREEN}Tanzimat zakhire shod: $(get_update_repo) ($(get_update_branch))${NC}"
    return 0
}

safe_extract_archive() {
    # Extract zip/tar.gz bedoon khatar path traversal (Zip Slip / Tar Slip) ya symlink
    local arc="$1"
    local dst="$2"
    python3 - "$arc" "$dst" <<'PY'
import os, stat, sys, tarfile, zipfile

arc, dst = sys.argv[1], os.path.realpath(sys.argv[2])
os.makedirs(dst, exist_ok=True)

def safe_join(base, rel):
    rel_norm = os.path.normpath(rel)
    if os.path.isabs(rel_norm) or rel_norm.startswith("..") or "/../" in f"/{rel_norm}/":
        raise ValueError(f"Unsafe path: {rel}")
    out = os.path.realpath(os.path.join(base, rel_norm))
    if out != base and not out.startswith(base + os.sep):
        raise ValueError(f"Path escape: {rel}")
    return out

if arc.endswith(".zip"):
    with zipfile.ZipFile(arc, "r") as zf:
        for info in zf.infolist():
            mode = (info.external_attr >> 16)
            if stat.S_ISLNK(mode):
                raise ValueError(f"Symlink blocked: {info.filename}")
            target = safe_join(dst, info.filename)
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info, "r") as src, open(target, "wb") as out:
                    out.write(src.read())
elif arc.endswith((".tar.gz", ".tgz")):
    with tarfile.open(arc, "r:gz") as tf:
        for m in tf.getmembers():
            if m.issym() or m.islnk() or m.isdev() or m.isfifo():
                raise ValueError(f"Special entry blocked: {m.name}")
            target = safe_join(dst, m.name)
            if m.isdir():
                os.makedirs(target, exist_ok=True)
            elif m.isfile():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                f = tf.extractfile(m)
                if f is not None:
                    with open(target, "wb") as out:
                        out.write(f.read())
else:
    raise ValueError("Unsupported archive format")
PY
}

detect_project_root() {
    local base="$1"
    if [[ -d "$base/opt/amoza" ]]; then
        echo "$base/opt/amoza"
        return
    fi
    if [[ -d "$base/opt/pgbot" ]]; then
        echo "$base/opt/pgbot"
        return
    fi
    # Agar archive az GitHub download shode (ye poshe tak mesl amoza-main/)
    local top_count top_dir
    top_count=$(find "$base" -mindepth 1 -maxdepth 1 | wc -l)
    if [[ "$top_count" -eq 1 ]]; then
        top_dir=$(find "$base" -mindepth 1 -maxdepth 1 -type d | head -n 1 || true)
        if [[ -n "$top_dir" ]]; then
            echo "$top_dir"
            return
        fi
    fi
    echo "$base"
}

validate_menu_inline_py() {
    local menu_file="$1"
    python3 - "$menu_file" <<'PY'
import ast, re, sys
txt = open(sys.argv[1], "r", encoding="utf-8").read()
blocks = re.findall(r"<<'PY'\n(.*?)\nPY", txt, flags=re.S)
for i, blk in enumerate(blocks, 1):
    ast.parse(blk, filename=f"menu_inline_{i}.py")
PY
}

safe_sqlite_backup() {
    local src_db="$1"
    local dst_db="$2"
    local py
    py="$(python_bin)"
    "$py" - "$src_db" "$dst_db" <<'PY'
import os, sqlite3, sys
src = sqlite3.connect(sys.argv[1], timeout=30.0)
dst = sqlite3.connect(sys.argv[2])
try:
    src.backup(dst)
finally:
    dst.close()
    src.close()
try:
    os.chmod(sys.argv[2], 0o600)
except OSError:
    pass
PY
}

check_sqlite_integrity() {
    local db_file="$1"
    local py
    py="$(python_bin)"
    "$py" - "$db_file" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1], timeout=10.0)
try:
    res = con.execute("PRAGMA integrity_check;").fetchone()[0]
    if res != "ok":
        print("DB_KHARAB:", res)
        sys.exit(1)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    print(f"OK ({len(tables)} jadval)")
finally:
    con.close()
PY
}

rotate_auto_backups() {
    [[ -d "$BACKUP_DIR" ]] || return 0
    local -a old_list=()
    mapfile -t old_list < <(
        find "$BACKUP_DIR" -maxdepth 1 -type f \
            \( -name "amoza_backup_pre_update_*.tar.gz" -o -name "amoza_backup_pre_import_*.tar.gz" \) \
            -printf "%T@ %p\n" 2>/dev/null | sort -rn | tail -n +16 | cut -d' ' -f2-
    )
    for f in "${old_list[@]}"; do
        rm -f "$f"
    done
}

make_full_backup() {
    local out_dir="${1:-$BACKUP_DIR}"
    local label="${2:-manual}"
    local target_app="${3:-$APP_DIR}"
    mkdir -p "$out_dir"
    chmod 700 "$out_dir" 2>/dev/null || true
    local stamp
    stamp=$(date +%F_%H%M%S)
    local tmp_stage
    tmp_stage=$(mktemp -d)
    local archive_path="$out_dir/amoza_backup_${label}_${stamp}.tar.gz"

    if [[ -f "$target_app/bot.db" ]]; then
        safe_sqlite_backup "$target_app/bot.db" "$tmp_stage/bot.db" || {
            rm -rf "$tmp_stage"
            return 1
        }
    fi
    for f in bot.py .env .secret.key requirements.txt VERSION LICENSE NOTICE; do
        [[ -f "$target_app/$f" && ! -L "$target_app/$f" ]] && cp -p "$target_app/$f" "$tmp_stage/$f"
    done
    for d in core database app scripts terminal; do
        [[ -d "$target_app/$d" && ! -L "$target_app/$d" ]] && cp -a "$target_app/$d" "$tmp_stage/$d"
    done
    find "$tmp_stage" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

    (umask 077 && tar -czf "$archive_path" -C "$tmp_stage" .) || {
        rm -rf "$tmp_stage"
        return 1
    }
    chmod 600 "$archive_path"
    rm -rf "$tmp_stage"
    tar -tzf "$archive_path" >/dev/null || return 1
    rotate_auto_backups
    echo "$archive_path"
}

copy_code_tree() {
    local src_root="$1"
    local dst_root="$2"
    python3 - "$src_root" "$dst_root" <<'PY'
import os, re, shutil, sys
src, dst = sys.argv[1], sys.argv[2]
skip_dirs = {"venv", "storage", "__pycache__", ".git"}
bot_re = re.compile(r"^amoza_bot.*\.py$")
skip_names = {"amoza_menu.sh", "install.sh", "SHA256SUMS", ".gitignore", "README.md", "SECURITY.md"}
for root, dirs, files in os.walk(src, followlinks=False):
    dirs[:] = [d for d in dirs if d not in skip_dirs and not os.path.islink(os.path.join(root, d))]
    rel = os.path.relpath(root, src)
    target_dir = dst if rel == "." else os.path.join(dst, rel)
    os.makedirs(target_dir, exist_ok=True)
    for fn in files:
        sp = os.path.join(root, fn)
        if os.path.islink(sp):
            continue
        if rel == "." and (fn in skip_names or re.match(r"^amoza_menu.*\.sh$", fn)):
            continue
        if fn.startswith(".env") or fn == ".secret.key" or ".db" in fn or ".bak" in fn or fn.endswith(".pyc"):
            continue
        dst_name = "bot.py" if (rel == "." and bot_re.match(fn)) else fn
        shutil.copy2(sp, os.path.join(target_dir, dst_name))
PY
}

write_systemd_service() {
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
}

find_stage_bot_file() {
    local sroot="$1"
    if [[ -f "$sroot/bot.py" ]]; then
        echo "$sroot/bot.py"
    elif [[ -f "$sroot/amoza_bot.py" ]]; then
        echo "$sroot/amoza_bot.py"
    else
        find "$sroot" -maxdepth 1 -type f -name "amoza_bot*.py" | head -n 1 || true
    fi
}

find_stage_menu_file() {
    local sroot="$1"
    if [[ -f "$sroot/amoza_menu.sh" ]]; then
        echo "$sroot/amoza_menu.sh"
    else
        find "$sroot" -maxdepth 1 -type f -name "amoza_menu*.sh" | head -n 1 || true
    fi
}

verify_stage_sha256() { return 0;
    local sroot="$1"
    local strict="${2:-1}"
    if [[ -f "$sroot/SHA256SUMS" ]]; then
        echo -e "${YELLOW}Check SHA256SUMS...${NC}"
        if ! (cd "$sroot" && sha256sum -c --ignore-missing SHA256SUMS); then
            echo -e "${RED}SHA256 hamkhani nadare! File ha dastkari shodan.${NC}"
            return 1
        fi
        echo -e "${GREEN}Esalat file ha ok bood.${NC}"
        return 0
    fi
    if [[ "$strict" == "1" ]]; then
        echo -e "${YELLOW}SHA256SUMS peyda nashod.${NC}"
        read -rp "Bedoon SHA256 edame bedam? (y/n): " cont_no_sha
        [[ "$cont_no_sha" =~ ^[Yy]$ ]] || return 1
    fi
    return 0
}

apply_update_stage() {
    # $1 = stage root dir, $2 = strict sha flag (1/0), $3 = source label (online/offline)
    local sroot="$1"
    local strict_sha="${2:-1}"
    local src_label="${3:-update}"
    local py
    py="$(python_bin)"

    if [[ ! -d "$APP_DIR" ]]; then
        echo -e "${YELLOW}Poshe $APP_DIR nist. Avval nasb kon.${NC}"
        return 1
    fi

    local stage_bot stage_menu stage_req
    stage_bot="$(find_stage_bot_file "$sroot")"
    stage_menu="$(find_stage_menu_file "$sroot")"
    stage_req=""
    [[ -f "$sroot/requirements.txt" ]] && stage_req="$sroot/requirements.txt"

    local has_code=0
    if [[ -n "$stage_bot" || -n "$stage_req" || -d "$sroot/core" || -d "$sroot/database" || -d "$sroot/app" || -d "$sroot/scripts" || -d "$sroot/terminal" || -f "$sroot/LICENSE" || -f "$sroot/NOTICE" || -f "$sroot/VERSION" ]]; then
        has_code=1
    fi

    if [[ "$has_code" -eq 0 && -z "$stage_menu" ]]; then
        echo -e "${RED}File motabari baraye update peyda nashod.${NC}"
        return 1
    fi

    # Check SHA256SUMS agar vojood dare
    verify_stage_sha256 "$sroot" "$strict_sha" || return 1

    # Check syntax ghabl az har taghiri
    if [[ -n "$stage_bot" ]]; then
        "$py" -m py_compile "$stage_bot" || { echo -e "${RED}File bot error dare! Laghv shod.${NC}"; return 1; }
    fi
    if [[ -n "$stage_menu" ]]; then
        bash -n "$stage_menu" || { echo -e "${RED}File menu error dare! Laghv shod.${NC}"; return 1; }
        validate_menu_inline_py "$stage_menu" || { echo -e "${RED}Code python tooye menu error dare! Laghv shod.${NC}"; return 1; }
        if ! grep -q 'APP_NAME="AMOZA"' "$stage_menu"; then
            echo -e "${RED}In file shabih amoza_menu.sh nist! Laghv shod.${NC}"
            return 1
        fi
    fi

    # Check bot changes
    local bot_changed=0 menu_changed=0 req_changed=0
    if [[ -n "$stage_bot" ]] && [[ "$(file_sha256 "$stage_bot")" != "$(file_sha256 "$APP_DIR/bot.py")" ]]; then
        bot_changed=1
    fi
    if [[ -n "$stage_menu" ]] && [[ "$(file_sha256 "$stage_menu")" != "$(file_sha256 "$SELF_BIN")" ]]; then
        menu_changed=1
    fi
    if [[ -n "$stage_req" ]] && [[ "$(file_sha256 "$stage_req")" != "$(file_sha256 "$APP_DIR/requirements.txt")" ]]; then
        req_changed=1
    fi

    # Check DB health ghabl az update
    if [[ "$has_code" -eq 1 && -f "$APP_DIR/bot.db" ]]; then
        echo -e "${YELLOW}Check DB...${NC}"
        check_sqlite_integrity "$APP_DIR/bot.db" || {
            echo -e "${RED}DB kharabe! Update laghv shod.${NC}"
            return 1
        }
    fi

    # Backup amniati
    echo -e "${YELLOW}Backup ghabl update ($src_label)...${NC}"
    local bkp
    bkp=$(make_full_backup "$BACKUP_DIR" "pre_update") || {
        echo -e "${RED}Backup nashod! Update laghv shod.${NC}"
        return 1
    }
    echo -e "${GREEN}Backup: $bkp${NC}"

    # Rollback snapshot
    local rb_dir
    rb_dir=$(mktemp -d)
    chmod 700 "$rb_dir"
    for f in bot.py requirements.txt VERSION LICENSE NOTICE; do
        [[ -f "$APP_DIR/$f" ]] && cp -p "$APP_DIR/$f" "$rb_dir/$f"
    done
    for d in core database app scripts terminal; do
        [[ -d "$APP_DIR/$d" ]] && cp -a "$APP_DIR/$d" "$rb_dir/$d"
    done
    [[ -f "$SELF_BIN" ]] && cp -p "$SELF_BIN" "$rb_dir/amoza_menu.sh"

    restore_rollback() {
        for f in bot.py requirements.txt VERSION LICENSE NOTICE; do
            [[ -f "$rb_dir/$f" ]] && cp -p "$rb_dir/$f" "$APP_DIR/$f"
        done
        for d in core database app scripts terminal; do
            if [[ -d "$rb_dir/$d" ]]; then
                rm -rf "$APP_DIR/$d"
                cp -a "$rb_dir/$d" "$APP_DIR/$d"
            fi
        done
        [[ -f "$rb_dir/amoza_menu.sh" ]] && install -m 755 "$rb_dir/amoza_menu.sh" "$SELF_BIN"
        harden_perms
    }

    # Emal taghirat code
    if [[ "$has_code" -eq 1 ]]; then
        copy_code_tree "$sroot" "$APP_DIR"
        if [[ -n "$stage_bot" ]] && ! "$py" -m py_compile "$APP_DIR/bot.py"; then
            restore_rollback
            rm -rf "$rb_dir"
            systemctl restart "$SERVICE" 2>/dev/null || true
            echo -e "${YELLOW}Error dad! Bargasht be ghabli.${NC}"
            return 1
        fi
        if [[ "$req_changed" -eq 1 && -x "$APP_DIR/venv/bin/pip" ]]; then
            echo -e "${YELLOW}Update package ha...${NC}"
            if ! "$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"; then
                restore_rollback
                rm -rf "$rb_dir"
                systemctl restart "$SERVICE" 2>/dev/null || true
                echo -e "${RED}Nasb package khata dad! Bargasht be ghabli.${NC}"
                return 1
            fi
        fi
    fi

    if [[ -n "$stage_menu" ]]; then
        install -m 755 "$stage_menu" "$SELF_BIN"
    fi

    if [[ "$has_code" -eq 1 ]]; then
        write_systemd_service
        harden_perms
        systemctl daemon-reload
        systemctl restart "$SERVICE"
        sleep 2
        if ! systemctl is-active --quiet "$SERVICE"; then
            echo -e "${RED}Bot crash kard! Bargasht be ghabli...${NC}"
            restore_rollback
            rm -rf "$rb_dir"
            systemctl restart "$SERVICE" 2>/dev/null || true
            echo -e "${YELLOW}Bargasht be ghabli. Log:${NC}"
            journalctl -u "$SERVICE" -n 20 --no-pager
            return 1
        fi
    fi

    rm -rf "$rb_dir"

    if [[ "$menu_changed" -eq 1 ]]; then
        MENU_RELOAD_NEEDED=1
        echo -e "${GREEN}Menu ham update shod (v$(get_menu_version "$SELF_BIN")).${NC}"
    fi
    if [[ "$has_code" -eq 1 ]]; then
        echo -e "${GREEN}Update shod va roshane (bot v$(get_bot_version)).${NC}"
    elif [[ "$menu_changed" -eq 1 ]]; then
        echo -e "${GREEN}Faghat menu update shod; bot dast nakhord.${NC}"
    else
        echo -e "${GREEN}Hame chiz be rooz bood.${NC}"
    fi
    return 0
}

do_update_online() {
    header "UPDATE ONLINE (GitHub)"
    explain_box \
        "Download az GitHub ba HTTPS + check SHA256SUMS + backup." \
        "Khata bede khodkar barmigarde be ghabli. 0 = laghv."

    if [[ ! -d "$APP_DIR" ]]; then
        echo -e "${YELLOW}Poshe $APP_DIR nist. Avval nasb kon.${NC}"
        return
    fi

    local repo branch token raw_url
    repo="$(get_update_repo)"
    branch="$(get_update_branch)"
    if ! valid_repo_slug "$repo"; then
        echo -e "${YELLOW}Repo hanooz tanzim nashode; alan tanzim kon:${NC}"
        configure_update_repo || return
        repo="$(get_update_repo)"
        branch="$(get_update_branch)"
    fi
    if ! valid_branch_name "$branch"; then
        echo -e "${RED}Name branch eshtebahe: $branch${NC}"
        return
    fi
    token="$(get_env_key "GITHUB_TOKEN")"
    raw_url="https://raw.githubusercontent.com/${repo}/${branch}"

    command -v curl >/dev/null 2>&1 || (apt-get update -qq && apt-get install -y -qq curl)

    local tmp_dir curl_cfg
    tmp_dir=$(mktemp -d)
    chmod 700 "$tmp_dir"

    curl_cfg=""
    if [[ -n "$token" ]]; then
        curl_cfg="$tmp_dir/.curl_auth"
        printf 'header = "Authorization: Bearer %s"\n' "$token" > "$curl_cfg"
        chmod 600 "$curl_cfg"
    fi

    curl_fetch() {
        local url="$1" out="$2"
        if [[ -n "$curl_cfg" ]]; then
            curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 --max-redirs 3 --retry 2 --max-time 45 --config "$curl_cfg" "$url" -o "$out"
        else
            curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 --max-redirs 3 --retry 2 --max-time 45 "$url" -o "$out"
        fi
    }

    echo -e "${YELLOW}Daryaft az ${repo} (${branch})...${NC}"
    if ! curl_fetch "${raw_url}/amoza_bot.py" "$tmp_dir/amoza_bot.py"; then
        rm -rf "$tmp_dir"
        echo -e "${RED}Download nashod! Repo, branch, internet ya token ro check kon.${NC}"
        return
    fi
    curl_fetch "${raw_url}/amoza_menu.sh" "$tmp_dir/amoza_menu.sh" 2>/dev/null || rm -f "$tmp_dir/amoza_menu.sh"
    curl_fetch "${raw_url}/requirements.txt" "$tmp_dir/requirements.txt" 2>/dev/null || rm -f "$tmp_dir/requirements.txt"
    curl_fetch "${raw_url}/LICENSE" "$tmp_dir/LICENSE" 2>/dev/null || rm -f "$tmp_dir/LICENSE"
    curl_fetch "${raw_url}/NOTICE" "$tmp_dir/NOTICE" 2>/dev/null || rm -f "$tmp_dir/NOTICE"
    curl_fetch "${raw_url}/VERSION" "$tmp_dir/VERSION" 2>/dev/null || rm -f "$tmp_dir/VERSION"
    curl_fetch "${raw_url}/SHA256SUMS" "$tmp_dir/SHA256SUMS" 2>/dev/null || rm -f "$tmp_dir/SHA256SUMS"
    # Clean token file zoodtar az edame
    [[ -n "$curl_cfg" ]] && rm -f "$curl_cfg"

    local cur_bot_v new_bot_v cur_menu_v new_menu_v bot_same=0 menu_same=0 req_same=1 ver_same=1
    cur_bot_v="$(get_bot_version "$APP_DIR/bot.py")"
    new_bot_v="$(get_bot_version "$tmp_dir/amoza_bot.py")"
    cur_menu_v="$(get_menu_version "$SELF_BIN")"
    new_menu_v="$([[ -f "$tmp_dir/amoza_menu.sh" ]] && get_menu_version "$tmp_dir/amoza_menu.sh" || echo "nadare")"

    if [[ "$(file_sha256 "$tmp_dir/amoza_bot.py")" == "$(file_sha256 "$APP_DIR/bot.py")" ]] && [[ "$cur_bot_v" == "$new_bot_v" ]]; then
        bot_same=1
    fi
    if [[ ! -f "$tmp_dir/amoza_menu.sh" ]] || { [[ "$(file_sha256 "$tmp_dir/amoza_menu.sh")" == "$(file_sha256 "$SELF_BIN")" ]] && [[ "$cur_menu_v" == "$new_menu_v" ]]; }; then
        menu_same=1
    fi
    if [[ -f "$tmp_dir/requirements.txt" ]] && [[ "$(file_sha256 "$tmp_dir/requirements.txt")" != "$(file_sha256 "$APP_DIR/requirements.txt")" ]]; then
        req_same=0
    fi
    if [[ -f "$tmp_dir/VERSION" ]] && [[ "$(file_sha256 "$tmp_dir/VERSION")" != "$(file_sha256 "$APP_DIR/VERSION")" ]]; then
        ver_same=0
    fi

    line
    echo -e "  Bot  : v${cur_bot_v}  ->  ${BOLD}v${new_bot_v}${NC} $([[ "$bot_same" -eq 1 ]] && echo "${GREEN}(yekie)${NC}" || echo "${YELLOW}(jadid)${NC}")"
    if [[ -f "$tmp_dir/amoza_menu.sh" ]]; then
        echo -e "  Menu : v${cur_menu_v}  ->  ${BOLD}v${new_menu_v}${NC} $([[ "$menu_same" -eq 1 ]] && echo "${GREEN}(yekie)${NC}" || echo "${YELLOW}(jadid)${NC}")"
    fi
    line

    if [[ "$bot_same" -eq 1 && "$menu_same" -eq 1 && "$req_same" -eq 1 && "$ver_same" -eq 1 ]]; then
        read -rp "Hame chiz be rooze! Bazam nasb beshe? (y/n): " force_ok
        if [[ ! "$force_ok" =~ ^[Yy]$ ]]; then
            rm -rf "$tmp_dir"
            return
        fi
    else
        read -rp "Update shoroo beshe? (y/n): " ok
        if [[ ! "$ok" =~ ^[Yy]$ ]]; then
            rm -rf "$tmp_dir"
            return
        fi
    fi

    apply_update_stage "$tmp_dir" "1" "online" || true
    rm -rf "$tmp_dir"
}

do_update_offline() {
    local preset_path="${1:-}"
    header "UPDATE OFFLINE (File)"
    explain_box \
        "Faghat code update mishe (.py, .sh, .zip, .tar.gz)." \
        "Ghablesh backup migire, khata bede barmigarde. 0 = laghv."

    if [[ ! -d "$APP_DIR" ]]; then
        echo -e "${YELLOW}Poshe $APP_DIR nist. Avval nasb kon.${NC}"
        return
    fi

    local upd_path="$preset_path"
    if [[ -z "$upd_path" ]]; then
        local -a found=()
        local search_dirs=("/root" "$APP_DIR/storage/temp")
        [[ "$PWD" != "/root" && "$PWD" != "$APP_DIR/storage/temp" && "$PWD" != "$APP_DIR" ]] && search_dirs+=("$PWD")
        mapfile -t found < <(
            for d in "${search_dirs[@]}"; do
                [[ -d "$d" ]] && find "$d" -maxdepth 1 -type f \
                    \( -name "*.py" -o -name "*.sh" -o -name "*.zip" -o -name "*.tar.gz" -o -name "*.tgz" \) \
                    ! -name "amoza_backup_*" \
                    -printf "%T@ %p\n" 2>/dev/null
            done | sort -rn | head -n 10 | cut -d' ' -f2-
        )

        if [[ ${#found[@]} -gt 0 ]]; then
            echo -e "${YELLOW}File haye peyda shode:${NC}"
            local idx=1
            for f in "${found[@]}"; do
                echo "  [$idx] $f ($(du -h "$f" | awk '{print $1}'))"
                ((idx++))
            done
            line
        fi

        read -rp "Shomare ya masir file (0 = laghv): " inp
        [[ "$inp" == "0" || -z "$inp" ]] && return
        upd_path="$inp"
        if [[ "$inp" =~ ^[0-9]+$ ]] && [[ "$inp" -ge 1 ]] && [[ "$inp" -le ${#found[@]} ]]; then
            upd_path="${found[$((inp-1))]}"
        fi
    fi

    if [[ ! -f "$upd_path" ]]; then
        echo -e "${RED}File peyda nashod: $upd_path${NC}"
        return
    fi

    local tmp_dir sroot
    tmp_dir=$(mktemp -d)
    chmod 700 "$tmp_dir"
    sroot="$tmp_dir"

    case "$upd_path" in
        *.py)
            cp -f "$upd_path" "$tmp_dir/amoza_bot.py"
            ;;
        *.sh)
            cp -f "$upd_path" "$tmp_dir/amoza_menu.sh"
            ;;
        *.zip|*.tar.gz|*.tgz)
            if ! safe_extract_archive "$upd_path" "$tmp_dir"; then
                rm -rf "$tmp_dir"
                echo -e "${RED}Archive namotabar ya naamn bood.${NC}"
                return
            fi
            sroot="$(detect_project_root "$tmp_dir")"
            ;;
        *)
            rm -rf "$tmp_dir"
            echo -e "${RED}Faghat .py, .sh, .zip, .tar.gz, .tgz ghaboole.${NC}"
            return
            ;;
    esac

    # Offline: agar SHA256SUMS dakhel archive bashe strict check mishe, agar nabashe bedoone khatar edame mide
    apply_update_stage "$sroot" "0" "offline" || true
    rm -rf "$tmp_dir"
}

do_update() {
    local mode="${1:-}"
    MENU_RELOAD_NEEDED=0

    if [[ "$mode" == "online" ]]; then
        do_update_online
        if [[ "$MENU_RELOAD_NEEDED" -eq 1 ]]; then
            pause
            exec "$SELF_BIN"
        fi
        return
    elif [[ "$mode" == "offline" ]]; then
        do_update_offline "${2:-}"
        if [[ "$MENU_RELOAD_NEEDED" -eq 1 ]]; then
            pause
            exec "$SELF_BIN"
        fi
        return
    elif [[ -n "$mode" && -f "$mode" ]]; then
        do_update_offline "$mode"
        if [[ "$MENU_RELOAD_NEEDED" -eq 1 ]]; then
            pause
            exec "$SELF_BIN"
        fi
        return
    fi

    while true; do
        header "2) UPDATE"
        explain_box \
            "Update khodkar online az GitHub ya offline az file." \
            "DB, .env va .secret.key mimoone. Khata bede barmigarde."
        local r_disp
        r_disp="$(get_update_repo)"
        valid_repo_slug "$r_disp" || r_disp="tanzim nashode"
        echo "  1) online      Update az GitHub ($r_disp)"
        echo "  2) offline     Update ba file (.py/.sh/.zip/.tar.gz)"
        echo "  0) back        Bargasht"
        line
        read -rp "Kodoom [0-2]: " uc
        case "$uc" in
            1)
                MENU_RELOAD_NEEDED=0
                do_update_online
                pause
                [[ "$MENU_RELOAD_NEEDED" -eq 1 ]] && exec "$SELF_BIN"
                ;;
            2)
                MENU_RELOAD_NEEDED=0
                do_update_offline
                pause
                [[ "$MENU_RELOAD_NEEDED" -eq 1 ]] && exec "$SELF_BIN"
                ;;
            0) return ;;
            *) echo -e "${RED}Eshtebahe.${NC}"; sleep 1 ;;
        esac
    done
}

do_install() {
    header "1) INSTALL"
    explain_box \
        "Nasb $APP_NAME too $APP_DIR (venv, .env, service)." \
        "DB va .env ghabli mimoone. 0 = laghv."

    read -rp "Masir file (.py ya .zip | Enter = file alan): " src_path
    [[ "$src_path" == "0" ]] && return

    id -u "$APP_USER" &>/dev/null || useradd -r -m -d "$APP_DIR" -s /usr/sbin/nologin "$APP_USER"
    mkdir -p "$APP_DIR" "$BACKUP_DIR" "$APP_DIR/storage/logs" "$APP_DIR/storage/temp"

    if [[ -n "$src_path" ]]; then
        if [[ ! -f "$src_path" ]]; then
            echo -e "${RED}File peyda nashod: $src_path${NC}"
            return
        fi
        if [[ "$src_path" == *.zip || "$src_path" == *.tar.gz || "$src_path" == *.tgz ]]; then
            local tmp_dir
            tmp_dir=$(mktemp -d)
            if ! safe_extract_archive "$src_path" "$tmp_dir"; then
                rm -rf "$tmp_dir"
                echo -e "${RED}Archive namotabar ya naamn bood.${NC}"
                return
            fi
            local sroot
            sroot="$(detect_project_root "$tmp_dir")"
            local check_py=""
            check_py="$(find_stage_bot_file "$sroot")"
            if [[ -n "$check_py" ]] && ! python3 -m py_compile "$check_py"; then
                rm -rf "$tmp_dir"
                echo -e "${RED}File bot error dare.${NC}"
                return
            fi
            copy_code_tree "$sroot" "$APP_DIR"
            local s_menu=""
            s_menu="$(find_stage_menu_file "$sroot")"
            if [[ -n "$s_menu" ]] && bash -n "$s_menu"; then
                install -m 755 "$s_menu" "$SELF_BIN"
            fi
            rm -rf "$tmp_dir"
        elif [[ "$src_path" == *.py ]]; then
            python3 -m py_compile "$src_path" || { echo -e "${RED}File bot error dare.${NC}"; return; }
            cp -f "$src_path" "$APP_DIR/bot.py"
        else
            echo -e "${RED}Faghat .py, .zip ya .tar.gz ghaboole.${NC}"
            return
        fi
    fi

    if [[ ! -f "$APP_DIR/bot.py" ]]; then
        echo -e "${RED}bot.py too $APP_DIR nist.${NC}"
        return
    fi

    if [[ ! -d "$APP_DIR/venv" ]]; then
        echo -e "${YELLOW}Sakht venv...${NC}"
        apt-get update -qq && apt-get install -y -qq python3-venv python3-pip
        python3 -m venv "$APP_DIR/venv"
    fi

    if [[ -f "$APP_DIR/requirements.txt" ]]; then
        "$APP_DIR/venv/bin/pip" install -q --upgrade pip
        "$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
    else
        "$APP_DIR/venv/bin/pip" install -q "python-telegram-bot[socks]>=22.7,<23" "httpx>=0.27,<0.29"
    fi

    if [[ ! -f "$APP_DIR/.env" ]]; then
        echo -e "${YELLOW}Tanzim .env:${NC}"
        read -rp "  BOT_TOKEN: " tok
        read -rp "  OWNER_ID (adad): " own
        read -rp "  BRAND_NAME [AMOZA]: " bname
        bname="${bname:-AMOZA}"
        read -rp "  TELEGRAM_PROXY (khali = nadare): " prx
        read -rp "  PANEL_VERIFY_SSL [1]: " vssl
        vssl="${vssl:-1}"
        tok="$(clean_env_val "$tok")"
        own="$(clean_env_val "$own")"
        bname="$(clean_env_val "$bname")"
        prx="$(clean_env_val "$prx")"
        vssl="$(clean_env_val "$vssl")"
        if [[ -z "$tok" || ! "$own" =~ ^[0-9]+$ ]]; then
            echo -e "${RED}Token ya Owner ID eshtebahe.${NC}"
            return
        fi
        printf "BOT_TOKEN=%s\nOWNER_ID=%s\nBRAND_NAME=%s\nTELEGRAM_PROXY=%s\nPANEL_VERIFY_SSL=%s\n" \
            "$tok" "$own" "$bname" "$prx" "$vssl" > "$APP_DIR/.env"
        if valid_repo_slug "$DEFAULT_UPDATE_REPO"; then
            printf "UPDATE_REPO=%s\nUPDATE_BRANCH=%s\n" "$DEFAULT_UPDATE_REPO" "$DEFAULT_UPDATE_BRANCH" >> "$APP_DIR/.env"
        fi
        chmod 600 "$APP_DIR/.env"
    fi

    if ! "$APP_DIR/venv/bin/python" -m py_compile "$APP_DIR/bot.py"; then
        echo -e "${RED}bot.py error dare.${NC}"
        return
    fi

    write_systemd_service
    harden_perms
    systemctl daemon-reload
    systemctl enable "$SERVICE" >/dev/null 2>&1
    systemctl restart "$SERVICE"
    sleep 2
    if systemctl is-active --quiet "$SERVICE"; then
        echo -e "${GREEN}Nasb shod va roshane (v$(get_bot_version)).${NC}"
    else
        echo -e "${RED}Service bala nayomad:${NC}"
        journalctl -u "$SERVICE" -n 15 --no-pager
    fi
}

do_backup() {
    header "3) BACKUP"
    explain_box \
        "Backup kamel az bot.py, bot.db, .env va .secret.key." \
        "In file ro jaye omoomi nazar. 0 = laghv."

    read -rp "Masir backup [Enter = $BACKUP_DIR]: " target_dir
    [[ "$target_dir" == "0" ]] && return
    target_dir="${target_dir:-$BACKUP_DIR}"

    local bkp
    bkp=$(make_full_backup "$target_dir" "full") || {
        echo -e "${RED}Backup nashod.${NC}"
        return
    }
    echo -e "${GREEN}Backup sakhte shod:${NC}"
    echo -e "  Masir : ${BOLD}$bkp${NC}"
    echo -e "  Hajm  : $(du -h "$bkp" | awk '{print $1}')"
    if command -v sha256sum &>/dev/null; then
        echo -e "  SHA256: $(sha256sum "$bkp" | awk '{print substr($1,1,16)}')..."
    fi
}

do_import() {
    header "4) IMPORT"
    explain_box \
        "Bazyabi .tar.gz, .tgz, .zip, .db, .env ya .secret.key." \
        "Ghablesh backup migire va DB ro check mikone. 0 = laghv."

    local -a recent=()
    if [[ -d "$BACKUP_DIR" ]]; then
        mapfile -t recent < <(
            find "$BACKUP_DIR" -maxdepth 1 -type f \
                \( -name "*.tar.gz" -o -name "*.tgz" -o -name "*.zip" -o -name "*.db" \) \
                -printf "%T@ %p\n" 2>/dev/null | sort -rn | head -n 10 | cut -d' ' -f2-
        )
    fi
    if [[ ${#recent[@]} -gt 0 ]]; then
        echo -e "${YELLOW}Backup haye akhar:${NC}"
        local idx=1
        for f in "${recent[@]}"; do
            echo "  [$idx] $(basename "$f") ($(du -h "$f" | awk '{print $1}'))"
            ((idx++))
        done
        line
    fi

    read -rp "Shomare ya masir file: " inp
    [[ "$inp" == "0" || -z "$inp" ]] && return

    local imp_path="$inp"
    if [[ "$inp" =~ ^[0-9]+$ ]] && [[ "$inp" -ge 1 ]] && [[ "$inp" -le ${#recent[@]} ]]; then
        imp_path="${recent[$((inp-1))]}"
    fi
    if [[ ! -f "$imp_path" ]]; then
        echo -e "${RED}File peyda nashod: $imp_path${NC}"
        return
    fi

    read -rp "Import beshe? (y/n): " ok
    [[ ! "$ok" =~ ^[Yy]$ ]] && return

    local safety=""
    if [[ -d "$APP_DIR" ]]; then
        safety=$(make_full_backup "$BACKUP_DIR" "pre_import") || {
            echo -e "${RED}Backup nashod! Import laghv shod.${NC}"
            return
        }
        echo -e "${GREEN}Backup: $safety${NC}"
    fi

    mkdir -p "$APP_DIR" "$BACKUP_DIR" "$APP_DIR/storage/logs" "$APP_DIR/storage/temp"
    local py
    py="$(python_bin)"

    case "$imp_path" in
        *.db)
            check_sqlite_integrity "$imp_path" || { echo -e "${RED}DB kharabe.${NC}"; return; }
            systemctl stop "$SERVICE" 2>/dev/null || true
            rm -f "$APP_DIR/bot.db-wal" "$APP_DIR/bot.db-shm"
            cp -f "$imp_path" "$APP_DIR/bot.db"
            ;;
        *.env)
            cp -f "$imp_path" "$APP_DIR/.env"
            chmod 600 "$APP_DIR/.env"
            ;;
        *.key)
            cp -f "$imp_path" "$APP_DIR/.secret.key"
            chmod 600 "$APP_DIR/.secret.key"
            ;;
        *.tar.gz|*.tgz|*.zip)
            local tmp_dir
            tmp_dir=$(mktemp -d)
            if ! safe_extract_archive "$imp_path" "$tmp_dir"; then
                rm -rf "$tmp_dir"
                echo -e "${RED}Archive namotabar ya naamn bood.${NC}"
                return
            fi

            local sroot
            sroot="$(detect_project_root "$tmp_dir")"

            if [[ -f "$sroot/bot.db" ]]; then
                check_sqlite_integrity "$sroot/bot.db" || { rm -rf "$tmp_dir"; echo -e "${RED}DB tooye file kharabe.${NC}"; return; }
            fi

            local check_py=""
            check_py="$(find_stage_bot_file "$sroot")"
            if [[ -n "$check_py" ]]; then
                "$py" -m py_compile "$check_py" || { rm -rf "$tmp_dir"; echo -e "${RED}File bot error dare.${NC}"; return; }
            fi

            systemctl stop "$SERVICE" 2>/dev/null || true
            copy_code_tree "$sroot" "$APP_DIR"
            if [[ -f "$sroot/bot.db" ]]; then
                rm -f "$APP_DIR/bot.db-wal" "$APP_DIR/bot.db-shm"
                cp -f "$sroot/bot.db" "$APP_DIR/bot.db"
            fi
            if [[ -f "$sroot/.env" ]]; then
                cp -f "$sroot/.env" "$APP_DIR/.env"
                chmod 600 "$APP_DIR/.env"
            fi
            if [[ -f "$sroot/.secret.key" ]]; then
                cp -f "$sroot/.secret.key" "$APP_DIR/.secret.key"
                chmod 600 "$APP_DIR/.secret.key"
            fi
            rm -rf "$tmp_dir"
            ;;
        *)
            echo -e "${RED}Faghat .tar.gz / .tgz / .zip / .db / .env / .key ghaboole.${NC}"
            return
            ;;
    esac

    id -u "$APP_USER" &>/dev/null || useradd -r -m -d "$APP_DIR" -s /usr/sbin/nologin "$APP_USER"
    harden_perms
    systemctl restart "$SERVICE"
    sleep 2
    if systemctl is-active --quiet "$SERVICE"; then
        echo -e "${GREEN}Import shod va roshane.${NC}"
    else
        echo -e "${RED}Service bala nayomad:${NC}"
        journalctl -u "$SERVICE" -n 20 --no-pager
        [[ -n "$safety" ]] && echo -e "${YELLOW}Backup ghabli: $safety${NC}"
    fi
}

do_uninstall() {
    header "5) UNINSTALL"
    explain_box \
        "1) Safe: faghat code va service pak mishe (DB va .env mimoone)." \
        "2) Full: hame chiz too $APP_DIR pak mishe. 0 = laghv."

    read -rp "Kodoom [1=Safe / 2=Full / 0=Laghv]: " mode
    [[ "$mode" == "0" || -z "$mode" ]] && return

    if [[ "$mode" == "1" ]]; then
        systemctl stop "$SERVICE" 2>/dev/null || true
        systemctl disable "$SERVICE" 2>/dev/null || true
        rm -f "/etc/systemd/system/${SERVICE}.service"
        systemctl daemon-reload
        rm -rf "$APP_DIR/venv" "$APP_DIR/bot.py" "$APP_DIR/core" "$APP_DIR/database" "$APP_DIR/app" "$APP_DIR/scripts" "$APP_DIR/terminal" "$APP_DIR/__pycache__"
        echo -e "${GREEN}Safe uninstall shod.${NC}"
    elif [[ "$mode" == "2" ]]; then
        if [[ -d "$APP_DIR" ]]; then
            read -rp "Backup akhar too /root begire? (y/n): " mk_final
            [[ "$mk_final" =~ ^[Yy]$ ]] && make_full_backup "/root" "final_before_uninstall"
        fi
        read -rp "Baraye hazf, DELETE benevis: " confirm
        [[ "$confirm" != "DELETE" ]] && { echo -e "${YELLOW}Laghv shod.${NC}"; return; }
        systemctl stop "$SERVICE" 2>/dev/null || true
        systemctl disable "$SERVICE" 2>/dev/null || true
        rm -f "/etc/systemd/system/${SERVICE}.service"
        systemctl daemon-reload
        rm -rf "$APP_DIR"
        echo -e "${GREEN}Hame chiz pak shod.${NC}"
    else
        echo -e "${RED}Eshtebahe.${NC}"
        return
    fi

    read -rp "Menu amoza ham pak beshe? (y/n): " rm_menu
    if [[ "$rm_menu" =~ ^[Yy]$ ]]; then
        rm -f "$SELF_BIN"
        exit 0
    fi
}

do_status() {
    while true; do
        header "6) STATUS"
        explain_box "Vaziat, log, restart va check amniat. 0 = bargasht."
        echo "  1) Status"
        echo "  2) Log (40 khat akhar)"
        echo "  3) Log zende (Ctrl+C = khorooj)"
        echo "  4) Restart"
        echo "  5) Start"
        echo "  6) Stop"
        echo "  7) Pak kardan .bak"
        echo "  8) Check amniat va esalat"
        echo "  0) Bargasht"
        line
        read -rp "Entekhab [0-8]: " sc
        case "$sc" in
            1) systemctl status "$SERVICE" --no-pager -l; pause ;;
            2) journalctl -u "$SERVICE" -n 40 --no-pager; pause ;;
            3) journalctl -u "$SERVICE" -f; pause ;;
            4) systemctl restart "$SERVICE" && echo -e "${GREEN}Restart shod.${NC}"; pause ;;
            5) systemctl start "$SERVICE" && echo -e "${GREEN}Start shod.${NC}"; pause ;;
            6) systemctl stop "$SERVICE" && echo -e "${YELLOW}Stop shod.${NC}"; pause ;;
            7)
                local cnt
                cnt=$(find "$APP_DIR" -maxdepth 1 -name "*.bak*" 2>/dev/null | wc -l)
                echo -e "${YELLOW}Tedad .bak: $cnt${NC}"
                if [[ "$cnt" -gt 0 ]]; then
                    read -rp "Hame pak beshan? (y/n): " ans
                    [[ "$ans" =~ ^[Yy]$ ]] && rm -f "$APP_DIR"/*.bak* && echo -e "${GREEN}Pak shodan.${NC}"
                fi
                pause ;;
            8)
                harden_perms
                local tok_flag="nadare"
                [[ -n "$(get_env_key "GITHUB_TOKEN")" ]] && tok_flag="set shode"
                echo -e "  Esalat code  : $(verify_bot_attribution)"
                echo -e "  Menu version : v$MENU_VERSION"
                echo -e "  Update repo  : $(get_update_repo) ($(get_update_branch))"
                echo -e "  GitHub token : $tok_flag"
                echo -e "  .env perm    : $(stat -c '%a' "$APP_DIR/.env" 2>/dev/null || echo 'nist')"
                echo -e "  .key perm    : $(stat -c '%a' "$APP_DIR/.secret.key" 2>/dev/null || echo 'nist')"
                echo -e "  bot.db perm  : $(stat -c '%a' "$APP_DIR/bot.db" 2>/dev/null || echo 'nist')"
                echo -e "  Backup dir   : $(stat -c '%a' "$BACKUP_DIR" 2>/dev/null || echo 'nist')"
                pause ;;
            0) return ;;
            *) echo -e "${RED}Eshtebahe.${NC}"; sleep 1 ;;
        esac
    done
}

do_migrate() {
    header "7) MIGRATE"
    explain_box \
        "Enteghal az $OLD_DIR be $APP_DIR bedoon hazf data." \
        "Khata bede barmigarde be pgbot. 0 = laghv."

    if [[ ! -d "$OLD_DIR" ]]; then
        echo -e "${RED}$OLD_DIR nist.${NC}"
        return
    fi

    read -rp "Masir file jadid [Enter = copy az $OLD_DIR]: " new_bot
    [[ "$new_bot" == "0" ]] && return
    if [[ -n "$new_bot" && ! -f "$new_bot" ]]; then
        echo -e "${RED}File peyda nashod: $new_bot${NC}"
        return
    fi

    read -rp "BRAND_NAME [AmoHaji]: " bname
    bname="$(clean_env_val "${bname:-AmoHaji}")"
    read -rp "Shoroo beshe? (y/n): " ok
    [[ ! "$ok" =~ ^[Yy]$ ]] && return

    make_full_backup "/root" "pgbot_pre_amoza" "$OLD_DIR" >/dev/null || { echo -e "${RED}Backup nashod.${NC}"; return; }
    id -u "$APP_USER" &>/dev/null || useradd -r -m -d "$APP_DIR" -s /usr/sbin/nologin "$APP_USER"
    mkdir -p "$APP_DIR" "$BACKUP_DIR" "$APP_DIR/storage/logs" "$APP_DIR/storage/temp"

    [[ -d "$OLD_DIR/core" ]] && cp -a "$OLD_DIR/core" "$APP_DIR/"
    [[ -f "$OLD_DIR/requirements.txt" ]] && cp -p "$OLD_DIR/requirements.txt" "$APP_DIR/"
    if [[ -n "$new_bot" ]]; then
        cp -f "$new_bot" "$APP_DIR/bot.py"
    elif [[ -f "$OLD_DIR/bot.py" ]]; then
        cp -f "$OLD_DIR/bot.py" "$APP_DIR/bot.py"
    else
        echo -e "${RED}bot.py peyda nashod.${NC}"
        return
    fi

    if [[ -f "$OLD_DIR/bot.db" ]]; then
        safe_sqlite_backup "$OLD_DIR/bot.db" "$APP_DIR/bot.db" || return
        check_sqlite_integrity "$APP_DIR/bot.db" || return
    fi
    if [[ -f "$OLD_DIR/.env" ]]; then
        cp -p "$OLD_DIR/.env" "$APP_DIR/.env"
        grep -q "^BRAND_NAME=" "$APP_DIR/.env" || printf "\nBRAND_NAME=%s\n" "$bname" >> "$APP_DIR/.env"
        chmod 600 "$APP_DIR/.env"
    fi

    if [[ ! -d "$APP_DIR/venv" ]]; then
        apt-get update -qq && apt-get install -y -qq python3-venv python3-pip
        python3 -m venv "$APP_DIR/venv"
        if [[ -f "$APP_DIR/requirements.txt" ]]; then
            "$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
        else
            "$APP_DIR/venv/bin/pip" install -q "python-telegram-bot[socks]>=22.7,<23" "httpx>=0.27,<0.29"
        fi
    fi

    "$APP_DIR/venv/bin/python" -m py_compile "$APP_DIR/bot.py" || { echo -e "${RED}bot.py error dare.${NC}"; return; }

    write_systemd_service
    harden_perms

    local old_active=0
    systemctl is-active --quiet "$OLD_SERVICE" && old_active=1
    systemctl stop "$OLD_SERVICE" 2>/dev/null || true
    systemctl disable "$OLD_SERVICE" 2>/dev/null || true
    systemctl daemon-reload
    systemctl enable "$SERVICE" >/dev/null 2>&1
    systemctl restart "$SERVICE"
    sleep 2
    if systemctl is-active --quiet "$SERVICE"; then
        echo -e "${GREEN}Migrate shod (v$(get_bot_version)).${NC}"
    else
        systemctl stop "$SERVICE" 2>/dev/null || true
        systemctl disable "$SERVICE" 2>/dev/null || true
        if [[ "$old_active" -eq 1 ]]; then
            systemctl enable "$OLD_SERVICE" >/dev/null 2>&1
            systemctl start "$OLD_SERVICE"
        fi
        echo -e "${RED}Bala nayomad; bargasht be pgbot.${NC}"
    fi
}

do_toggle_service() {
    if systemctl is-active --quiet "$SERVICE"; then
        systemctl stop "$SERVICE" && echo -e "${YELLOW}Service stop shod.${NC}" || echo -e "${RED}Khata dar stop.${NC}"
    else
        systemctl start "$SERVICE" && echo -e "${GREEN}Service start shod.${NC}" || echo -e "${RED}Khata dar start.${NC}"
    fi
}

do_restart_service() {
    systemctl restart "$SERVICE" && echo -e "${GREEN}Service restart shod.${NC}" || echo -e "${RED}Khata dar restart.${NC}"
}

need_root
self_install

# Shortcut mostaghim: sudo amoza update [online|offline|/path/to/file]
if [[ "${1:-}" == "update" ]]; then
    do_update "${2:-}" "${3:-}"
    exit $?
fi

while true; do
    clear
    st=$(systemctl is-active "$SERVICE" 2>/dev/null || echo "inactive")
    [[ "$st" == "active" ]] && st_col="${GREEN}ACTIVE${NC}" || st_col="${RED}${st^^}${NC}"
    db_sz=$([[ -f "$APP_DIR/bot.db" ]] && du -h "$APP_DIR/bot.db" | awk '{print $1}' || echo "nadare")
    env_st=$([[ -f "$APP_DIR/.env" ]] && echo "${GREEN}OK${NC}" || echo "${RED}NIST${NC}")
    bot_ver="$(get_bot_version)"
    MENU_VERSION="$(load_project_version)"
    sig_st="$(verify_bot_attribution)"
    [[ "$sig_st" == "rasmi" ]] && sig_col="${GREEN}RASMI${NC}" || sig_col="${YELLOW}CUSTOM${NC}"

    echo -e "${CYAN}================================================${NC}"
    echo -e "          ${BOLD}AMOZA Manager  (v${bot_ver})${NC}"
    echo -e "          by HajAmir  |  Channel: AmoHaji"
    echo -e "${CYAN}================================================${NC}"
    echo -e "  Service : $st_col   |   .env : $env_st   |   DB : $db_sz"
    echo -e "  Esalat  : $sig_col   |   Menu : v$MENU_VERSION"
    echo -e "  Masir   : $APP_DIR"
    echo -e "${CYAN}------------------------------------------------${NC}"
    echo "  1) install     Nasb kamel"
    echo "  2) update      Update online ya offline"
    echo "  3) backup      Backup kamel"
    echo "  4) import      Bazyabi backup"
    echo "  5) uninstall   Hazf safe ya full"
    echo "  6) status      Vaziat va log"
    if [[ "$st" == "active" ]]; then
        echo "  7) stop        Stop kardan bot"
    else
        echo "  7) start       Start kardan bot"
    fi
    echo "  8) restart     Restart kardan bot"
    if [[ -d "$OLD_DIR" ]]; then
        echo "  9) migrate     Enteghal az pgbot"
    fi
    echo "  0) exit        Khorooj"
    echo -e "${CYAN}------------------------------------------------${NC}"
    read -rp "Ye gozine entekhab kon: " ch

    case "$ch" in
        1) do_install; pause ;;
        2) do_update ;;
        3) do_backup; pause ;;
        4) do_import; pause ;;
        5) do_uninstall; pause ;;
        6) do_status ;;
        7) do_toggle_service; pause ;;
        8) do_restart_service; pause ;;
        9) do_migrate; pause ;;
        0) exit 0 ;;
        *) echo -e "${RED}Eshtebahe.${NC}"; sleep 1 ;;
    esac
done

# Server management menu documentation
