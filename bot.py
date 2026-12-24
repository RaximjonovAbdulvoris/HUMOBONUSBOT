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

import re
from concurrent.futures import ThreadPoolExecutor

PACKS=('logowbtg','NewsEmoji','statuswb','ApplicationEmoji','FinanceEmoji','TONEmoji','IslomjonAnimeEmoji')
icons={}
cooldown=0

def refresh_icons():
    def fetch(name):
        try:
            return telegram('getStickerSet',name=name)['stickers']
        except Exception:
            logging.warning('Emoji pack unavailable: %s',name)
            return []
    with ThreadPoolExecutor(max_workers=7) as pool:
        packs=list(pool.map(fetch,PACKS))
    for name,stickers in zip(PACKS,packs):
        for item in stickers:
            key=item.get('emoji','').replace('\ufe0f','')
            ident=item.get('custom_emoji_id','')
            if not key or not ident.isdecimal(): continue
            if name=='logowbtg':
                icons.setdefault('🚕',ident)
                if key=='🚕': icons['🚕']=ident
            else:
                icons.setdefault(key,ident)
    for symbol,aliases in {'🎁':'🎉💰','✅':'✔☑','🚘':'🚗','📋':'📝','📱':'📞','📄':'📃','⏳':'🕐','❌':'✖','📞':'☎'}.items():
        for alt in aliases:
            if alt in icons: icons.setdefault(symbol,icons[alt])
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
    if icons and time.time()>=cooldown and 'text' in payload:
        styled=decorate(payload)
        if styled!=payload:
            try:
                return telegram(method,**styled)
            except HTTPError as err:
                if err.code!=400: raise
                cooldown=time.time()+300
                logging.warning('Custom emoji rejected; retrying standard controls')
    return telegram(method,**payload)

def queue(method,**data):
    db.execute('INSERT INTO jobs(method,payload) VALUES(?,?)',(method,json.dumps(data)))

def buttons(*pairs):
    return {'inline_keyboard':[[{'text':t,'callback_data':c,**({'style':'success' if c.startswith('yes:') else 'danger'} if c.startswith(('yes:','no:')) else {})}] for t,c in pairs]}

def send(uid,text,keyboard=None):
    queue('sendMessage',chat_id=uid,text=text,**({'reply_markup':keyboard} if keyboard else {}))

BONUS='🎁 Bonus olish'
STATUS='📋 Arizalarim'
CONTACT='📞 Bog‘lanish'
BACK='⬅️ Orqaga'
READ='📄 Ommaviy oferta'
ACCEPT='✅ Oferta bilan tanishdim'
STOP='❌ Rad etaman'
CITIES=['📍 Toshkent','📍 Namangan']
VEHICLES=['⛽ Benzin','⚡ Elektr']

def keyboard(*rows):
    styles={BONUS:'success',ACCEPT:'success',STOP:'danger',**{x:'primary' for x in CITIES+VEHICLES}}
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
         '🎁 <b>Bonusga ariza yuboring</b>\nHudud va avtomobil turini tanlash kifoya.\n\n'
         '📋 <b>Arizalarim</b> — arizangiz holatini tekshiring.\n'
         '📞 <b>Bog‘lanish</b> — hududingiz raqamini toping.')

def offer(uid,preview=False):
    link=escape(get('offer'),quote=True)
    if not preview:
        db.execute('UPDATE users SET state=? WHERE uid=?',('offer:'+str(get('version',1)),uid))
    card(uid,'📄 Ommaviy oferta' if preview else '📄 3/3  •  Ommaviy oferta',
         f'<a href="{link}">Oferta matnini ochish ↗</a>\n\n'
         'Arizangizni operatorlar tekshiradi. Tasdiqlangan ariza ma’lumotlari Google Sheets jadvalida saqlanadi.'
         +('' if preview else '\n\nO‘qib chiqqach, pastdagi tugmani bosing.'),
         HOME if preview else keyboard([ACCEPT],[STOP]))

