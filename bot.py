import os, sqlite3, json, time, logging
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

os.umask(0o077)
admin = int(os.environ['ADMIN_ID'])
group = int(os.environ['GROUP_ID'])
sheet = os.environ['SHEET_ID']
token = os.environ['BOT_TOKEN']
regions = ['TOSHKENT','NAMANGAN']
cars = ['Benzin','Elektr']
root = Path(os.getenv('DATA_DIR','data'))
root.mkdir(exist_ok=True, parents=True)
db = sqlite3.connect(root/'bonus.sqlite')
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS settings(k PRIMARY KEY,v);
CREATE TABLE IF NOT EXISTS users(uid PRIMARY KEY,phone,name,offer,accepted,state);
CREATE TABLE IF NOT EXISTS apps(id INTEGER PRIMARY KEY AUTOINCREMENT,uid,phone,name,username,region,car,created,accepted,offer,status DEFAULT 'pending',operator,decided,synced DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS pending ON apps(uid,region) WHERE status='pending';
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,method,payload,retry DEFAULT 0);
""")

def now():
    return datetime.now(ZoneInfo('Asia/Tashkent')).strftime('%Y-%m-%d %H:%M:%S')

def put(k,v):
    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(k,v))

def get(k,default=''):
    row=db.execute('SELECT v FROM settings WHERE k=?',(k,)).fetchone()
    return row[0] if row else default

for key,value in dict(TOSHKENT='+998 78 113 80 81',NAMANGAN='+998 33 113 80 85',
                      offer='https://telegra.ph/Omaviy-oferta-HUMO-taxi-komitentlar-uchun-12-24').items():
    if not get(key): put(key,value)
db.commit()

def telegram(method,**params):
    req=Request('https://api.telegram.org/bot'+token+'/'+method,
                json.dumps(params).encode(),{'Content-Type':'application/json'})
    with urlopen(req,timeout=18) as response:
        return json.load(response)['result']

def queue(method,**data):
    db.execute('INSERT INTO jobs(method,payload) VALUES(?,?)',(method,json.dumps(data)))

def buttons(*pairs):
    return {'inline_keyboard':[[{'text':t,'callback_data':c}] for t,c in pairs]}

def send(uid,text,keyboard=None):
    queue('sendMessage',chat_id=uid,text=text,**({'reply_markup':keyboard} if keyboard else {}))

def menu(uid):
    send(uid,'Bonus uchun ariza yuborishingiz mumkin.',buttons(('🎁 Bonus olish','bonus')))

def offer(uid):
    link=get('offer')
    keyboard=buttons(('✅ Oferta bilan tanishdim','accept:'+str(get('version',1))),('❌ Rad etaman','stop'))
    keyboard['inline_keyboard'].insert(0,[{'text':'📄 Ofertani o‘qish','url':link}])
    send(uid,'Ommaviy oferta bilan tanishing. Arizangizni operatorlar tekshiradi. Tasdiqlangan ma’lumotlar Google Sheets jadvaliga yoziladi.',keyboard)

def panel(uid,t):
    cmd,_,val=t.partition(' ')
    if cmd=='/stats':
        rows=db.execute('SELECT region,status,count(*) FROM apps GROUP BY region,status')
        return send(uid,'Arizalar\n'+'\n'.join(' • '.join(map(str,r)) for r in rows))
    if cmd=='/history':
        rows=db.execute('SELECT id,region,car,status FROM apps ORDER BY id DESC LIMIT 20')
        return send(uid,'Oxirgi 20 ariza\n'+'\n'.join(' • '.join(map(str,r)) for r in rows))
    if cmd in ('/add','/remove') and val.isdecimal():
        put('op'+str(int(val)),int(cmd=='/add'))
    elif cmd=='/limit' and val in ('0','1','2','day','week','month'): put('limit',val)
    elif cmd in ('/pause','/resume'): put('paused',cmd=='/pause')
    elif cmd=='/offer' and val.startswith('https://') and ' ' not in val:
        put('offer',val)
        put('version',int(get('version',1))+1)
        db.execute('UPDATE users SET accepted=NULL')
    elif cmd in ('/toshkent','/namangan') and val.removeprefix('+').isdigit() and len(val.removeprefix('+'))==12:
        put(cmd[1:].upper(),val)
    elif cmd=='/news' and val:
        put('draft',val)
        return send(uid,val,buttons(('Hammaga yuborish','broadcast')))
    elif cmd!='/admin':
        return send(uid,'Buyruqni tekshiring. /admin')
    ops=[r[0][2:] for r in db.execute("SELECT k FROM settings WHERE k LIKE 'op%' AND v=1")]
    send(uid,f"""Admin • limit {get('limit','0')} • {'yopiq' if get('paused') else 'ochiq'}
