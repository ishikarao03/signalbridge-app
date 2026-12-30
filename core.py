"""Shared services: database, sign-in, channels and event storage.

The web app, the Teams tab, Slack and Glean all use these same functions.
"""
import os, sqlite3, secrets, hashlib, hmac
from contextlib import contextmanager
from pathlib import Path
from fastapi import HTTPException, Header
from pydantic import BaseModel, Field

ROOT=Path(__file__).parent
# Vercel's filesystem is read-only except /tmp (ephemeral, per instance).
DB=os.getenv('SIGNAL_DB','/tmp/signals.db' if os.getenv('VERCEL') else str(ROOT/'signals.db'))
SOURCES=['slack','teams','outlook_mail','apple_mail','siri','android_voice','google_calendar','outlook_calendar']

@contextmanager
def db():
    c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        with c: yield c
    finally: c.close()

with db() as c:
    c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password TEXT);
    CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id),expires INTEGER);
    CREATE TABLE IF NOT EXISTS connections(user_id INTEGER REFERENCES users(id),source TEXT,secret TEXT,PRIMARY KEY(user_id,source));
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),source TEXT,external_id TEXT,body TEXT,mode TEXT,received TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(user_id,source,external_id));
    CREATE TABLE IF NOT EXISTS slack_states(state TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id),expires INTEGER);
    CREATE TABLE IF NOT EXISTS slack_links(user_id INTEGER PRIMARY KEY REFERENCES users(id),team_id TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS oauth_codes(code TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id),expires INTEGER);
    CREATE TABLE IF NOT EXISTS oauth_tokens(token TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id),kind TEXT,expires INTEGER);''')
    # Added for the calendar. Older databases are upgraded in place.
    c.execute('BEGIN IMMEDIATE')
    existing={r['name'] for r in c.execute('PRAGMA table_info(events)')}
    for name,kind in (('starts','TEXT'),('ends','TEXT'),('all_day','INTEGER'),('location','TEXT')):
        if name not in existing: c.execute(f'ALTER TABLE events ADD COLUMN {name} {kind}')

class Event(BaseModel):
    external_id:str=Field(min_length=1,max_length=200)
    body:str=Field(min_length=1,max_length=20000)

def digest(password,salt): return hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex()
def tokenhash(token): return hashlib.sha256(token.encode()).hexdigest()
def public_url(): return os.getenv('PUBLIC_URL','http://localhost:8000').rstrip('/')

def check_password(email,password):
    """Return the user id, or None when the email or password is wrong."""
    with db() as c: r=c.execute('SELECT id,password FROM users WHERE email=?',(email.strip().lower(),)).fetchone()
    if not r: return None
    salt,expected=r['password'].split(':')
    return r['id'] if hmac.compare_digest(digest(password,salt),expected) else None

def bearer(authorization):
    if not authorization.startswith('Bearer '): raise HTTPException(401,'Sign in required')
    return tokenhash(authorization[7:])

def user(authorization:str=Header(default='')):
    token=bearer(authorization)
    with db() as c:
        r=c.execute("SELECT user_id FROM sessions WHERE token=? AND expires>CAST(strftime('%s','now') AS INTEGER)",(token,)).fetchone()
    if not r: raise HTTPException(401,'Session expired')
    return r[0]

def valid(source):
    if source not in SOURCES: raise HTTPException(404,'Unknown signal')

def is_connected(c,uid,source):
    return c.execute('SELECT 1 FROM connections WHERE user_id=? AND source=?',(uid,source)).fetchone() is not None

def store(c,uid,source,event,mode):
    r=c.execute('INSERT OR IGNORE INTO events(user_id,source,external_id,body,mode) VALUES (?,?,?,?,?)',(uid,source,event.external_id,event.body,mode))
    return {'captured':r.rowcount==1}

def provider_event(item_id,body):
    """Give polling and webhooks the same id, so one message is stored once."""
    return Event(external_id=hashlib.sha256(item_id.encode()).hexdigest(),body=body[:20000])
