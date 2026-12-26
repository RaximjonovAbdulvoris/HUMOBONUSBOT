import os, tempfile, json
from unittest.mock import Mock
with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(DATA_DIR=tmp,ADMIN_ID='1',GROUP_ID='-2',BOT_TOKEN='fake',SHEET_ID='fake')
    os.environ.pop('BONUS_KEY_FILE',None)
    import bot as b
    def event(data='',uid=3,chat=3,**kw):
        m=dict(chat=dict(id=chat,type='private' if chat>0 else 'group'),message_id=4,text='',**kw)
        m['from']={'id':uid}
        with b.db:
            b.handle({'callback_query':{'message':m,'data':data,'from':m['from'],'id':'a'}} if data else {'message':m})
    def msg(t):
        with b.db: b.handle({'message':{'chat':{'id':3,'type':'private'},'from':{'id':3},'text':t}})
    msg('/start')
    event(contact={'phone_number':'998000000000','user_id':3})
    msg('Ali Karimov')
    def last():
        return json.loads(b.dec(b.db.execute("select payload from jobs where method='sendMessage' order by id desc").fetchone()[0]))
    assert last()['reply_markup']==b.HOME
    msg(b.CONTACT)
    assert '78 113' in last()['text'] and 'Namangan' not in last()['text']
    assert 'Toshkent' not in last()['text'] and 'https://t.me/wb_taxi_Humo' in last()['text']
    msg(b.READ)
    assert 'href=' in last()['text']
    msg(b.BONUS)
    assert last()['reply_markup']['keyboard'][0][0]['text']==b.ACCEPT
    msg('01A123BC')
    assert 'tasdiqlang' in last()['text']
    msg(b.ACCEPT)
    msg('x')
    assert 'tekshiring' in last()['text']
    msg('01 a 123 bc')
    msg(b.CITIES[1])
    msg(b.BACK)
    msg(b.CITIES[0])
    msg(b.VEHICLES[0])
    assert b.app(1) is None
    msg(b.CONFIRM)
    assert b.app(1)['status']=='pending' and b.app(1)['plate']=='01A123BC'
    assert '01A123BC' in b.dec(b.db.execute('select payload from jobs where aid=1').fetchone()[0])
    expected=['+998000000000','01A123BC']
    def copies(payload):
        return [k['copy_text']['text'] for row in payload['reply_markup']['inline_keyboard'] for k in row if 'copy_text' in k]
    pending=json.loads(b.dec(b.db.execute('select payload from jobs where aid=1').fetchone()[0]))
    assert copies(pending)==expected
    b.rates.clear()
    msg(b.STATUS)
    assert '#0001' in str(last()['reply_markup'])
    def apply(i):
        event('bonus')
        assert 'Oferta matnini' in last()['text']
        msg(b.ACCEPT)
        msg('01 123 ABC')
        for d in ['r'+i,'r'+i+i]: event(d)
        b.rates.clear()
        msg(b.CONFIRM)
    apply('0')
    apply('0')
    apply('1')
    event('yes:1:'+str(b.app(1)['revision']),9,-2)
    assert b.db.execute("select count(*) from apps where status='pending'").fetchone()[0]==2
    event('yes:1:'+str(b.app(1)['revision']),1,-2)
    edited=json.loads(b.dec(b.db.execute("select payload from jobs where method='editMessageText'").fetchone()[0]))
    assert copies(edited)==expected and 'callback_data' not in str(edited)
    assert '<code>01A123BC</code>' in edited['text']
    event('no:1:'+str(b.app(1)['revision']),1,-2)
    event('no:2:'+str(b.app(2)['revision']),1,-2)
    a,c=b.db.execute('select * from apps order by id').fetchall()
    assert a['status']=='approved' and c['status']=='rejected'
    assert '33 113' in json.loads(b.dec(b.db.execute('select payload from jobs order by id desc').fetchone()[0]))['text']
    worker=b.Sheet('TOSHKENT')
    ws=worker.ws=Mock()
    ws.col_values.return_value=['Ariza №']
    ws.append_rows.return_value={'updates':{'updatedRange':'TOSHKENT!A2:L2'}}
    x=b.app(1)
    assert worker.batch([x])=={1:True}
    row=ws.append_rows.call_args.args[0][0]
    assert row[12]=='01A123BC'
    ws.row_values.return_value=row
    assert worker.batch([x])=={1:True} and ws.append_rows.call_count==1
    ws.row_values.return_value=['#0001','foreign']
    assert worker.batch([x])=={1:False}
    b.put('limit','1')
    apply('0')
    assert b.db.execute('select count(*) from apps').fetchone()[0]==2
    b.backup()
    b.telegram=Mock(return_value={'stickers':[{'emoji':'🎁','custom_emoji_id':'123'}]})
    b.refresh_icons()
    b.rates.clear()
    msg('/start')
    raw=last()
    styled=b.decorate(raw)
    assert '<tg-emoji' in styled['text']
    button=styled['reply_markup']['keyboard'][0][0]
    assert button['icon_custom_emoji_id']=='123'
    msg(button['text'])
    assert 'Oferta matnini' in last()['text']
    msg(b.STOP)
    assert last()['reply_markup']==b.HOME
    msg(b.BONUS)
    msg(b.ACCEPT)
    assert 'davlat raqamini' in last()['text']
    b.telegram=Mock(side_effect=[b.HTTPError('x',400,'bad',{},None),True])
    b.deliver('sendMessage',raw)
    assert b.telegram.call_count==2 and b.telegram.call_args.kwargs==raw
    b.admin_action('do:reopen:2:1')
    assert b.app(2)['status']=='pending'
    event('yes:2',1,-2)
    assert b.app(2)['status']=='pending'
    b.cancel(3,2)
    assert b.app(2)['status']=='cancelled'
    b.admin_action('do:paid:1:1')
    assert b.app(1)['paid']
    b.admin_action('do:reopen:1:2')
    assert b.app(1)['status']=='approved'
    b.panel(1,'/find +998000000000')
    assert '#0001' in str(last())
    b.db.execute('delete from jobs')
    b.put('limit','0')
    apply('1')
    b.db.execute('delete from jobs where aid is null')
    b.telegram=Mock(side_effect=b.HTTPError('x',403,'denied',{},None))
    b.flush()
    assert not b.app(3)['msg'] and b.db.execute('select attempt from jobs where aid=3').fetchone()[0]==1
    b.db.execute('update jobs set retry=0')
    b.telegram=Mock(return_value={'message_id':88})
    b.flush()
    assert b.app(3)['msg']==88 and 'guruhiga yuborildi' in last()['text']
    b.panel(1,'/news a')
    draft=b.get('draft_id')
    b.panel(1,'/news b')
    b.admin_action('post:'+draft)
    assert not b.db.execute('select 1 from jobs where priority=5').fetchone()
    b.backup(True)
    assert b.db.execute('pragma integrity_check').fetchone()[0]=='ok'
    nam=b.Sheet('NAMANGAN')
    nam.ws=Mock()
    nam.ws.col_values.return_value=['Ariza №']
    nam.ws.append_rows.return_value={'updates':{'updatedRange':'NAMANGAN!A2:M2'}}
    event('yes:3:'+str(b.app(3)['revision']),1,-2)
    assert b.app(3)['region']=='NAMANGAN'
    assert nam.batch([b.app(3)])=={3:True}
    assert nam.ws.append_rows.call_args.args[0][0][12]=='01123ABC'
    b.db.execute('delete from jobs')
    b.handle({'message':{'chat':{'id':1,'type':'private'},'from':{'id':1},'text':'/voice','reply_to_message':{'voice':{'file_id':'sample'}}}})
    b.db.execute('delete from jobs')
    b.offer(5)
    b.telegram=Mock(return_value={'message_id':10})
    b.flush()
    b.flush()
    assert [c.args[0] for c in b.telegram.call_args_list]==['sendMessage','sendVoice']
    assert b.telegram.call_args.kwargs['voice']=='sample'
    print('OK')
