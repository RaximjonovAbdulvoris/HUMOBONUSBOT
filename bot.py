from html import escape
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
import re, hashlib, hmac, secrets, fcntl, tempfile, shutil
from cryptography.fernet import Fernet
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict, deque

lock=open(root/'poll.lock','a')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
keypath=Path(os.getenv('BONUS_KEY_FILE',str(root/'bonus.key')))
db=sqlite3.connect(root/'bonus.sqlite')
db.row_factory=sqlite3.Row
db.execute('PRAGMA secure_delete=ON')
db.execute('PRAGMA busy_timeout=5000')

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


def columns(table):
    return {r[1] for r in db.execute('pragma table_info('+table+')')}

legacy='tag' not in columns('apps')
if legacy and not keypath.exists():
    with keypath.open('xb') as f:
        f.write(Fernet.generate_key())
        f.flush()
        os.fsync(f.fileno())
secret=keypath.read_bytes().strip()
cipher=Fernet(secret)

def enc(v):
    return cipher.encrypt(str(v).encode()) if v is not None else None

def dec(v):
    return cipher.decrypt(v).decode() if isinstance(v,bytes) else v

def phone_tag(v):
    return hmac.new(secret,('phone:'+v).encode(),hashlib.sha256).hexdigest() if v else None

def record(row):
    return {k:dec(row[k]) for k in row.keys()}

def app(n):
    r=db.execute('select * from apps where id=?',(n,)).fetchone()
    return record(r) if r else None

with db:
    db.execute('BEGIN IMMEDIATE')
    db.execute('CREATE TABLE IF NOT EXISTS audit(ts,actor,action,detail)')
    if legacy:
        for definition in ('tag','msg','remind DEFAULT 0','paid','revision DEFAULT 0','due DEFAULT 0','version DEFAULT 0'):
            db.execute('ALTER TABLE apps ADD COLUMN '+definition)
        for definition in ('priority DEFAULT 2','aid','attempt DEFAULT 0'):
            db.execute('ALTER TABLE jobs ADD COLUMN '+definition)
        db.execute("update apps set synced=1 where status!='approved'")
        for tab,index in [('users','uid'),('apps','id')]:
            for row in db.execute('select * from '+tab):
                vals=[enc(row[k]) for k in ('name','phone')]
                extra=''
                if tab=='apps':
                    extra=',tag=?,username=?'
                    vals.extend([phone_tag(row['phone']),enc(row['username'])])
                db.execute(f'update {tab} set name=?,phone=?{extra} where {index}=?',vals+[row[index]])
        for row in db.execute('select * from jobs'):
            obj=json.loads(row['payload'])
            m=re.search(r'#(\d+)',obj.get('text',''))
            target=obj.get('chat_id')
            aid=int(m[1]) if m and target==group and row['method']=='sendMessage' else None
            if m and target!=group and 'Ariza yuborildi' in obj.get('text',''):
                obj['text']='Ariza saqlandi. Holatini «📋 Arizalarim» orqali tekshiring.'
            db.execute('update jobs set payload=?,aid=?,priority=? where id=?',(enc(json.dumps(obj)),aid,1 if aid else 2,row['id']))
        for row in db.execute('select * from users where accepted is not null'):
            db.execute('insert into audit values(?,?,?,?)',(row['accepted'],row['uid'],'legacy_offer',enc(row['offer'])))
        db.execute("insert or replace into settings values('keycheck',?)",(enc('ok'),))
        db.execute("update settings set v='' where k='draft'")
        db.execute("insert or replace into settings values('vacuum',1)")
    for table in ('apps','users'):
        if 'plate' not in columns(table):
            db.execute('ALTER TABLE '+table+' ADD COLUMN plate BLOB')
    if dec(get('keycheck'))!='ok': raise RuntimeError('Key mismatch')
    db.execute('CREATE INDEX IF NOT EXISTS ix_check ON apps(region,status,synced,due)')
    db.execute('CREATE INDEX IF NOT EXISTS ix_due ON apps(synced,due)')
    db.execute('CREATE INDEX IF NOT EXISTS ix_tag ON apps(region,tag)')
    db.execute('CREATE INDEX IF NOT EXISTS ix_uid ON apps(uid,id)')
    db.execute('CREATE INDEX IF NOT EXISTS ix_jobs ON jobs(priority,id)')
if get('vacuum'):
    db.execute('VACUUM')
    with db: put('vacuum',0)

def log(actor,action,detail=''):
    db.execute('insert into audit values(?,?,?,?)',(now(),actor,action,enc(detail)))

def alert(key,text):
    if float(get('alert:'+key,0))<time.time():
        put('alert:'+key,time.time()+900)
        queue('sendMessage',priority=1,chat_id=admin,text='⚠️ '+text)

def admin_keys():
    rows=[[('📊 Statistika','stats'),('👥 Operatorlar','ops')],
          [('📋 Arizalar','history'),('🔍 Qidiruv','find')],
          [('🎁 Limit','limits'),('📢 Reklama','news')],
          [('📄 Oferta','offer'),('📞 Aloqa','contacts')],
          [('💾 Zaxira','backup'),('🧾 Tarix','audit')],
          [('🟢 Qabulni yoqish','resume') if get('paused') else ('🔴 Qabulni to‘xtatish','pause')]]
    return {'inline_keyboard':[[{'text':t,'callback_data':'adm:'+c} for t,c in row] for row in rows]}

