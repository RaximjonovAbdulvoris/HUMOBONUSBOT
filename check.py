import os, tempfile, json
from unittest.mock import Mock
with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(DATA_DIR=tmp,ADMIN_ID='1',GROUP_ID='-2',BOT_TOKEN='fake',SHEET_ID='fake')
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
        return json.loads(b.db.execute("select payload from jobs where method='sendMessage' order by id desc").fetchone()[0])
    assert last()['reply_markup']['keyboard'][0][0]['text']==b.ACCEPT
    msg(b.ACCEPT)
    assert last()['reply_markup']==b.HOME
    msg(b.CONTACT)
    assert '78 113' in last()['text']
    msg(b.READ)
    assert 'href=' in last()['text']
    msg(b.BONUS)
    msg(b.CITIES[1])
    msg(b.BACK)
    msg(b.CITIES[0])
    msg(b.VEHICLES[0])
    assert last()['reply_markup']==b.HOME
    msg(b.STATUS)
    assert '#0001' in last()['text'] and 'Toshkent' in last()['text']
    def apply(i):
        for d in ['bonus','r'+i,'r'+i+i]: event(d)
    apply('0')
    apply('0')
    apply('1')
    event('yes:1',9,-2)
    assert b.db.execute("select count(*) from apps where status='pending'").fetchone()[0]==2
    event('yes:1',1,-2)
    event('no:1',1,-2)
    event('no:2',1,-2)
    a,c=b.db.execute('select * from apps order by id').fetchall()
    assert a['status']=='approved' and c['status']=='rejected'
    assert '33 113' in json.loads(b.db.execute('select payload from jobs order by id desc').fetchone()[0])['text']
    b.client=Mock()
    ws=b.client.worksheet.return_value
    ws.col_values.side_effect=[[],['#0001']]
    b.sync(a)
    b.sync(a)
    assert ws.append_row.call_count==1 and len(ws.append_row.call_args.args[0])==12
    assert b.client.worksheet.call_args.args==('TOSHKENT',)
    b.put('limit','1')
    apply('0')
    assert b.db.execute('select count(*) from apps').fetchone()[0]==2
    b.backup()
    b.telegram=Mock(return_value={'stickers':[{'emoji':'🎁','custom_emoji_id':'123'}]})
    b.refresh_icons()
    msg('/start')
    raw=last()
    styled=b.decorate(raw)
    assert '<tg-emoji' in styled['text']
    button=styled['reply_markup']['keyboard'][0][0]
    assert button['icon_custom_emoji_id']=='123'
    msg(button['text'])
    assert 'hudud' in last()['text']
    b.telegram=Mock(side_effect=[b.HTTPError('x',400,'bad',{},None),True])
    b.deliver('sendMessage',raw)
    assert b.telegram.call_count==2 and b.telegram.call_args.kwargs==raw
    print('OK')
