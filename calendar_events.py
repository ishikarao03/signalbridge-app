"""Calendar: dated events from Google, Outlook, samples and the user.

Timed events are stored in UTC (2026-12-30T15:00:00Z). All-day events are
stored as plain dates so they never shift between time zones. The end is
always exclusive, so a one-day event on the 30th ends on the 31st.
"""
import secrets
from datetime import date, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from core import db, lock, user, provider_event

router=APIRouter()
CALENDARS=('google_calendar','outlook_calendar')
OWN='my_calendar'  # Events typed into SignalBridge. Not a channel, so not in SOURCES.
COLUMNS='id,source,body AS title,mode,starts,ends,all_day,location'

def utc(value): return value.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def save(c,uid,source,external_id,title,details,mode):
    """Add an event, or update it when it was moved or renamed. True when new."""
    values=(title[:20000],details['starts'],details['ends'],int(details['all_day']),details['location'][:500])
    known=c.execute('UPDATE events SET body=?,starts=?,ends=?,all_day=?,location=? WHERE user_id=? AND source=? AND external_id=?',values+(uid,source,external_id)).rowcount
    if not known: c.execute('INSERT INTO events(body,starts,ends,all_day,location,user_id,source,external_id,mode) VALUES (?,?,?,?,?,?,?,?,?)',values+(uid,source,external_id,mode))
    return not known

def save_synced(c,uid,source,rows,window,complete):
    """Store one provider read, then drop events that no longer exist there."""
    seen=set(); new=0
    for item_id,title,details in rows:
        key=provider_event(item_id,title).external_id; seen.add(key)
        new+=save(c,uid,source,key,title,details,'provider')
    if complete:
        stored=c.execute("SELECT id,external_id FROM events WHERE user_id=? AND source=? AND mode='provider' AND starts<? AND ends>?",(uid,source,utc(window[1]),utc(window[0]))).fetchall()
        for r in stored:
            if r['external_id'] not in seen: c.execute('DELETE FROM events WHERE id=?',(r['id'],))
    return new

class Entry(BaseModel):
    title:str=Field(min_length=1,max_length=300)
    location:str=Field(default='',max_length=500)
    all_day:bool=False
    # Exactly one pair is used: dates for all-day events, times otherwise.
    start_date:date|None=None
    end_date:date|None=None
    start_time:AwareDatetime|None=None
    end_time:AwareDatetime|None=None
    @model_validator(mode='after')
    def check(self):
        self.title=self.title.strip()
        if not self.title: raise ValueError('Enter a title')
        start,end=(self.start_date,self.end_date) if self.all_day else (self.start_time,self.end_time)
        if start is None or end is None: raise ValueError('Enter a start and an end')
        if end<start or (self.all_day and end==start): raise ValueError('The end must be after the start')
        return self
    def details(self):
        if self.all_day: return {'starts':self.start_date.isoformat(),'ends':self.end_date.isoformat(),'all_day':True,'location':self.location}
        return {'starts':utc(self.start_time),'ends':utc(self.end_time),'all_day':False,'location':self.location}

@router.get('/api/calendar')
def entries(start:date=Query(),end:date=Query(),uid:int=Depends(user)):
    if not timedelta(0)<end-start<=timedelta(days=400): raise HTTPException(400,'Choose a range of 1 to 400 days')
    with db() as c:
        return [dict(r) for r in c.execute(f'SELECT {COLUMNS} FROM events WHERE user_id=? AND starts<? AND ends>=? ORDER BY starts,id',(uid,end.isoformat(),start.isoformat()))]

@router.post('/api/calendar')
def add(entry:Entry,uid:int=Depends(user)):
    with db() as c: save(c,uid,OWN,secrets.token_hex(12),entry.title,entry.details(),'personal')
    return {'message':'Event added'}

@router.put('/api/calendar/{event_id}')
def edit(event_id:int,entry:Entry,uid:int=Depends(user)):
    with db() as c:
        r=c.execute("SELECT external_id FROM events WHERE id=? AND user_id=? AND mode='personal'",(event_id,uid)).fetchone()
        if not r: raise HTTPException(404,'Only events you added here can be changed')
        save(c,uid,OWN,r['external_id'],entry.title,entry.details(),'personal')
    return {'message':'Event saved'}

class SampleRequest(BaseModel):
    midnight:AwareDatetime  # Start of today on the user's device, with its UTC offset.

# day from today, start hour, minutes (0 = all day), source, title, place
SAMPLES=[(0,9.5,30,'google_calendar','Team stand-up','Video call'),(0,14,60,'outlook_calendar','Project review','Room 204'),
    (1,11,45,'google_calendar','Interview practice',''),(1,15,60,'outlook_calendar','Client call','Phone'),
    (2,0,0,'google_calendar','Release day',''),(4,10,90,'outlook_calendar','Planning workshop','Room 101'),
    (7,9.5,30,'google_calendar','Team stand-up','Video call'),(9,18,120,'google_calendar','Dinner with friends','Downtown'),
    (-2,13,60,'outlook_calendar','Design feedback','Video call'),(-5,16,30,'google_calendar','One-to-one','')]

@router.post('/api/calendar/samples')
def add_samples(x:SampleRequest,uid:int=Depends(user)):
    with db() as c:
        lock(c)
        for n,(day,hour,minutes,source,title,place) in enumerate(SAMPLES):
            start=x.midnight+timedelta(days=day,hours=hour)
            if minutes: details={'starts':utc(start),'ends':utc(start+timedelta(minutes=minutes)),'all_day':False,'location':place}
            else: details={'starts':start.date().isoformat(),'ends':(start.date()+timedelta(days=1)).isoformat(),'all_day':True,'location':place}
            save(c,uid,source,f'calendar-sample-{n}',title,details,'sample')
    return {'message':'Sample events added'}

@router.delete('/api/calendar/samples')
def remove_samples(uid:int=Depends(user)):
    with db() as c: c.execute("DELETE FROM events WHERE user_id=? AND mode='sample' AND starts IS NOT NULL",(uid,))
    return {'message':'Sample events removed'}

@router.delete('/api/calendar/{event_id}')
def remove(event_id:int,uid:int=Depends(user)):
    with db() as c:
        if not c.execute("DELETE FROM events WHERE id=? AND user_id=? AND mode='personal'",(event_id,uid)).rowcount: raise HTTPException(404,'Only events you added here can be deleted')
    return {'message':'Event deleted'}
