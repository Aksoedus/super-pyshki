from fastapi import APIRouter, Request, Response
from sqlalchemy import select

from app.models import schema as m
from app.schemas import CredentialResponse, KeyLabel, LoginOptions, SetupOptions
from app.security.sessions import ADMIN_COOKIE, audit, csrf_for, issue_session, protect_write, rate_limit, reject, session_for
from app.services import passkeys

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


@router.get("/context")
def context(request: Request, response: Response):
    rate_limit(request, "context", 120)
    try:
        session, raw = session_for(request)
    except Exception as error:
        from fastapi import HTTPException
        if not isinstance(error, HTTPException) or error.status_code != 401:
            raise
        with request.app.state.database.engine.begin() as connection:
            raw = issue_session(connection, request.app.state.settings, response)
        session, _ = ({"kind": "guest"}, raw)
    return {"csrf_token": csrf_for(request.app.state.settings, raw), "authenticated": session["kind"] == "admin", "setup_available": passkeys.setup_open(request.app.state.database)}


@router.post("/setup/options")
def setup_options(payload: SetupOptions, request: Request):
    pair = session_for(request)
    protect_write(request, pair)
    rate_limit(request, "setup", 8, 600)
    return passkeys.registration_options(request.app.state.database, pair[0], token=payload.token, label=payload.label)


@router.post("/registration/verify")
def registration_verify(payload: CredentialResponse, request: Request, response: Response):
    pair = session_for(request)
    protect_write(request, pair)
    rate_limit(request, "register_verify", 10, 600)
    return passkeys.registration_verify(request.app.state.database, pair[0], payload.challenge_id, payload.credential, response)


@router.post("/options")
def authentication_options(payload: LoginOptions, request: Request):
    pair = session_for(request, admin=payload.purpose == "reauth")
    protect_write(request, pair)
    rate_limit(request, "authentication", 15, 300)
    return passkeys.authentication_options(request.app.state.database, pair[0], payload.purpose == "reauth")


@router.post("/verify")
def authentication_verify(payload: CredentialResponse, request: Request, response: Response):
    pair = session_for(request)
    protect_write(request, pair)
    rate_limit(request, "auth_verify", 15, 300)
    return passkeys.authentication_verify(request.app.state.database, pair[0], payload.challenge_id, payload.credential, response)


@router.post("/logout")
def logout(request: Request, response: Response):
    pair = session_for(request, admin=True)
    protect_write(request, pair)
    with request.app.state.database.engine.begin() as connection:
        connection.execute(m.sessions.update().where(m.sessions.c.token_hash == pair[0]["token_hash"]).values(revoked=True))
        audit(connection, "admin.logout", pair[0]["admin_id"])
    response.delete_cookie(ADMIN_COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return {"ok": True}
