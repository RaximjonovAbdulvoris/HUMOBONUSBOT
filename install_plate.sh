#!/usr/bin/env bash
set -euo pipefail
umask 077
svc=humobonusbot.service
exec 9>/run/humobonus-upgrade.lock
flock -n 9
systemctl is-active --quiet "$svc"
dir=$(systemctl show "$svc" -p WorkingDirectory --value)
[[ "$dir" == /opt/humobonusbot* ]] || exit 1
cd "$dir"
state=/var/lib/humobonusbot/v2
key=/etc/humobonusbot/bonus.key
[[ -s $state/bonus.sqlite && -s $key ]] || { echo 'V2 yoki kalit topilmadi. Bot o‘zgartirilmadi.'; exit 1; }
py="$dir/env/bin/python"
[[ -x $py ]] || py="$dir/venv/bin/python"
[[ -x $py ]]
tmp=$(mktemp -d /root/humobonus-plate-XXXXXXXX)
cd "$tmp"
for f in bot.py check.py migration_test.py; do
  curl -fsSL --retry 2 "https://raw.githubusercontent.com/RaximjonovAbdulvoris/HUMOBONUSBOT/d72b1a9e2ca749a440154e9615abecd6e70a06d3/$f" -o "$f"
done
if cmp -s bot.py "$dir/bot.py"; then echo 'Yangilangan'; exit 0; fi
case "$(sha256sum "$dir/bot.py" | cut -d' ' -f1)" in
  39e9f056eefdfa37be2f13586fa02bb5246a2db3a042378d60a859052c7e2d30|82ac960bdddbde43d75ca5a9fde364d2946e61c576c543ec1fd94cb5a5231238|75813c5f02c7d34e855398f7b1e46fce6ae1c0aaf21337a3b292d26cdd40a495) ;;
  *) echo 'Versiya farq qiladi. Bot o‘zgartirilmadi.'; exit 1;;
esac
"$py" check.py
"$py" migration_test.py
cp -p "$dir/bot.py" old.py
echo "Backup: $tmp"
rollback(){
  trap - EXIT
  install -m 644 old.py "$dir/bot.py.rollback"
  mv "$dir/bot.py.rollback" "$dir/bot.py"
  systemctl restart "$svc"
  echo 'Eski kod tiklandi'
}
trap rollback EXIT
systemctl stop "$svc"
test "$(systemctl show "$svc" -p Result --value)" = success
"$py" - "$state/bonus.sqlite" "$key" <<'PY'
from pathlib import Path
import sqlite3,sys
from cryptography.fernet import Fernet
src=sqlite3.connect(Path(sys.argv[1]).as_uri()+'?mode=ro',uri=True)
dst=sqlite3.connect(':memory:')
src.backup(dst)
vault=Fernet(Path(sys.argv[2]).read_bytes().strip())
if vault.decrypt(dst.execute("select v from settings where k='keycheck'").fetchone()[0])!=b'ok': raise RuntimeError('key')
p=Path('before-plate.fernet')
p.write_bytes(vault.encrypt(dst.serialize()))
dst.deserialize(vault.decrypt(p.read_bytes()))
if dst.execute('pragma integrity_check').fetchone()[0]!='ok': raise RuntimeError('backup')
print('Backup OK')
PY
install -m 644 bot.py "$dir/bot.py.next"
mv "$dir/bot.py.next" "$dir/bot.py"
systemctl start "$svc"
pid=$(systemctl show "$svc" -p MainPID --value)
sleep 6
systemctl is-active "$svc"
test "$pid" = "$(systemctl show "$svc" -p MainPID --value)"
trap - EXIT
echo 'HUMO BONUS: oferta va aloqa yangilandi'