def history(uid):
    labels={'pending':'⏳ Ko‘rib chiqilmoqda','approved':'✅ Tasdiqlandi','rejected':'❌ Qabul qilinmadi'}
    rows=db.execute('SELECT * FROM apps WHERE uid=? ORDER BY id DESC LIMIT 5',(uid,))
    parts=[f"<b>#{a['id']:04} · {a['region'].title()} · {a['car']}</b>\n{a['created'][:16]}  •  {labels[a['status']]}" for a in rows]
    card(uid,'📋 Oxirgi arizalarim','\n\n'.join(parts) or 'Hozircha arizangiz yo‘q. Boshlash uchun «🎁 Bonus olish»ni bosing.')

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
          text=escape(m['text'].removesuffix('⏳ Ko‘rib chiqilmoqda'))+'\n<b>'+label+'</b> • '+escape(op)+' • '+stamp,parse_mode='HTML',reply_markup={'inline_keyboard':[]})
    card(a['uid'],'🎉 Arizangiz tasdiqlandi!' if ok else '❌ Arizangiz qabul qilinmadi',
         f"<b>#{int(num):04}  ·  {a['region'].title()}</b>  ·  {a['car']}\n\n"+
         ('HUMO Taxi bilan hamkorligingiz uchun rahmat!' if ok else
          'Batafsil ma’lumot uchun bog‘laning.\n📞 <b>'+escape(get(a['region']))+'</b>'))