def details(n):
    a=app(n)
    if not a: return send(admin,'Ariza topilmadi.')
    keys=[]
    if a['status']=='approved' and not a['paid']:
        keys.append(('💳 To‘langan deb belgilash','paid'))
    if a['status'] in ('approved','rejected') and not a['paid']:
        keys.append(('↩️ Qayta tekshirish','reopen'))
    if a['status']=='pending':
        keys.append(('📨 Guruhga qayta yuborish','resend'))
    send(admin,f"#{n:04} · {a['region']} · {a['car']} · {a['plate'] or '—'}\n{a['name']} · {a['phone']}\n{a['status']} · {a['operator'] or '—'}\nTo‘langan vaqt: {a['paid'] or '—'}",
         buttons(*[(t,f"ask:{k}:{n}:{a['version']}") for t,k in keys]) if keys else None)

def copy_controls(a, controls=None):
    rows = []
    for icon, value in [('📞', a['phone']), ('🚘', a['plate'])]:
        if value:
            rows.append([{'text': f'{icon} {value}', 'copy_text': {'text': value}}])
    if controls:
        rows.extend(controls['inline_keyboard'])
    return {'inline_keyboard': rows}


def driver_body(a):
    return f"""<b>Haydovchi</b>
👤 {escape(a['name'])}
📞 <code>{escape(a['phone'])}</code>
🚘 {a['car']}
🔢 Davlat raqami: <code>{a['plate'] or '—'}</code>
📄 Oferta bilan tanishgan · {a['accepted']}
🆔 <code>{a['uid']}</code> · @{escape(a['username'] or '—')}
📅 {a['created']}"""


def review(a):
    n=a['id']
    suffix=f":{a['revision']}" if a['revision'] else ''
    card(group,f"🎁 #{n:04} · {a['region']}",driver_body(a)+'\n\n⏳ <b>Ko‘rib chiqilmoqda</b>',copy_controls(a,buttons(('✅ Tasdiqlash',f'yes:{n}'+suffix),('❌ Rad etish',f'no:{n}'+suffix))))
    db.execute('update jobs set priority=1,aid=? where id=last_insert_rowid()',(n,))

def admin_action(data):
    if data.startswith('adm:'):
        if re.fullmatch(r'adm:(stats|ops|history|find( #\d+)?|limits|news|offer|contacts|backup|audit|resume|pause|limit (0|1|2|day|week|month))',data):
            return panel(admin,'/'+data[4:])
        return
    if data.startswith('post:'):
        if data[5:]!=get('draft_id') or not get('draft'): return send(admin,'Bu xabar eskirgan.')
        body=dec(get('draft'))
        for row in db.execute('select uid from users where accepted is not null'):
            queue('sendMessage',priority=5,chat_id=row[0],text=body)
        put('draft','')
        log(admin,'broadcast',body)
        return send(admin,'Reklama navbatga qo‘shildi.')
    match=re.fullmatch(r'(ask|do):(paid|reopen|resend):(\d+):(\d+)',data)
    if not match: return
    stage,op,num,v=match.groups()
    n=int(num)
    a=app(n)
    if not a or a['version']!=int(v): return send(admin,'Ariza o‘zgargan. Qayta oching.')
    if stage=='ask':
        title={'paid':'To‘lov amalga oshirilganini qayd etish','reopen':'Qarorni bekor qilish va qayta tekshirish','resend':'Qayta yuborish'}[op]
        return send(admin,f'#{n:04} · {title}?',buttons(('Tasdiqlash',data.replace('ask:','do:'))))
    if op=='paid' and a['status']=='approved' and not a['paid']:
        db.execute('update apps set paid=?,version=version+1 where id=?',(now(),n))
        send(a['uid'],f'✅ #{n:04} bo‘yicha operator to‘lovni qayd etdi.',HOME)
    elif op=='reopen' and a['status'] in ('approved','rejected') and not a['paid']:
        if busy(a['uid'],a['phone'],a['region']) or limited(a['uid'],a['phone'],a['region'],n):
            return send(admin,'Boshqa ariza yoki limit sabab qayta ochilmadi.')
        db.execute("""update apps set status='pending',msg=NULL,operator=NULL,decided=NULL,revision=revision+1,
            version=version+1,synced=?,due=0,remind=0 where id=?""",(0 if a['status']=='approved' else 1,n))
        send(a['uid'],f'#{n:04} bo‘yicha oldingi qaror bekor qilindi. Ariza qayta tekshiriladi.',HOME)
        review(app(n))
    elif op=='resend' and a['status']=='pending':
        db.execute('delete from jobs where aid=?',(n,))
        db.execute('update apps set version=version+1 where id=?',(n,))
        review(a)
    else: return
    log(admin,op,json.dumps(a))
    details(n)


for key,value in dict(TOSHKENT='+998 78 113 80 81',NAMANGAN='+998 33 113 80 85',
                      offer='https://telegra.ph/Omaviy-oferta-HUMO-taxi-komitentlar-uchun-12-24').items():
    if not get(key): put(key,value)
db.commit()

def telegram(method,**params):
    req=Request('https://api.telegram.org/bot'+token+'/'+method,
                json.dumps(params).encode(),{'Content-Type':'application/json'})
    with urlopen(req,timeout=18) as response:
        return json.load(response)['result']


PACKS=('logowbtg','NewsEmoji','statuswb','ApplicationEmoji','FinanceEmoji','TONEmoji','IslomjonAnimeEmoji')
icons=json.loads(get('icon_cache','{}'))
cooldown={}

