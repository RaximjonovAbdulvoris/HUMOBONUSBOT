#!/usr/bin/env bash
# Existing V1 installation only. Never replace a live V2 database.
set -euo pipefail
umask 077
cd /
rev=f58311f6fac3bc25588ba2732d3b25a63ddee1e0
app=/opt/humobonusbot
cfg=/etc/humobonusbot
state=/var/lib/humobonusbot
svc=humobonusbot
drop=/etc/systemd/system/humobonusbot.service.d
release=$app/release-$rev
[[ $EUID == 0 && -s $state/bonus.sqlite && -s $cfg/bot.env && -f $app/bot.py ]] || { echo 'V1 installation required'; exit 1; }
exec 9>/run/humobonus-upgrade.lock
flock -n 9
if [[ -e $drop/v2.conf || -e $state/v2 ]]; then
  echo 'V2 already staged. No changes made.'
  systemctl is-active "$svc"
  exit 0
fi
systemctl is-active --quiet "$svc" || { echo 'Check V1 service before upgrading'; exit 1; }
install -d -m 755 "$release"
cd "$release"
for f in bot.py check.py migration_test.py requirements.txt; do
  curl -fsS --retry 3 "https://raw.githubusercontent.com/RaximjonovAbdulvoris/HUMOBONUSBOT/$rev/$f" -o "$f.tmp"
  mv "$f.tmp" "$f"
done
python3 -m venv env
env/bin/python -m pip install --quiet -r requirements.txt
env/bin/python check.py
env/bin/python migration_test.py
env/bin/python -c 'import gspread; assert hasattr(gspread.Client,"set_timeout")'
chmod -R a+rX "$release"
if [[ ! -e $cfg/bonus.key ]]; then
  env/bin/python -c 'from cryptography.fernet import Fernet; open("/etc/humobonusbot/bonus.key","xb").write(Fernet.generate_key())'
fi
chown root:humobonusbot "$cfg/bonus.key"
chmod 640 "$cfg/bonus.key"
install -d -m 755 "$drop"
stage=$(mktemp -d "$state/.stage.XXXXXXXX")
resume=1
recover() {
    if [[ $resume == 1 ]]; then
        systemctl start "$svc"
        echo "V1 restarted; staging directory: $stage"
    fi
}
trap recover EXIT
systemctl stop "$svc"
export DATA_DIR="$stage" BONUS_KEY_FILE="$cfg/bonus.key"
env/bin/python - <<'PY'
import os,sqlite3,pathlib
from cryptography.fernet import Fernet
p=pathlib.Path(os.environ['DATA_DIR'])
src=sqlite3.connect('file:/var/lib/humobonusbot/bonus.sqlite?mode=ro',uri=True)
if 'tag' in [r[1] for r in src.execute('pragma table_info(apps)')]:
    raise RuntimeError('Already migrated')
if src.execute('pragma integrity_check').fetchone()[0]!='ok': raise RuntimeError('V1 integrity')
dest=sqlite3.connect(p/'bonus.sqlite')
src.backup(dest)
dest.close()
for line in pathlib.Path('/etc/humobonusbot/bot.env').read_text().splitlines():
    if '=' in line:
        k,v=line.split('=',1)
        if k in ('BOT_TOKEN','GROUP_ID','ADMIN_ID','SHEET_ID'): os.environ[k]=v
import bot as b
for table in ('apps','users','jobs'):
    sql='select count(*) from '+table
    if src.execute(sql).fetchone()[0]!=b.db.execute(sql).fetchone()[0]: raise RuntimeError(table)
for key in ('offset','limit','version','offer'):
    old=src.execute('select v from settings where k=?',(key,)).fetchone()
    if old and b.get(key)!=old[0]: raise RuntimeError(key)
if b.telegram('getMe')['username'].lower()!='wbhumobonus_bot': raise RuntimeError('Wrong bot')
b.backup(True)
print('V2 data verified')
PY
chown -R humobonusbot:humobonusbot "$stage"
cat > "$drop/v2.conf.tmp" <<UNIT
[Service]
WorkingDirectory=$release
Environment=DATA_DIR=$state/v2
Environment=BONUS_KEY_FILE=$cfg/bonus.key
ExecStart=
ExecStart=$release/env/bin/python -B $release/bot.py
UNIT
chmod 644 "$drop/v2.conf.tmp"
mv "$stage" "$state/v2"
resume=0
mv "$drop/v2.conf.tmp" "$drop/v2.conf"
systemctl daemon-reload
systemctl start "$svc"
sleep 5
systemctl is-active "$svc"
echo 'V2 active. Keep /etc/humobonusbot/bonus.key separately. Test /admin and /start.'