def apply(u,user,i,j):
    uid=u['uid']
    region=regions[i]
    if db.execute("SELECT 1 FROM apps WHERE region=? AND (uid=? OR phone=?) AND status='pending'",(region,uid,u['phone'])).fetchone():
        return send(uid,'Bu hududdagi arizangiz hali ko‘rib chiqilmoqda.',HOME)
    limit=get('limit','0')
    stamp=now()
    if limit!='0':
        times=[r[0] for r in db.execute("SELECT decided FROM apps WHERE region=? AND (uid=? OR phone=?) AND status='approved'",(region,uid,u['phone']))]
        fmt={'day':'%Y%m%d','week':'%G%V','month':'%Y%m'}.get(limit)
        def period(s): return datetime.fromisoformat(s).strftime(fmt)
        if (any(period(s)==period(stamp) for s in times) if fmt else len(times)>=int(limit)):
            return send(uid,'Bu hududda bonus limitiga yetdingiz.',HOME)
    username=user.get('username','')
    n=db.execute('INSERT INTO apps(uid,phone,name,username,region,car,created,accepted,offer) VALUES(?,?,?,?,?,?,?,?,?)',
                 (uid,u['phone'],u['name'],username,region,cars[j],stamp,u['accepted'],u['offer'])).lastrowid
    card(group,f'🎁 #{n:04}  ·  {region}',f"""<b>Haydovchi</b>
👤 {u['name']}
📞 <code>{escape(u['phone'])}</code>

🚘 {cars[j]}
📄 Oferta bilan tanishgan • {u['accepted']}
🆔 <code>{uid}</code>  ·  @{escape(username or '—')}
📅 {stamp}\n\n⏳ <b>Ko‘rib chiqilmoqda</b>""",buttons(('✅ Tasdiqlash',f'yes:{n}'),('❌ Rad etish',f'no:{n}')))
    card(uid,f'✅ Ariza yuborildi  •  #{n:04}',f'📍 {region.title()}  ·  {cars[j]}\n\n⏳ Operator javobini kuting. Natijani «📋 Arizalarim» orqali ham ko‘rishingiz mumkin.')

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
    for label in [BONUS,STATUS,CONTACT,BACK,READ,ACCEPT,STOP,*CITIES,*VEHICLES]:
        if t==label.partition(' ')[2]: t=label
    if uid==admin:
        if t=='/sticker':
            sticker=m.get('reply_to_message',{}).get('sticker',{})
            if sticker.get('type')=='regular':
                put('welcome_sticker',sticker['file_id'])
                return send(uid,'✅ /start uchun stiker saqlandi.')
            return send(uid,'Stiker yuboring va unga javoban /sticker yozing.')
        if t=='/nosticker':
            put('welcome_sticker','')
            return send(uid,'Stiker o‘chirildi.')
        if t.startswith('/') and t!='/start': return panel(uid,t)
        if data=='broadcast' and get('draft'):
            for row in db.execute('SELECT uid FROM users WHERE accepted IS NOT NULL'):
                send(row[0],get('draft'))
            put('draft','')
            return send(uid,'Xabar navbatga qo‘shildi.')
    db.execute("INSERT OR IGNORE INTO users(uid,state) VALUES(?,'phone')",(uid,))
    u=db.execute('SELECT * FROM users WHERE uid=?',(uid,)).fetchone()
    def state(s): db.execute('UPDATE users SET state=? WHERE uid=?',(s,uid))
    if t=='/start' and get('welcome_sticker'):
        queue('sendSticker',chat_id=uid,sticker=get('welcome_sticker'))
    if not u['phone']:
        c=m.get('contact',{})
        if c.get('user_id')!=uid:
            return card(uid,'🚕 WB HUMO BONUS','👋 Assalomu alaykum!\n\n<b>📱 1/3  •  Telefon raqami</b>\nRo‘yxatdan o‘tish uchun o‘z raqamingizni yuboring.',
                        keyboard([{'text':'📱 Telefon raqamni yuborish','style':'success','request_contact':True}]))
        db.execute('UPDATE users SET phone=? WHERE uid=?',('+'+c['phone_number'].lstrip('+'),uid))
        return card(uid,'👤 2/3  •  Ism va familiya','Ism va familiyangizni yozing.\nMasalan, <i>Ali Karimov</i>',{'remove_keyboard':True})
    if not u['name']:
        if not 3<=len(t)<=80 or len(t.split())<2 or not all(x.isalpha() or x in " -‘’'ʻ`" for x in t):
            return send(uid,'Ism va familiyangizni yozing. Masalan, Ali Karimov')
        db.execute('UPDATE users SET name=? WHERE uid=?',(t,uid))
        return offer(uid)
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
    if data=='stop':
        db.execute('UPDATE users SET accepted=NULL,state=NULL WHERE uid=?',(uid,))
        return send(uid,'Ariza yuborilmadi. Qaytish uchun /start',{'remove_keyboard':True})
    if not u['accepted']:
        if data!='accept:'+str(get('version',1)): return offer(uid)
        db.execute("UPDATE users SET accepted=?,offer=?,state='menu' WHERE uid=?",(now(),get('offer'),uid))
        return menu(uid)
    if t in (STATUS,CONTACT,READ):
        state('menu')
        if t==STATUS: return history(uid)
        if t==READ: return offer(uid,True)
        return card(uid,'📞 HUMO Taxi bilan bog‘lanish','\n\n'.join(f"<b>📍 {r.title()}</b>\n{escape(get(r))}" for r in regions))
    if get('paused') and data.startswith(('bonus','r')):
        return send(uid,'Arizalar qabuli vaqtincha to‘xtatilgan.',HOME)
    if data=='bonus':
        state('region')
        return card(uid,'🎁 Bonus olish  •  1/2','📍 Qaysi hududda ishlaysiz?',keyboard(CITIES,[BACK]))
    if data in ('r0','r1') and u['state']=='region':
        state(data)
        return card(uid,'🚘 Bonus olish  •  2/2',f'📍 {regions[int(data[1])].title()}\n\nAvtomobilingiz turini tanlang.',keyboard(VEHICLES,[BACK]))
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
            deliver(job['method'],json.loads(job['payload']))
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
    refresh_icons()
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
