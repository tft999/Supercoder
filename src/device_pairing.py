"""One-use pairing from a signed-in web account to a Team Project device."""
import secrets
import time
import uuid

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field

import db

router = APIRouter(prefix='/auth/devices')
TTL = 300
PREFIX = 'Team Project / '


class Device(BaseModel):
    label: str = Field(default='DeepSeek Harness', min_length=1, max_length=60)


class Pair(BaseModel):
    code: str


def web_user(authorization):
    token = authorization.removeprefix('Bearer ').strip()
    with db._cursor() as conn:
        row = conn.execute("""SELECT t.username,t.id FROM api_tokens t JOIN users u ON u.username=t.username
            WHERE t.token_hash=? AND t.revoked=0 AND t.label='web'""",
            (db._hash_api_token(token),)).fetchone()
    if not row:
        raise HTTPException(403, 'Sign in to the web platform first')
    return row['username'], row['id']


@router.post('/code')
def issue(body: Device, response: Response, authorization: str = Header(default='')):
    user, parent = web_user(authorization)
    label = body.label.strip()
    if not label or not label.isprintable():
        raise HTTPException(400, 'Invalid device label')
    code = secrets.token_urlsafe(24)
    now = time.time()
    with db._cursor() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS device_pairings (
            username TEXT PRIMARY KEY, parent TEXT NOT NULL, code_hash TEXT UNIQUE NOT NULL,
            label TEXT NOT NULL, expires REAL NOT NULL)""")
        conn.execute("DELETE FROM device_pairings WHERE expires<=?", (now,))
        conn.execute("INSERT OR REPLACE INTO device_pairings VALUES (?,?,?,?,?)",
                     (user, parent, db._hash_api_token(code), label, now + TTL))
    response.headers['Cache-Control'] = 'no-store'
    return dict(code=code, expires_in=TTL)


@router.post('/pair')
def redeem(body: Pair, response: Response):
    with db._cursor() as conn:
        conn.execute('BEGIN IMMEDIATE')
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='device_pairings'").fetchone():
            raise HTTPException(401, 'Invalid or expired code')
        row = conn.execute("""SELECT p.username,p.label,u.role FROM device_pairings p
            JOIN api_tokens t ON t.id=p.parent AND t.username=p.username AND t.revoked=0
            JOIN users u ON u.username=p.username WHERE p.code_hash=? AND p.expires>?""",
            (db._hash_api_token(body.code.strip()), time.time())).fetchone()
        if not row:
            raise HTTPException(401, 'Invalid or expired code')
        conn.execute('DELETE FROM device_pairings WHERE username=?', (row['username'],))
        token = 'dsh_' + secrets.token_urlsafe(32)
        tid = 'tok_' + uuid.uuid4().hex[:12]
        conn.execute("""INSERT INTO api_tokens(id,username,token_hash,label,created_at,revoked)
            VALUES(?,?,?,?,?,0)""", (tid, row['username'], db._hash_api_token(token),
                                      PREFIX + row['label'], db._now()))
    response.headers['Cache-Control'] = 'no-store'
    return dict(username=row['username'], role=row['role'], token=token, id=tid)


@router.get('')
def devices(authorization: str = Header(default='')):
    user, _ = web_user(authorization)
    return [dict(id=t['id'], label=t['label'][len(PREFIX):], created_at=t['created_at'],
                 last_used_at=t['last_used_at']) for t in db.list_api_tokens(user)
            if t['label'].startswith(PREFIX) and not t['revoked']]


@router.post('/{device_id}/revoke')
def revoke(device_id: str, authorization: str = Header(default='')):
    user, _ = web_user(authorization)
    with db._cursor() as conn:
        cursor = conn.execute("""UPDATE api_tokens SET revoked=1
            WHERE id=? AND username=? AND label LIKE ? AND revoked=0""", (device_id, user, PREFIX+'%'))
        if not cursor.rowcount:
            raise HTTPException(404, 'Device not found')
    return {'revoked': True}