Operatorlar: {', '.join(ops) or 'faqat admin'}
/stats /history
/add ID yoki /remove ID
/limit 0 (limitsiz), 1, 2, day, week, month
/pause /resume
/offer https://...
/toshkent +998XXXXXXXXX
/namangan +998XXXXXXXXX
/news xabar""")

def decide(q,uid,data):
    m=q['message']
    if m['chat']['id']!=group or not (uid==admin or get('op'+str(uid))): return
    action,num=data.split(':')
    status='approved' if action=='yes' else 'rejected'
    op=str(uid)+' @'+q['from'].get('username','—')
    stamp=now()
    if not db.execute("UPDATE apps SET status=?,operator=?,decided=? WHERE id=? AND status='pending'",
                      (status,op,stamp,num)).rowcount: return
    a=db.execute('SELECT * FROM apps WHERE id=?',(num,)).fetchone()
    ok=status=='approved'
    label='✅ Tasdiqlandi' if ok else '❌ Rad etildi'
    queue('editMessageText',chat_id=group,message_id=m['message_id'],
          text=m['text']+'\n'+label+' • '+op+' • '+stamp,reply_markup={'inline_keyboard':[]})
    send(a['uid'],f"#{int(num):04} "+('🎉 Bonus arizangiz tasdiqlandi!' if ok else
         '❌ Arizangiz qabul qilinmadi. Batafsil ma’lumot uchun murojaat qilishingiz mumkin: '+get(a['region'])),
         buttons(('🎁 Bonus olish','bonus')))

def apply(u,user,i,j):
    uid=u['uid']
    region=regions[i]
    if db.execute("SELECT 1 FROM apps WHERE region=? AND (uid=? OR phone=?) AND status='pending'",(region,uid,u['phone'])).fetchone():
        return send(uid,'Bu hududdagi arizangiz hali ko‘rib chiqilmoqda.')
    limit=get('limit','0')
    stamp=now()
    if limit!='0':
        times=[r[0] for r in db.execute("SELECT decided FROM apps WHERE region=? AND (uid=? OR phone=?) AND status='approved'",(region,uid,u['phone']))]
        fmt={'day':'%Y%m%d','week':'%G%V','month':'%Y%m'}.get(limit)
        def period(s): return datetime.fromisoformat(s).strftime(fmt)
        if (any(period(s)==period(stamp) for s in times) if fmt else len(times)>=int(limit)):
            return send(uid,'Bu hududda bonus limitiga yetdingiz.')
    username=user.get('username','')
    n=db.execute('INSERT INTO apps(uid,phone,name,username,region,car,created,accepted,offer) VALUES(?,?,?,?,?,?,?,?,?)',
                 (uid,u['phone'],u['name'],username,region,cars[j],stamp,u['accepted'],u['offer'])).lastrowid
    send(group,f"""🎁 BONUS ARIZASI #{n:04} • {region}