def refresh_icons():
    def fetch(name):
        try:
            return telegram('getStickerSet',name=name)['stickers']
        except Exception:
            logging.warning('Emoji pack unavailable: %s',name)
            return []
    fresh={}
    with ThreadPoolExecutor(max_workers=7) as pool:
        packs=list(pool.map(fetch,PACKS))
    for name,stickers in zip(PACKS,packs):
        for item in stickers:
            key=item.get('emoji','').replace('\ufe0f','')
            ident=item.get('custom_emoji_id','')
            if not key or not ident.isdecimal(): continue
            if name=='logowbtg':
                fresh.setdefault('🚕',ident)
                if key=='🚕': fresh['🚕']=ident
            else:
                fresh.setdefault(key,ident)
    for symbol,aliases in {'🎁':'🎉💰','✅':'✔☑','🚘':'🚗','📋':'📝','📱':'📞','📄':'📃','⏳':'🕐','❌':'✖','📞':'☎'}.items():
        for alt in aliases:
            if alt in fresh: fresh.setdefault(symbol,fresh[alt])
    icons.update(fresh)
    logging.info('Custom emoji loaded: %d',len(icons))

def decorate(payload):
    out=json.loads(json.dumps(payload))
    markup=out.get('reply_markup',{})
    for row in markup.get('keyboard',[]) + markup.get('inline_keyboard',[]):
        for btn in row:
            prefix,_,label=btn['text'].partition(' ')
            ident=icons.get(prefix.replace('\ufe0f',''))
            if ident and label:
                btn.update(icon_custom_emoji_id=ident,text=label)
    if out.get('parse_mode')=='HTML':
        def wrap(match):
            glyph=match[0]
            ident=icons.get(glyph.replace('\ufe0f',''))
            return f'<tg-emoji emoji-id="{ident}">{glyph}</tg-emoji>' if ident else glyph
        out['text']=re.sub(r'🚕|🎁|📋|📞|📄|📍|⛽|⚡|✅|❌|👤|📱|🚘|⏳|🎉|👋|📅|💬|🆔',wrap,out['text'])
    return out

def deliver(method,payload):
    global cooldown
    scope=payload.get('chat_id')
    if icons and time.time()>=cooldown.get(scope,0) and 'text' in payload:
        styled=decorate(payload)
        if styled!=payload:
            try:
                return telegram(method,**styled)
            except HTTPError as err:
                if err.code!=400: raise
                cooldown[scope]=time.time()+300
                logging.warning('Custom emoji rejected; retrying standard controls')
    return telegram(method,**payload)

def queue(method,priority=2,**data):
    db.execute('INSERT INTO jobs(method,payload,priority) VALUES(?,?,?)',(method,enc(json.dumps(data)),0 if method=="answerCallbackQuery" else priority))

def buttons(*pairs):
    return {'inline_keyboard':[[{'text':t,'callback_data':c,**({'style':'success' if c.startswith('yes:') else 'danger'} if c.startswith(('yes:','no:')) else {})}] for t,c in pairs]}

def send(uid,text,keyboard=None):
    queue('sendMessage',chat_id=uid,text=text,**({'reply_markup':keyboard} if keyboard else {}))

BONUS='🎁 Bonus olish'
STATUS='📋 Arizalarim'
CONTACT='📞 HUMO bilan bog‘lanish'
BACK='⬅️ Orqaga'
READ='📄 Ommaviy oferta'
ACCEPT='✅ Oferta bilan tanishdim'
STOP='❌ Rad etaman'
CITIES=['📍 Toshkent','📍 Namangan']
VEHICLES=['⛽ Benzin','⚡ Elektr']

def keyboard(*rows):
    styles={'✅ Arizani yuborish':'success','❌ Bekor qilish':'danger',BONUS:'success',ACCEPT:'success',STOP:'danger',**{x:'primary' for x in CITIES+VEHICLES}}
    def key(label):
        if isinstance(label,dict): return label
        return {'text':label,**({'style':styles[label]} if label in styles else {})}
    return {'keyboard':[[key(x) for x in row] for row in rows],
            'resize_keyboard':True,'is_persistent':True,'input_field_placeholder':'Quyidagi tugmalardan tanlang'}

HOME=keyboard([BONUS],[STATUS,CONTACT],[READ])
def card(uid,title,body,kb=HOME):
    queue('sendMessage',chat_id=uid,text=f'<b>{escape(title)}</b>\n\n{body}',
          parse_mode='HTML',reply_markup=kb,link_preview_options={'is_disabled':True})

def menu(uid):
    card(uid,'🚕 WB HUMO BONUS',
         '🎁 <b>Bonusga ariza yuboring</b>\nDavlat raqami, hudud va avtomobil turini tanlash kifoya.\n\n'
         '📋 <b>Arizalarim</b> — arizangiz holatini tekshiring.\n'
         '📞 <b>HUMO bilan bog‘lanish</b> — telefon va Telegram.\n✏️ Ismni tuzatish — /edit')

def offer(uid,preview=False):
    link=escape(get('offer'),quote=True)
    if not preview:
        db.execute('UPDATE users SET state=? WHERE uid=?',('offer:'+str(get('version',1)),uid))
    card(uid,'📄 Ommaviy oferta' if preview else '📄 Bonus olish  •  Ommaviy oferta',
         f'<a href="{link}">Oferta matnini ochish ↗</a>\n\n'
         'Arizangizni operatorlar tekshiradi. Tasdiqlangan ariza ma’lumotlari Google Sheets jadvalida saqlanadi.'
         +('' if preview else '\n\nO‘qib chiqqach, pastdagi tugmani bosing.'),
         HOME if preview else keyboard([ACCEPT],[STOP]))
    voice=get('offer_voice')
    if voice:
        job=db.execute('select id,payload from jobs where id=last_insert_rowid()').fetchone()
        payload=json.loads(dec(job['payload']))
        payload['_offer_voice']=voice
        db.execute('update jobs set payload=? where id=?',(enc(json.dumps(payload)),job['id']))

