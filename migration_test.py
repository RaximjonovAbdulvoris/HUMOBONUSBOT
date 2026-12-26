import os, sqlite3, tempfile, json, subprocess, sys
from pathlib import Path
with tempfile.TemporaryDirectory() as d:
    os.environ.update(DATA_DIR=d, ADMIN_ID='1',GROUP_ID='-2',BOT_TOKEN='fake',SHEET_ID='fake')
    os.environ.pop('BONUS_KEY_FILE',None)
    db=sqlite3.connect(Path(d)/'bonus.sqlite')
    db.executescript("""
CREATE TABLE IF NOT EXISTS settings(k PRIMARY KEY,v);
CREATE TABLE IF NOT EXISTS users(uid PRIMARY KEY,phone,name,offer,accepted,state);
CREATE TABLE IF NOT EXISTS apps(id INTEGER PRIMARY KEY AUTOINCREMENT,uid,phone,name,username,region,car,created,accepted,offer,status DEFAULT 'pending',operator,decided,synced DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS pending ON apps(uid,region) WHERE status='pending';
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,method,payload,retry DEFAULT 0);
""")
    db.execute("insert into users values (3,'+998000000000','Ali Karimov','https://example.org','2026-01-01','menu')")
    db.execute("insert into apps(id,uid,name,phone,username,region,car,created,accepted,offer) values(87,3,'Ali Karimov','+998000000000','abc','TOSHKENT','Benzin','2026-01-01 10:00:00','2026-01-01','https://example.org')")
    db.execute("insert into settings values('op8',1)")
    db.execute("insert into settings values('offset',12345)")
    db.execute("insert into jobs(method,payload) values('sendMessage',?)",(json.dumps({'chat_id':-2,'text':'#0087 Ali Karimov'}),))
    db.commit()
    db.close()
    subprocess.run([sys.executable,'-c','import bot as b; b.backup()'],check=True)
    assert b'Ali Karimov' not in (Path(d)/'bonus.sqlite').read_bytes()
    import bot as b
    assert b.get('offset')==12345 and b.app(87)['name']=='Ali Karimov'
    assert b.busy(3,'+998000000000','TOSHKENT')
    with b.db:
        b.decide({'message':{'chat':{'id':-2},'message_id':5,'text':'old'},'from':{'id':8}},8,'yes:87')
    assert b.app(87)['status']=='approved' and b.db.execute('select count(*) from jobs where aid=87').fetchone()[0]==0
    assert b.app(87)['plate'] is None
    b.db.execute("update users set plate=? where uid=3",(b.enc('01A123BC'),))
    b.apply(b.record(b.db.execute('select * from users').fetchone()),{},1,1)
    assert b.app(88)['region']=='NAMANGAN'
    print('Migration OK')