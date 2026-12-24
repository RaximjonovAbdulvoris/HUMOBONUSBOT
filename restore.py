"""Restore a verified encrypted V2 backup to a NEW, offline directory only."""
import sys, os, sqlite3
from pathlib import Path
from cryptography.fernet import Fernet
os.umask(0o077)
key,backup,target=map(Path,sys.argv[1:])
vault=Fernet(key.read_bytes().strip())
db=sqlite3.connect(':memory:')
db.deserialize(vault.decrypt(backup.read_bytes()))
if db.execute('pragma integrity_check').fetchone()[0]!='ok': raise RuntimeError('integrity')
if vault.decrypt(db.execute("select v from settings where k='keycheck'").fetchone()[0])!=b'ok':
    raise RuntimeError('key mismatch')
target.mkdir(mode=0o700,exist_ok=False)
out=sqlite3.connect(target/'bonus.sqlite')
db.backup(out)
out.close()
print('Offline copy ready. Reconcile IDs, offset, payments and queued jobs before activation.')