def history(uid):
    labels={'cancelled':'Bekor qilindi','pending':'⏳ Ko‘rib chiqilmoqda','approved':'✅ Tasdiqlandi','rejected':'❌ Qabul qilinmadi'}
    rows=db.execute('SELECT * FROM apps WHERE uid=? ORDER BY id DESC LIMIT 5',(uid,))
    parts=[f"<b>#{a['id']:04} · {a['region'].title()} · {a['car']} · {a['plate'] or '—'}</b>\n{a['created'][:16]}  •  {'💳 To‘lov qayd etildi' if a['paid'] else labels[a['status']]}" for a in rows]
    card(uid,'📋 Oxirgi arizalarim','\n\n'.join(parts) or 'Hozircha arizangiz yo‘q. Boshlash uchun «🎁 Bonus olish»ni bosing.')

    pending=db.execute("select id from apps where uid=? and status='pending'",(uid,)).fetchall()
    if pending: send(uid,'Kutilayotgan arizalar',buttons(*[(f"Bekor qilish #{r[0]:04}",f"cancel:{r[0]}") for r in pending]))

def panel(uid,t):
    cmd,_,val=t.partition(' ')
    log(uid,cmd,val)
    if cmd=='/backup':
        put('backup_requested',1)
        return send(uid,'Zaxira navbatga qo‘shildi.')
    if cmd=='/audit':
        return send(uid,'Oxirgi amallar\n'+'\n'.join(f'{r[0]} · {r[1]} · {r[2]}' for r in db.execute('select * from audit order by rowid desc limit 20')))
    if cmd=='/ops':
        rows=db.execute("select operator,status,count(*) from apps where operator is not null group by operator,status order by count(*) desc limit 40")
        return send(uid,'/add ID · /remove ID\nOperatorlar va qarorlar\n'+'\n'.join(' · '.join(map(str,r)) for r in rows))
    if cmd=='/limits':
        return send(uid,'Har bir hudud uchun limit',buttons(*[(title,'adm:limit '+key) for title,key in zip(['Cheklanmagan','Bir','Ikki','Kunlik','Haftalik','Oylik'],['0','1','2','day','week','month'])]))
    if cmd in ('/contacts','/offer','/news') and not val:
        return send(uid,{'/contacts':'/toshkent +998XXXXXXXXX\n/namangan +998XXXXXXXXX','/offer':'/offer https://...','/news':'/news Xabar matni'}[cmd])
    if cmd=='/find':
        value=re.sub(r'[\s()+-]','',val)
        if not re.fullmatch(r'#?[0-9]{1,15}',value):
            return send(uid,'/find #0001 yoki /find +998XXXXXXXXX')
        if value.startswith('#') or len(value)<9: return details(int(value.lstrip('#')))
        tag=phone_tag('+'+('998' if len(value)==9 else '')+value)
        ids=[r[0] for r in db.execute('select id from apps where tag=? order by id desc limit 15',(tag,))]
        return send(uid,'Arizani tanlang' if ids else 'Topilmadi',buttons(*[(f'#{n:04}',f'adm:find #{n}') for n in ids]) if ids else None)
    if cmd=='/stats':
        rows=db.execute('SELECT region,status,count(*),count(paid) FROM apps GROUP BY region,status')
        return send(uid,'Hudud · holat · jami · to‘langan\n'+'\n'.join(' • '.join(map(str,r)) for r in rows))
    if cmd=='/history':
        rows=db.execute('SELECT id,region,car,status FROM apps ORDER BY id DESC LIMIT 20')
        return send(uid,'Batafsil ko‘rish: /find #0001\nOxirgi 20 ariza\n'+'\n'.join(' • '.join(map(str,r)) for r in rows))
    if cmd in ('/add','/remove') and val.isdecimal() and len(val)<=18:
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
        put('draft',enc(val))
        put('draft_id',secrets.token_hex(6))
        return send(uid,val,buttons(('Hammaga yuborish','post:'+get('draft_id'))))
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
/voice · /novoice\n/news xabar""",admin_keys())

def decide(q,uid,data):
    m=q['message']
    if m['chat']['id']!=group or not (uid==admin or get('op'+str(uid))): return
    action,num,*rev=data.split(':')
    current=app(num)
    if not current or (rev or ['0'])!=[str(current['revision'])]: return
    status='approved' if action=='yes' else 'rejected'
    op=str(uid)+' @'+q['from'].get('username','—')
    stamp=now()
    if not db.execute("UPDATE apps SET status=?,operator=?,decided=?,version=version+1,synced=CASE WHEN ?='approved' THEN 0 ELSE synced END,due=0 WHERE id=? AND status='pending'",
                      (status,op,stamp,status,num)).rowcount: return
    a=db.execute('SELECT * FROM apps WHERE id=?',(num,)).fetchone()
    log(uid,status,num)
    db.execute('delete from jobs where aid=?',(int(num),))
    ok=status=='approved'
    label='✅ Tasdiqlandi' if ok else '❌ Rad etildi'
    queue('editMessageText',chat_id=group,message_id=m['message_id'],
          text=f"<b>🎁 #{int(num):04} · {current['region']}</b>\n\n"+driver_body(current)+'\n'+'\n<b>'+label+'</b> • '+escape(op)+' • '+stamp,parse_mode='HTML',reply_markup=copy_controls(current))
    card(a['uid'],'🎉 Arizangiz tasdiqlandi!' if ok else '❌ Arizangiz qabul qilinmadi',
         f"<b>#{int(num):04}  ·  {a['region'].title()}</b>  ·  {a['car']}\n\n"+
         ('HUMO Taxi bilan hamkorligingiz uchun rahmat!' if ok else
          'Batafsil ma’lumot uchun bog‘laning.\n📞 <b>'+escape(get(a['region']))+'</b>'))

def busy(uid,phone,region):
    return db.execute("SELECT 1 FROM apps WHERE region=? AND (uid=? OR tag=?) AND status='pending'",(region,uid,phone_tag(phone))).fetchone()

def limited(uid,phone,region,exclude=0):
    limit=get('limit','0')
    if limit=='0': return False
    fmt={'day':'%Y%m%d','week':'%G%V','month':'%Y%m'}.get(limit)
    times=[r[0] for r in db.execute("SELECT decided FROM apps WHERE region=? AND (uid=? OR tag=?) AND status='approved' AND id!=?",(region,uid,phone_tag(phone),exclude))]
    if not fmt: return len(times)>=int(limit)
    return any(datetime.fromisoformat(s).strftime(fmt)==datetime.fromisoformat(now()).strftime(fmt) for s in times)

def plate_prompt(uid):
    db.execute("update users set state='plate',plate=NULL where uid=?",(uid,))
    card(uid,'🚘 Bonus olish  •  1/3','Avtomobilingiz davlat raqamini kiriting.\n\nMasalan, <b>01 A 123 BC</b> yoki <b>01 123 ABC</b>.',keyboard([BACK]))

def normalize_plate(text):
    clean=re.sub(r'[\s-]+','',text.upper())
    if re.fullmatch(r'[0-9]{2}(?:[A-Z][0-9]{3}[A-Z]{2}|[0-9]{3}[A-Z]{3})',clean):
        return clean

def apply(u,user,i,j):
    if not u['plate']: return plate_prompt(u['uid'])
    uid=u['uid']
    region=regions[i]
    if busy(uid,u['phone'],region): return send(uid,'Bu hududda arizangiz hali tekshiruvda.',HOME)
    if limited(uid,u['phone'],region): return send(uid,'Bu hududda bonus limitiga yetdingiz.',HOME)
    n=db.execute('INSERT INTO apps(uid,phone,name,username,region,car,created,accepted,offer,tag,plate,synced) VALUES(?,?,?,?,?,?,?,?,?,?,?,1)',
        (uid,enc(u['phone']),enc(u['name']),enc(user.get('username','')),region,cars[j],now(),u['accepted'],u['offer'],phone_tag(u['phone']),enc(u['plate']))).lastrowid
    db.execute('update apps set revision=? where id=?',(secrets.randbits(40)+1,n))
    log(uid,'created',n)
    send(uid,f'📥 #{n:04} saqlandi. Operatorga yuborilmoqda.',HOME)
    review(app(n))

CONFIRM='✅ Arizani yuborish'
EDIT='✏️ Ismni tuzatish'
CANCEL='❌ Bekor qilish'
def preview(u,i,j):
    if not u['plate']: return plate_prompt(u['uid'])
    db.execute('update users set state=? where uid=?',(f'check{i}{j}',u['uid']))
    card(u['uid'],'📋 Ma’lumotlarni tekshiring',f"👤 {escape(u['name'])}\n📞 <code>{escape(u['phone'])}</code>\n📍 {regions[i].title()}\n🚘 {cars[j]}\n🔢 <code>{u['plate']}</code>",
         keyboard([CONFIRM],['🔢 Raqamni tuzatish'],[EDIT,BACK],[CANCEL]))

def cancel(uid,n):
    a=app(n)
    if not a or a['uid']!=uid or a['status']!='pending': return send(uid,'Ariza allaqachon ko‘rib chiqilgan.',HOME)
    db.execute("update apps set status='cancelled',version=version+1 where id=?",(n,))
    db.execute("delete from jobs where aid=?",(n,))
    if a['msg']:
        queue('editMessageText',chat_id=group,message_id=a['msg'],text=f'#{n:04} · Haydovchi bekor qildi.',reply_markup={'inline_keyboard':[]})
    log(uid,'cancelled',n)
    send(uid,f'#{n:04} bekor qilindi.',HOME)

rates=defaultdict(deque)
def throttle(uid):
    stamp=time.monotonic()
    hits=rates[uid]
    while hits and hits[0]<stamp-5: hits.popleft()
    if len(hits)>=20: return True
    hits.append(stamp)
    return False

def handle(update):
    q=update.get('callback_query',{})
    m=q.get('message') or update.get('message')
    if not m: return
    user=q.get('from') or m['from']
    uid=user['id']
    data=q.get('data','')
    if q: queue('answerCallbackQuery',callback_query_id=q['id'])
    if re.fullmatch(r'(yes|no):[0-9]{1,18}(:[0-9]{1,18})?',data): return decide(q,uid,data)
    if m['chat']['type']!='private': return
    t='' if q else m.get('text','').strip()
    if t in ('📞 Bog‘lanish','Bog‘lanish'): t=CONTACT
    for label in [BONUS,STATUS,CONTACT,BACK,READ,ACCEPT,STOP,CONFIRM,EDIT,CANCEL,*CITIES,*VEHICLES]:
        if t==label.partition(' ')[2]: t=label
    if uid==admin:
        if t in ('/sticker','/nosticker'): log(uid,t)
        if t.split('@')[0] == '/voice':
            voice=m.get('reply_to_message',{}).get('voice',{})
            if not voice.get('file_id'):
                return send(uid,'Ovozli xabar yuboring va unga javoban /voice yozing.')
            put('offer_voice',voice['file_id'])
            log(uid,'offer_voice_set')
            return send(uid,'✅ Ovozli xabar saqlandi. «📄 Ommaviy oferta» orqali tekshiring.')
        if t=='/novoice':
            put('offer_voice','')
            log(uid,'offer_voice_removed')
            return send(uid,'Oferta uchun ovozli xabar o‘chirildi.')
        if t=='/sticker':
            sticker=m.get('reply_to_message',{}).get('sticker',{})
            if sticker.get('type')=='regular':
                put('welcome_sticker',sticker['file_id'])
                return send(uid,'✅ /start uchun stiker saqlandi.')
            return send(uid,'Stiker yuboring va unga javoban /sticker yozing.')
        if t=='/nosticker':
            put('welcome_sticker','')
            return send(uid,'Stiker o‘chirildi.')
        if t.startswith('/') and t not in ('/start','/edit'): return panel(uid,t)
        if data.startswith(('adm:','ask:','do:','post:')): return admin_action(data)
    if data.startswith('cancel:') and data[7:].isdigit(): return cancel(uid,int(data[7:]))
    if uid!=admin and not q and throttle(uid): return
    db.execute("INSERT OR IGNORE INTO users(uid,state) VALUES(?,'phone')",(uid,))
    u=record(db.execute('SELECT * FROM users WHERE uid=?',(uid,)).fetchone())
    def state(s): db.execute('UPDATE users SET state=? WHERE uid=?',(s,uid))
    if t=='/start' and get('welcome_sticker'):
        queue('sendSticker',chat_id=uid,sticker=get('welcome_sticker'))
    if not u['phone']:
        c=m.get('contact',{})
        if c.get('user_id')!=uid:
            return card(uid,'🚕 WB HUMO BONUS','👋 Assalomu alaykum!\n\n<b>📱 1/2  •  Telefon raqami</b>\nRo‘yxatdan o‘tish uchun o‘z raqamingizni yuboring.',
                        keyboard([{'text':'📱 Telefon raqamni yuborish','style':'success','request_contact':True}]))
        db.execute('UPDATE users SET phone=? WHERE uid=?',(enc('+'+c['phone_number'].lstrip('+')),uid))
        return card(uid,'👤 2/2  •  Ism va familiya','Ism va familiyangizni yozing.\nMasalan, <i>Ali Karimov</i>',{'remove_keyboard':True})
    if not u['name'] or u['state']=='edit':
        if t in (BACK,'/start') and u['name']:
            state('menu')
            return menu(uid)
        if t in (BONUS,STATUS,CONTACT,READ,ACCEPT,STOP,CONFIRM,EDIT,CANCEL,BACK) or not 3<=len(t)<=80 or len(t.split())<2 or any(sum(c.isalpha() for c in part)<2 for part in t.split()) or not all(x.isalpha() or x in " -‘’'ʻ`" for x in t):
            return send(uid,'Ism va familiyangizni yozing. Masalan, Ali Karimov')
        db.execute('UPDATE users SET name=? WHERE uid=?',(enc(t),uid))
        state('menu')
        return menu(uid)
    if not q:
        actions={BONUS:'bonus',STOP:'stop',BACK:'bonus' if u['state'] in ('r0','r1') else 'menu'}
        if u['state']=='offer:'+str(get('version',1)):
            actions[ACCEPT]='accept:'+str(get('version',1))
        if u['state']=='region' and t in CITIES:
            data='r'+str(CITIES.index(t))
        elif u['state'] in ('r0','r1') and t in VEHICLES:
            data=u['state']+str(VEHICLES.index(t))
        else:
            data=actions.get(t,'')
    if t in (STATUS,CONTACT,READ):
        state('menu')
        if t==STATUS: return history(uid)
        if t==READ: return offer(uid,True)
        return card(uid,'📞 HUMO bilan bog‘lanish',
                    f"Telefon: <b>{escape(get('TOSHKENT'))}</b>\n"
                    'Telegram admini: <a href="https://t.me/wb_taxi_Humo">@wb_taxi_Humo</a>')
    if t=='/start' or data=='stop':
        state('menu')
        return menu(uid)
    if data=='bonus' and t!=BACK:
        if get('paused'): return send(uid,'Arizalar qabuli vaqtincha to‘xtatilgan.',HOME)
        return offer(uid)
    version=str(get('version',1))
    if (u['state'] or '').startswith('offer:'):
        if u['state']!='offer:'+version: return offer(uid)
        if data!='accept:'+version:
            return send(uid,'Davom etish uchun ofertani tasdiqlang.',keyboard([ACCEPT],[STOP]))
        if get('paused'):
            state('menu')
            return send(uid,'Qabul vaqtincha to‘xtatilgan.',HOME)
        log(uid,'offer',json.dumps([version,get('offer')]))
        db.execute("UPDATE users SET accepted=?,offer=? WHERE uid=?",(now(),get('offer'),uid))
        return plate_prompt(uid)
    if t in ('🔢 Raqamni tuzatish','Raqamni tuzatish') and (u['state'] or '').startswith('check') and u['accepted']:
        return plate_prompt(uid)
    if t==EDIT or t=='/edit':
        state('edit')
        return send(uid,'Ism va familiyangizni kiriting. Keyin hududni qayta tanlang.',keyboard([BACK]))
    if not u['accepted'] and u['state']!='menu': return offer(uid)
    if (u['state'] or '').startswith('check'):
        if t==CONFIRM:
            state('menu')
            if get('paused'): return send(uid,'Qabul to‘xtatilgan.',HOME)
            return apply(u,user,int(u['state'][-2]),int(u['state'][-1]))
        if t==BACK: data='bonus'
    if get('paused') and data.startswith(('bonus','r')):
        return send(uid,'Arizalar qabuli vaqtincha to‘xtatilgan.',HOME)
    if u['state']=='plate' and t not in (BACK,CANCEL,'/start') and not q:
        if get('paused'): return send(uid,'Qabul vaqtincha to‘xtatilgan.',HOME)
        plate=normalize_plate(t)
        if not plate: return send(uid,'Raqamni tekshiring. Masalan, 01A123BC yoki 01123ABC.',keyboard([BACK]))
        db.execute('update users set plate=? where uid=?',(enc(plate),uid))
        data='bonus'
    if t==BACK and u['state']=='region': return plate_prompt(uid)
    if data=='bonus':
        state('region')
        return card(uid,'🎁 Bonus olish  •  2/3','📍 Qaysi hududda ishlaysiz?',keyboard(CITIES,[BACK]))
    if data in ('r0','r1') and u['state']=='region':
        state(data)
        return card(uid,'🚘 Bonus olish  •  3/3',f'📍 {regions[int(data[1])].title()}\n\nAvtomobilingiz turini tanlang.',keyboard(VEHICLES,[BACK]))
    if data in ('r00','r01','r10','r11') and u['state']==data[:2]:
        state('menu')
        return preview(u,int(data[1]),int(data[2]))
    state('menu')
    menu(uid)


class Sheet:
    def __init__(self,region):
        self.region=region
        self.ws=None
        self.index={}
        self.next_scan=0

    def connect(self):
        if self.ws is None:
            import gspread
            api=gspread.service_account(filename=os.environ['GOOGLE_APPLICATION_CREDENTIALS'],
                scopes=['https://www.googleapis.com/auth/spreadsheets'])
            api.set_timeout((5,20))
            self.ws=api.open_by_key(sheet).worksheet(self.region)
        if time.time()>=self.next_scan:
            ids=self.ws.col_values(1)
            if not ids or ids[0]!='Ariza №': raise ValueError('Header')
            self.index=defaultdict(list)
            for pos,key in enumerate(ids[1:],2):
                if key: self.index[key].append(pos)
            self.next_scan=time.time()+600

    def batch(self,items):
        try:
            self.connect()
            missing=[]
            results={}
            for a in items:
                try:
                    key=f"#{a['id']:04}"
                    row=[key,*a['created'].split(),a['name'],a['phone'],a['region'],a['car'],
                         str(a['uid']),a['username'],a['accepted'],a['operator'],a['decided'],a['plate'] or '']
                    positions=self.index.get(key,[])
                    if len(positions)>1: raise ValueError('Duplicate')
                    if positions:
                        pos=positions[0]
                        old=self.ws.row_values(pos)
                        if old[:10]!=row[:10] or (len(old)>12 and old[12] and old[12]!=row[12]): raise ValueError('Collision')
                        if a['status']!='approved':
                            self.ws.batch_clear([f'A{pos}:M{pos}'])
                            self.index.pop(key,None)
                        elif old[10:12]!=row[10:12] or (row[12] and len(old)<13):
                            self.ws.update(range_name=f'K{pos}:M{pos}',values=[row[10:13]],raw=True)
                    elif a['status']=='approved':
                        missing.append(row)
                    results[a['id']]=True
                except ValueError:
                    results[a['id']]=False
            if missing:
                reply=self.ws.append_rows(missing,value_input_option='RAW',table_range='A1:M')
                rng=reply['updates']['updatedRange'].split('!')[-1]
                start=int(re.search(r'\d+',rng)[0])
                for i,row in enumerate(missing): self.index[row[0]]=[start+i]
            if not all(results.values()): self.next_scan=0
            return results
        except Exception:
            self.ws=None
            self.next_scan=0
            raise

def sheets_worker(region):
    # The main loop exclusively owns SQLite. Each worker owns one Sheets client.
    return Sheet(region)

def complete(items,result):
    with db:
        for a in items:
            ok=result.get(a['id'],False)
            db.execute('update apps set synced=?,due=? where id=? and version=?',
                       (int(ok),time.time()+(86400 if ok else 300),a['id'],a['version']))
            if not ok:
                alert('sheet'+a['region'],f"{a['region']} · #{a['id']:04} jadvalga yozilmadi. Ulanish, ruxsat va ariza raqamini tekshiring.")

def flush():
    jobs=db.execute("SELECT * FROM jobs WHERE retry<=? ORDER BY priority,id LIMIT 12",(time.time(),)).fetchall()
    sent_news=0
    jobs.sort(key=lambda j: (0 if j['priority']==0 else 2 if j['priority']==5 else 1,j['id']))
    for job in jobs:
        if job['priority']==5:
            if sent_news>=3: break
            sent_news+=1
        data=json.loads(dec(job['payload']))
        voice=data.pop('_offer_voice',None)
        try:
            result=deliver(job['method'],data)
        except Exception as e:
            code=getattr(e,'code',0)
            delay=min(600,5*2**min(job['attempt'],7))
            if code==429:
                try: delay=max(1,int(json.load(e)['parameters']['retry_after']))
                except Exception: delay=30
            logging.warning('Telegram job %s: %s',job['id'],type(e).__name__)
            with db:
                if job['aid']:
                    alert('group',f"#{job['aid']:04} guruhga yetkazilmadi. Bot ruxsatlarini tekshiring. Qayta urinaman.")
                if job['method']=='answerCallbackQuery' or (code in (400,403) and not job['aid']):
                    if job['method']=='sendVoice' and code==400:
                        alert('voice','Ovozli xabar yuborilmadi. /voice orqali qayta ulang.')
                    if job['method']=='editMessageText':
                        alert('edit','Operator xabarini yangilab bo‘lmadi. /history orqali tekshiring.')
                    db.execute('delete from jobs where id=?',(job['id'],))
                else:
                    db.execute('update jobs set retry=?,attempt=attempt+1 where id=?',(time.time()+delay,job['id']))
            if code==429: break
            continue
        with db:
            if voice:
                queue('sendVoice',priority=1,chat_id=data['chat_id'],voice=voice)
            if job['aid']:
                a=app(job['aid'])
                if a and a['status']=='pending':
                    db.execute('update apps set msg=? where id=?',(result['message_id'],a['id']))
                    if not a['msg']:
                        send(a['uid'],f"✅ #{a['id']:04} operatorlar guruhiga yuborildi. Natijani «📋 Arizalarim» orqali tekshiring.",HOME)
            db.execute('delete from jobs where id=?',(job['id'],))

def backup(force=False):
    path=root/('backup-'+now()[:10]+'.fernet')
    if path.exists() and not force: return
    db.commit()
    blob=cipher.encrypt(db.serialize())
    check=sqlite3.connect(':memory:')
    try:
        check.deserialize(cipher.decrypt(blob))
        if check.execute('pragma integrity_check').fetchone()[0]!='ok': raise ValueError('Backup')
    finally: check.close()
    tmp=path.with_suffix('.tmp')
    tmp.write_bytes(blob)
    tmp.replace(path)
    for old in sorted(root.glob('backup-*.fernet'))[:-7]: old.unlink()

def offsite(path):
    dest=Path(os.environ['BACKUP_MOUNT'])
    if not dest.is_mount(): raise RuntimeError('Backup mount missing')
    tmp=dest/('humobonus-'+path.name+'.tmp')
    shutil.copyfile(path,tmp)
    tmp.replace(dest/('humobonus-'+path.name))

def maintenance():
    with db:
        rows=db.execute("""select id,region from apps where status='pending'
            and created<=datetime(?, '-30 minutes') and remind<? order by id limit 15""",(now(),time.time())).fetchall()
        if rows:
            send(admin,'⏳ 30 daqiqadan oshgan arizalar\n'+'\n'.join(f'#{n:04} · {r}' for n,r in rows))
            db.executemany('update apps set remind=? where id=?',[(time.time()+3600,r[0]) for r in rows])
    try:
        force=get('backup_requested')
        backup(force)
        if force:
            with db:
                put('backup_requested',0)
                send(admin,'✅ Mahalliy shifrlangan zaxira tekshirildi.')
    except Exception as ex:
        with db: alert('backup','Zaxira yaratilmadi: '+type(ex).__name__)

def run():
    if telegram('getMe')['username'].lower()!='wbhumobonus_bot':
        raise RuntimeError('Unexpected Telegram bot')
    workers={r:sheets_worker(r) for r in regions}
    pool=ThreadPoolExecutor(max_workers=4)
    refresh=pool.submit(refresh_icons)
    tasks={}
    maintenance_at=0
    remote=None
    remote_at=0
    next_check={r:0 for r in regions}
    while True:
        try:
            if refresh and refresh.done():
                refresh=None
                with db: put('icon_cache',json.dumps(icons))
            if time.time()>=maintenance_at:
                maintenance_at=time.time()+60
                maintenance()
            if remote and remote.done():
                if remote.exception():
                    with db: alert('remote','Tashqi zaxira yozilmadi.')
                remote=None
            if os.getenv('BACKUP_MOUNT') and not remote and time.time()>=remote_at:
                remote_at=time.time()+3600
                remote=pool.submit(offsite,root/('backup-'+now()[:10]+'.fernet'))
            for region,worker in workers.items():
                if region in tasks:
                    items,future=tasks[region]
                    if not future.done(): continue
                    complete(items,{} if future.exception() else future.result())
                    del tasks[region]
                items=[record(a) for a in db.execute("select * from apps where region=? and synced=0 and due<=? order by due,id limit 10",(region,time.time()))]
                if not items and time.time()>=next_check[region]:
                    next_check[region]=time.time()+5
                    items=[record(a) for a in db.execute("select * from apps where region=? and status='approved' and synced=1 and due<=? order by due,id limit 1",(region,time.time()))]
                if items: tasks[region]=(items,pool.submit(worker.batch,items))
            flush()
            for update in telegram('getUpdates',offset=get('offset',0),timeout=1,allowed_updates=['message','callback_query']):
                with db:
                    handle(update)
                    put('offset',update['update_id']+1)
        except Exception as e:
            logging.warning('Polling: %s',type(e).__name__)
            time.sleep(3)

if __name__=='__main__':
    run()
