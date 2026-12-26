#!/usr/bin/env bash
set -euo pipefail
umask 077
cd /
test "$(id -u)" = 0 || { echo "sudo bash orqali ishga tushiring"; exit 1; }
test -d /run/systemd/system || { echo "systemd kerak"; exit 1; }
app=/opt/humobonusbot
cfg=/etc/humobonusbot
unit=/etc/systemd/system/humobonusbot.service
rev=f58311f6fac3bc25588ba2732d3b25a63ddee1e0
if [[ -e $unit || -e $app || -e /var/lib/humobonusbot ]] || id humobonusbot &>/dev/null; then
  echo "Mavjud o‘rnatma topildi. O‘zgartirilmadi."; exit 1
fi
python3 -c 'import sys; assert sys.version_info >= (3,11)' || { echo "Python 3.11+ kerak"; exit 1; }
install -d -m 700 "$cfg"
envfile=$cfg/bot.env
if [[ ! -f $envfile ]]; then
  read -rp 'GROUP_ID: ' gid
  read -rp 'ADMIN_ID: ' aid
  read -rp 'SHEET_ID: ' sid
  read -rsp 'BotFather token: ' tok
  echo
  [[ $gid =~ ^-[0-9]+$ && $aid =~ ^[0-9]+$ && $sid =~ ^[a-zA-Z0-9_-]+$ && $tok =~ ^[0-9]+:[a-zA-Z0-9_-]+$ ]] || { echo "Sozlamani tekshiring"; exit 1; }
  printf '%s\n' "GROUP_ID=$gid" "ADMIN_ID=$aid" "SHEET_ID=$sid" "BOT_TOKEN=$tok" > "$envfile"
fi
key=$cfg/service-account.json
if [[ ! -s $key ]]; then
  read -rp 'Google service account JSON faylining serverdagi to‘liq yo‘li: ' src
  install -m 600 "$src" "$key"
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
for f in bot.py requirements.txt check.py migration_test.py; do
  curl -fsS --retry 2 "https://raw.githubusercontent.com/RaximjonovAbdulvoris/HUMOBONUSBOT/$rev/$f" -o "$f"
done
python3 -m venv venv || { echo "python3-venv paketini o‘rnating"; exit 1; }
venv/bin/python -m pip install -q -r requirements.txt
venv/bin/python check.py
venv/bin/python migration_test.py
cat > preflight.py <<'PY'
import os,sys
from pathlib import Path
for line in Path('/etc/humobonusbot/bot.env').read_text().splitlines():
    k,v=line.split('=',1)
    os.environ[k]=v
os.environ['DATA_DIR']='scratch'
stage='Telegram token'
try:
    import bot as b
    me=b.telegram('getMe')
    if me['username'].lower()!='wbhumobonus_bot': raise ValueError()
    stage='Telegram webhook mavjud'
    if b.telegram('getWebhookInfo')['url']: raise ValueError()
    stage='Guruh ID yoki bot a’zoligi'
    chat=b.telegram('getChat',chat_id=b.group)
    if chat['type'] not in ('group','supergroup'): raise ValueError()
    member=b.telegram('getChatMember',chat_id=b.group,user_id=me['id'])
    if member['status'] in ('left','kicked') or not member.get('can_send_messages',True): raise ValueError()
    stage='Google Sheets API, JSON yoki jadval ruxsati'
    import gspread
    client=gspread.service_account(filename='/etc/humobonusbot/service-account.json',scopes=['https://www.googleapis.com/auth/spreadsheets'])
    book=client.open_by_key(b.sheet)
    for region in b.regions:
        stage=region+' ustunlari'
        if book.worksheet(region).row_values(1)!=['Ariza №','Sana','Vaqt','Ism-familiya','Telefon','Hudud','Avtomobil','Telegram ID','Username','Oferta bilan tanishdi','Operator','Tasdiq vaqti','Davlat raqami']: raise ValueError()
    book.worksheet('STATISTIKA')
except Exception as e:
    sys.exit(stage+' — tekshiring: '+type(e).__name__)
PY
venv/bin/python preflight.py
useradd --system --user-group --home-dir /var/lib/humobonusbot --shell /usr/sbin/nologin humobonusbot
install -d -m 755 "$app"
install -m 644 bot.py "$app/"
mv venv "$app/"
chmod -R a+rX "$app/venv"
if [[ ! -e "$cfg/bonus.key" ]]; then
  "$app/venv/bin/python" -c 'from cryptography.fernet import Fernet; open("/etc/humobonusbot/bonus.key","xb").write(Fernet.generate_key())'
fi
chgrp humobonusbot "$cfg" "$key" "$cfg/bonus.key"
chmod 640 "$cfg/bonus.key"
chmod 750 "$cfg"
chmod 640 "$key"
chmod 600 "$envfile"
cat > "$unit" <<'UNIT'
[Unit]
Description=WB HUMO Bonus Telegram
After=network-online.target
Wants=network-online.target
[Service]
User=humobonusbot
WorkingDirectory=/opt/humobonusbot
EnvironmentFile=/etc/humobonusbot/bot.env
Environment=GOOGLE_APPLICATION_CREDENTIALS=/etc/humobonusbot/service-account.json
Environment=DATA_DIR=/var/lib/humobonusbot/v2
Environment=BONUS_KEY_FILE=/etc/humobonusbot/bonus.key
StateDirectory=humobonusbot
StateDirectoryMode=0700
ExecStart=/opt/humobonusbot/venv/bin/python -B /opt/humobonusbot/bot.py
Restart=on-failure
RestartSec=10
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
UMask=0077
[Install]
WantedBy=multi-user.target
UNIT
chmod 644 "$unit"
systemctl daemon-reload
systemctl enable --now humobonusbot.service
systemctl is-active humobonusbot.service
