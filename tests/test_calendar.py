import sqlite3, subprocess, sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import providers

def timed(start,end): return {'starts':start,'ends':end,'all_day':False,'location':''}
def show(client,start='2026-12-01',end='2027-01-31'): return client.get('/api/calendar',params={'start':start,'end':end}).json()

def test_own_events(account):
    a,b=account('cal-a@example.com'),account('cal-b@example.com')
    entry={'title':'Dentist','start_time':'2026-12-30T10:00:00-06:00','end_time':'2026-12-30T11:00:00-06:00'}
    assert a.post('/api/calendar',json=entry).status_code==200
    [e]=show(a)
    assert (e['starts'],e['ends'],e['all_day'])==('2026-12-30T16:00:00Z','2026-12-30T17:00:00Z',0)
    assert show(b)==[] and a.get('/api/events').json()==[]
    url=f"/api/calendar/{e['id']}"
    assert b.put(url,json=entry).status_code==404 and b.delete(url).status_code==404
    holiday={'title':'Holiday','all_day':True,'start_date':'2026-12-31','end_date':'2027-01-02'}
    assert a.put(url,json=holiday).status_code==200
    [e]=show(a); assert (e['title'],e['starts'],e['ends'])==('Holiday','2026-12-31','2027-01-02')
    assert a.delete(url).status_code==200 and show(a)==[]

def test_bad_entries(account):
    a=account('cal-bad@example.com'); good={'title':'x','start_time':'2026-12-30T10:00:00Z','end_time':'2026-12-30T11:00:00Z'}
    for change in ({'title':'  '},{'end_time':'2026-12-30T09:00:00Z'},{'end_time':None},{'start_time':'2026-12-30T10:00:00'},{'all_day':True}):
        assert a.post('/api/calendar',json=good|change).status_code==422
    assert a.get('/api/calendar',params={'start':'2026-01-01','end':'2028-01-01'}).status_code==400

def test_samples(account):
    a=account('cal-sample@example.com')
    for _ in range(2): assert a.post('/api/calendar/samples',json={'midnight':'2026-12-30T00:00:00-06:00'}).status_code==200
    rows=show(a); assert len(rows)==10
    assert next(r for r in rows if r['title']=='Release day')['starts']=='2027-01-01'
    assert a.delete('/api/calendar/samples').status_code==200 and show(a)==[]

def test_sync_follows_changes(account,monkeypatch):
    a=account('cal-sync@example.com'); a.put('/api/connections/google_calendar')
    start,_=providers.calendar_window()
    d=start.date()+timedelta(days=40); one,two=f'{d}T10:00:00Z',f'{d}T12:00:00Z'
    def sync(*rows):
        monkeypatch.setattr(providers,'capture',lambda *args:iter(rows))
        return a.post('/api/sync/google_calendar',json={'token':'test-only'}).json()['captured']
    def titles(): return [(r['title'],r['starts']) for r in show(a,str(d-timedelta(days=5)),str(d+timedelta(days=5)))]
    assert sync(('1','Review',timed(one,two)),('2','Lunch',timed(two,two)))==2
    assert sync(('1','Moved review',timed(two,two)),('2','Lunch',timed(two,two)))==0
    assert titles()==[('Moved review',two),('Lunch',two)]
    a.post('/api/calendar',json={'title':'Mine','start_time':two,'end_time':two})
    assert sync(('2','Lunch',timed(two,two)))==0
    assert titles()==[('Lunch',two),('Mine',two)]

def test_google_reader(monkeypatch):
    pages=[{'items':[{'id':'a','summary':'Call','start':{'dateTime':'2026-12-30T10:00:00-06:00'},'end':{'dateTime':'2026-12-30T10:30:00-06:00'},'location':'Phone'},{'id':'b','status':'cancelled'}],'nextPageToken':'next'},
        {'items':[{'id':'c','start':{'date':'2026-12-31'},'end':{'date':'2027-01-01'}}]}]
    urls=[]
    def get(url,token,**headers): urls.append(parse_qs(urlsplit(url).query)); return pages[len(urls)-1]
    monkeypatch.setattr(providers,'get',get)
    assert list(providers.capture('google_calendar','t'))==[
        ('a','Call',{'starts':'2026-12-30T16:00:00Z','ends':'2026-12-30T16:30:00Z','all_day':False,'location':'Phone'}),
        ('c','Untitled event',{'starts':'2026-12-31','ends':'2027-01-01','all_day':True,'location':''})]
    assert urls[0]['singleEvents']==['true'] and 'timeMin' in urls[0] and urls[1]['pageToken']==['next']

def test_outlook_reader(monkeypatch):
    def row(i,all_day,start,end,**more): return {'id':i,'subject':i,'isAllDay':all_day,'start':{'dateTime':start},'end':{'dateTime':end},**more}
    pages=[{'value':[row('a',False,'2026-12-30T16:00:00.0000000','2026-12-30T17:00:00.0000000',location={'displayName':'Room 1'}),row('x',False,'','',isCancelled=True)],'@odata.nextLink':'https://graph.microsoft.com/v1.0/next'},
        {'value':[row('b',True,'2026-12-31T00:00:00.0000000','2027-01-01T00:00:00.0000000')]}]
    calls=[]
    def get(url,token,**headers): calls.append((url,headers)); return pages[len(calls)-1]
    monkeypatch.setattr(providers,'get',get)
    a,b=providers.capture('outlook_calendar','t')
    assert a[2]=={'starts':'2026-12-30T16:00:00Z','ends':'2026-12-30T17:00:00Z','all_day':False,'location':'Room 1'}
    assert (b[2]['starts'],b[2]['ends'],b[2]['all_day'])==('2026-12-31','2027-01-01',True)
    assert calls[0][1]=={'Prefer':'outlook.timezone="UTC"'} and calls[1][0].endswith('/next')

def test_old_database_is_upgraded(tmp_path):
    path=tmp_path/'old.db'; c=sqlite3.connect(path)
    c.execute('CREATE TABLE events(id INTEGER PRIMARY KEY,user_id INTEGER,source TEXT,external_id TEXT,body TEXT,mode TEXT,received TEXT)')
    c.execute("INSERT INTO events(body) VALUES ('kept')"); c.commit()
    for _ in range(2): subprocess.run([sys.executable,'-c','import core'],cwd=Path(__file__).parent.parent,env={'SIGNAL_DB':str(path)},check=True)
    assert c.execute('SELECT body,starts,all_day FROM events').fetchall()==[('kept',None,None)]
