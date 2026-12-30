"""Opt-in polling of provider APIs using user-supplied short-lived access tokens."""
import json, urllib.request, urllib.parse, imaplib, ssl, email
from itertools import islice
from datetime import datetime, time, timedelta, timezone

URLS = {
 'slack': 'https://slack.com/api/conversations.history',
 'teams': 'https://graph.microsoft.com/v1.0/me/chats',
 'outlook_mail': 'https://graph.microsoft.com/v1.0/me/messages?$top=25',
 'outlook_calendar': 'https://graph.microsoft.com/v1.0/me/calendarView',
 'google_calendar': 'https://www.googleapis.com/calendar/v3/calendars/primary/events',
}
MAX_CALENDAR=2500
def get(url, token, **headers):
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+token,'Accept':'application/json',**headers})
    with urllib.request.urlopen(req,timeout=15) as response:
        return json.load(response)

def calendar_window():
    """The dates kept in sync: one month back to one year ahead."""
    today=datetime.combine(datetime.now(timezone.utc).date(),time(),timezone.utc)
    return today-timedelta(days=31),today+timedelta(days=366)

def google_events(token):
    start,end=calendar_window()
    # singleEvents lists each date of a repeating meeting separately.
    query={'singleEvents':'true','orderBy':'startTime','maxResults':250,'timeMin':start.isoformat(),'timeMax':end.isoformat()}
    while True:
        data=get(URLS['google_calendar']+'?'+urllib.parse.urlencode(query),token)
        for row in data.get('items',[]):
            if row.get('status')=='cancelled': continue
            all_day='date' in row['start']
            def moment(x): return x['date'] if all_day else datetime.fromisoformat(x['dateTime'].replace('Z','+00:00')).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            yield row['id'],row.get('summary') or 'Untitled event',{'starts':moment(row['start']),'ends':moment(row['end']),'all_day':all_day,'location':row.get('location') or ''}
        if not data.get('nextPageToken'): return
        query['pageToken']=data['nextPageToken']

def outlook_events(token):
    start,end=calendar_window()
    url=URLS['outlook_calendar']+'?'+urllib.parse.urlencode({'startDateTime':start.isoformat(),'endDateTime':end.isoformat(),'$top':250})
    while url:
        if not url.startswith('https://graph.microsoft.com/'): raise ValueError('Unexpected address')
        data=get(url,token,Prefer='outlook.timezone="UTC"')
        for row in data.get('value',[]):
            if row.get('isCancelled'): continue
            all_day=bool(row.get('isAllDay'))
            def moment(x): return x['dateTime'][:10] if all_day else x['dateTime'][:19]+'Z'
            yield row['id'],row.get('subject') or 'Untitled event',{'starts':moment(row['start']),'ends':moment(row['end']),'all_day':all_day,'location':(row.get('location') or {}).get('displayName') or ''}
        url=data.get('@odata.nextLink')

def capture(source, token, target=''):
    if source=='apple_mail':
        with imaplib.IMAP4_SSL('imap.mail.me.com',ssl_context=ssl.create_default_context(),timeout=15) as mail:
            mail.login(target,token)
            mail.select('INBOX',readonly=True)
            status, ids=mail.uid('search',None,'ALL')
            if status!='OK': raise ValueError('Mailbox search failed')
            for uid in ids[0].split()[-25:]:
                status, parts=mail.uid('fetch',uid,'(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM MESSAGE-ID)])')
                if status=='OK' and isinstance(parts[0],tuple):
                    msg=email.message_from_bytes(parts[0][1]); yield str(msg.get('Message-ID') or uid.decode()),str(msg.get('Subject','Untitled'))
        return
    url=URLS[source]
    if source=='slack':
        data=get(url+'?'+urllib.parse.urlencode({'channel':target,'limit':25}),token)
        if not data.get('ok'): raise ValueError('Slack rejected the request')
        for row in data.get('messages',[]): yield target+':'+row['ts'],row.get('text') or 'Message received'
    elif source=='teams':
        for chat in get(url,token).get('value',[])[:10]:
            path=url+'/'+urllib.parse.quote(chat['id'],safe='')+'/messages?$top=25'
            for row in get(path,token).get('value',[]): yield chat['id']+':'+row['id'],row.get('body',{}).get('content') or 'Chat message'
    elif source in ('google_calendar','outlook_calendar'):
        yield from islice(google_events(token) if source=='google_calendar' else outlook_events(token),MAX_CALENDAR)
    else:
        for row in get(url,token).get('value',[]): yield row['id'],row.get('subject') or 'Untitled'