👤 {u['name']}
📞 {u['phone']}
🚘 {cars[j]}
📄 Oferta bilan tanishgan • {u['accepted']}
Telegram ID {uid} • @{username or '—'}
📅 {stamp}""",buttons(('✅ Tasdiqlash',f'yes:{n}'),('❌ Rad etish',f'no:{n}')))
    send(uid,f'✅ #{n:04} arizangiz qabul qilindi. Operator javobini kuting.')

def handle(update):
    q=update.get('callback_query',{})
    m=q.get('message') or update.get('message')
    if not m: return
    user=q.get('from') or m['from']
    uid=user['id']
    data=q.get('data','')
    if q: queue('answerCallbackQuery',callback_query_id=q['id'])
    if data.startswith(('yes:','no:')): return decide(q,uid,data)
    if m['chat']['type']!='private': return
    t='' if q else m.get('text','').strip()
    if uid==admin:
        if t.startswith('/') and t!='/start': return panel(uid,t)
        if data=='broadcast' and get('draft'):
            for row in db.execute('SELECT uid FROM users WHERE accepted IS NOT NULL'):
                send(row[0],get('draft'))
            put('draft','')
            return send(uid,'Xabar navbatga qo‘shildi.')
    db.execute("INSERT OR IGNORE INTO users(uid,state) VALUES(?,'phone')",(uid,))
    u=db.execute('SELECT * FROM users WHERE uid=?',(uid,)).fetchone()
    def state(s): db.execute('UPDATE users SET state=? WHERE uid=?',(s,uid))
    if not u['phone']:
        c=m.get('contact',{})
        if c.get('user_id')!=uid:
            return send(uid,'Assalomu alaykum! WB HUMO bonus botiga xush kelibsiz. O‘z telefon raqamingizni yuboring.',
                        {'keyboard':[[{'text':'📱 Telefon raqamni yuborish','request_contact':True}]],'resize_keyboard':True})
        db.execute('UPDATE users SET phone=? WHERE uid=?',('+'+c['phone_number'].lstrip('+'),uid))
        return send(uid,'Ism va familiyangizni kiriting.',{'remove_keyboard':True})
    if not u['name']:
        if not 3<=len(t)<=80 or len(t.split())<2 or not all(x.isalpha() or x in " -‘’'ʻ`" for x in t):
            return send(uid,'Ism va familiyangizni yozing. Masalan, Ali Karimov')
        db.execute('UPDATE users SET name=? WHERE uid=?',(t,uid))
        return offer(uid)
    if data=='stop':
        db.execute('UPDATE users SET accepted=NULL,state=NULL WHERE uid=?',(uid,))
        return send(uid,'Ariza yuborilmadi. Qaytish uchun /start')
    if not u['accepted']:
        if data!='accept:'+str(get('version',1)): return offer(uid)
        db.execute("UPDATE users SET accepted=?,offer=?,state='menu' WHERE uid=?",(now(),get('offer'),uid))
        return menu(uid)
    if get('paused'): return send(uid,'Arizalar qabuli vaqtincha to‘xtatilgan.')
    if data=='bonus':
        state('region')
        return send(uid,'📍 Hududingizni tanlang',buttons(('Toshkent','r0'),('Namangan','r1'),('⬅️ Orqaga','menu')))
    if data in ('r0','r1') and u['state']=='region':
        state(data)
        return send(uid,regions[int(data[1])]+' • Avtomobilingiz turini tanlang',
                    buttons(('⛽ Benzin',data+'0'),('⚡ Elektr',data+'1'),('⬅️ Orqaga','bonus')))
    if data in ('r00','r01','r10','r11') and u['state']==data[:2]:
        state('menu')
        return apply(u,user,int(data[1]),int(data[2]))
    state('menu')
    menu(uid)

client=None
def sync(a):
    global client
    if client is None:
        import gspread
        client=gspread.service_account(filename=os.environ['GOOGLE_APPLICATION_CREDENTIALS'],
            scopes=['https://www.googleapis.com/auth/spreadsheets']).open_by_key(sheet)
    ws=client.worksheet(a['region'])
    key=f"#{a['id']:04}"
    if key not in ws.col_values(1):
        ws.append_row([key,*a['created'].split(),a['name'],a['phone'],a['region'],a['car'],
                       str(a['uid']),a['username'],a['accepted'],a['operator'],a['decided']],value_input_option='RAW')
    with db: db.execute('UPDATE apps SET synced=1 WHERE id=?',(a['id'],))

def flush():
    for job in db.execute("SELECT * FROM jobs WHERE retry<=? ORDER BY method!='answerCallbackQuery',id LIMIT 12",(time.time(),)).fetchall():
        try:
            telegram(job['method'],**json.loads(job['payload']))
        except Exception as e:
            logging.warning('Telegram job %s: %s',job['id'],type(e).__name__)
            if not isinstance(e,HTTPError) or e.code not in (400,403) or json.loads(job['payload']).get('chat_id')==group and job['method']=='sendMessage':
                with db: db.execute('UPDATE jobs SET retry=? WHERE id=?',(time.time()+30,job['id']))
                continue
        with db: db.execute('DELETE FROM jobs WHERE id=?',(job['id'],))

def backup():
    path=root/('backup-'+now()[:10]+'.sqlite')
    if path.exists(): return
    tmp=path.with_suffix('.tmp')
    dest=sqlite3.connect(tmp)
    try: db.backup(dest)
    finally: dest.close()
    tmp.replace(path)
    for old in sorted(root.glob('backup-*.sqlite'))[:-7]: old.unlink()

def run():
    import fcntl
    lock=open(root/'poll.lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if telegram('getMe')['username'].lower()!='wbhumobonus_bot':
        raise RuntimeError('Unexpected Telegram bot')
    retry=0
    while True:
        try:
            flush()
            backup()
            if time.time()>=retry:
                a=db.execute("SELECT * FROM apps WHERE status='approved' AND synced=0 ORDER BY id LIMIT 1").fetchone()
                if a:
                    try: sync(a)
                    except Exception as e:
                        logging.warning('Sheets retry: %s',type(e).__name__)
                        retry=time.time()+30
            for update in telegram('getUpdates',offset=get('offset',0),timeout=2,allowed_updates=['message','callback_query']):
                with db:
                    handle(update)
                    put('offset',update['update_id']+1)
        except Exception as e:
            logging.warning('Polling: %s',type(e).__name__)
            time.sleep(3)

if __name__=='__main__':
    run()
