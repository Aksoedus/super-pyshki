import hmac
import secrets
import time
from uuid import uuid4

from fastapi import HTTPException, Request, Response
from sqlalchemy import select, text

from app.db.database import keyed_hash
from app.models import schema as m

ADMIN_COOKIE = "__Host-mark1-admin"
GUEST_COOKIE = "__Host-mark1-guest"


def reject(status=403, code="ACCESS_DENIED"):
    raise HTTPException(status_code=status, detail={"code": code})


def audit(connection, event, admin_id=None, target=""):
    connection.execute(m.audit.insert().values(id=str(uuid4()), admin_id=admin_id, event=event, target=target[:80], created_at=int(time.time())))


def issue_session(connection, settings, response: Response, admin_id=None):
    now = int(time.time())
    raw = secrets.token_urlsafe(32)
    token_hash = keyed_hash(settings, "session", raw)
    kind = "admin" if admin_id else "guest"
    lifetime = 8 * 3600 if admin_id else 24 * 3600
    connection.execute(m.sessions.insert().values(token_hash=token_hash, id=str(uuid4()), admin_id=admin_id, user_id=None, kind=kind, created_at=now, last_seen_at=now, expires_at=now + lifetime, revoked=False, reauth_until=0))
    response.set_cookie(ADMIN_COOKIE if admin_id else GUEST_COOKIE, raw, max_age=lifetime, secure=True, httponly=True, samesite="strict" if admin_id else "lax", path="/")
    return raw


def session_for(request: Request, *, admin=False, touch=True):
    database = request.app.state.database
    settings = request.app.state.settings
    names = (ADMIN_COOKIE,) if admin else (ADMIN_COOKIE, GUEST_COOKIE)
    if getattr(request.state, "public_site", False):
        if admin:
            reject(404, "NOT_FOUND")
        names = (GUEST_COOKIE,)
    now = int(time.time())
    for name in names:
        raw = request.cookies.get(name, "")
        if len(raw) > 128 or not raw:
            continue
        token_hash = keyed_hash(settings, "session", raw)
        with database.engine.begin() as connection:
            found = connection.execute(select(m.sessions).where(m.sessions.c.token_hash == token_hash)).mappings().first()
            if not found or found["revoked"] or found["expires_at"] <= now:
                continue
            if found["kind"] == "admin" and now - found["last_seen_at"] > 900:
                connection.execute(m.sessions.update().where(m.sessions.c.token_hash == token_hash).values(revoked=True))
                continue
            if found["kind"] == "admin" or admin:
                owner = connection.execute(select(m.admins).where(m.admins.c.id == found["admin_id"])).mappings().first()
                if found["kind"] != "admin" or not owner or not owner["active"] or owner["role"] != "owner":
                    reject()
            if touch:
                connection.execute(m.sessions.update().where(m.sessions.c.token_hash == token_hash).values(last_seen_at=now))
            request.state.limit_subject = token_hash
            return dict(found), raw
    reject(401, "AUTHENTICATION_REQUIRED")


def csrf_for(settings, raw):
    return keyed_hash(settings, "csrf", raw)


def protect_write(request, session_pair):
    if request.headers.get("origin") != request.app.state.settings.origin_for_host(request.headers.get("host", "")):
        reject(403, "ORIGIN_REJECTED")
    expected = csrf_for(request.app.state.settings, session_pair[1])
    supplied = request.headers.get("x-csrf-token", "")
    if len(supplied) != len(expected) or not hmac.compare_digest(supplied, expected):
        reject(403, "CSRF_REJECTED")


def require_fresh_grant(connection, session):
    now = int(time.time())
    result = connection.execute(m.sessions.update().where(m.sessions.c.token_hash == session["token_hash"], m.sessions.c.revoked.is_(False), m.sessions.c.reauth_until > now).values(reauth_until=0))
    if result.rowcount != 1:
        reject(403, "REAUTHENTICATION_REQUIRED")


def rate_limit(request, action, maximum, window=60):
    settings = request.app.state.settings
    # IP is only a temporary abuse-limit key, never an authentication/session binding.
    remote = request.client.host if request.client else "unknown"
    subject = getattr(request.state, "limit_subject", remote)
    key = keyed_hash(settings, "limit", action + "|" + subject)
    now = int(time.time())
    start = now - now % window
    with request.app.state.database.engine.begin() as connection:
        count = connection.execute(text("INSERT INTO rate_limits (key,count,window_start) VALUES (:key,1,:start) ON CONFLICT(key) DO UPDATE SET count=CASE WHEN window_start=:start THEN count+1 ELSE 1 END,window_start=:start RETURNING count"), {"key": key, "start": start}).scalar_one()
    if count > maximum:
        raise HTTPException(429, detail={"code": "RATE_LIMITED"}, headers={"Retry-After": str(window - now % window)})
    # A second, more generous shared transport budget prevents bypass by rotating sessions.
    if subject != remote:
        transport_key = keyed_hash(settings, "limit", "transport|" + action + "|" + remote)
        with request.app.state.database.engine.begin() as connection:
            total = connection.execute(text("INSERT INTO rate_limits (key,count,window_start) VALUES (:key,1,:start) ON CONFLICT(key) DO UPDATE SET count=CASE WHEN window_start=:start THEN count+1 ELSE 1 END,window_start=:start RETURNING count"), {"key": transport_key, "start": start}).scalar_one()
        if total > maximum * 20:
            raise HTTPException(429, detail={"code": "RATE_LIMITED"}, headers={"Retry-After": str(window - now % window)})
