"""Opt-in polling of provider APIs using user-supplied short-lived access tokens."""
import json, urllib.request, urllib.parse, imaplib, ssl, email

URLS = {
 'slack': 'https://slack.com/api/conversations.history',
 'teams': 'https://graph.microsoft.com/v1.0/me/chats',
 'outlook_mail': 'https://graph.microsoft.com/v1.0/me/messages?$top=25',
 'outlook_calendar': 'https://graph.microsoft.com/v1.0/me/events?$top=25',
 'google_calendar': 'https://www.googleapis.com/calendar/v3/calendars/primary/events?maxResults=25&orderBy=updated',
}
def get(url, token):
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+token,'Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=15) as response:
        return json.load(response)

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
    else:
        data=get(url,token)
        for row in data.get('items',data.get('value',[])):
            yield row['id'],row.get('summary') or row.get('subject') or 'Calendar entry'
