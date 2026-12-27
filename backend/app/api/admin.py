import time
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from app.models import schema as m
from app.schemas import AutomationInput, AutomationCommand, KeyLabel, LeadStatus, OrderStatus, PriceInput, SettingInput
from app.security.sessions import ADMIN_COOKIE, audit, protect_write, rate_limit, reject, require_fresh_grant, session_for
from app.services.passkeys import registration_options
from app.services.automation import current, change_settings, claim, execute


def admin_required(request: Request):
    return session_for(request, admin=True)[0]


router = APIRouter(prefix="/api/v1/admin", dependencies=[Depends(admin_required)], tags=["administration"])


def write_access(request):
    pair = session_for(request, admin=True)
    protect_write(request, pair)
    rate_limit(request, "admin_write", 30)
    return pair[0]


@router.get("/overview")
def overview(request: Request):
    with request.app.state.database.engine.begin() as connection:
        return {name: connection.execute(select(func.count()).select_from(table)).scalar_one() for name, table in {"users": m.users, "leads": m.leads, "orders": m.orders, "payments": m.payments}.items()}


TABLES = {"users": m.users, "leads": m.leads, "orders": m.orders, "payments": m.payments, "audit": m.audit, "pricing": m.offers, "settings": m.settings_table, "payment_attempts": m.payment_attempts}


@router.get("/records/{section}")
def records(section: str, request: Request, offset: int = Query(0, ge=0, le=100000), limit: int = Query(30, ge=1, le=100)):
    table = TABLES.get(section)
    if table is None:
        reject(404, "NOT_FOUND")
    with request.app.state.database.engine.begin() as connection:
        query = select(table)
        if "created_at" in table.c:
            query = query.order_by(table.c.created_at.desc(), table.c.id.desc())
        else:
            query = query.order_by(list(table.primary_key.columns)[0])
        rows = [dict(row) for row in connection.execute(query.offset(offset).limit(limit)).mappings()]
        count = connection.execute(select(func.count()).select_from(table)).scalar_one()
    return {"items": rows, "total": count, "offset": offset, "limit": limit}


@router.get("/passkeys")
def passkey_list(request: Request):
    session, _ = session_for(request, admin=True)
    with request.app.state.database.engine.begin() as connection:
        rows = connection.execute(select(m.passkeys.c.id, m.passkeys.c.label, m.passkeys.c.device_type, m.passkeys.c.backed_up, m.passkeys.c.created_at, m.passkeys.c.last_used_at).where(m.passkeys.c.admin_id == session["admin_id"], m.passkeys.c.revoked.is_(False))).mappings()
        return {"items": [dict(row) for row in rows]}


@router.post("/passkeys/options")
def backup_options(payload: KeyLabel, request: Request):
    session = write_access(request)
    return registration_options(request.app.state.database, session, label=payload.label, backup=True)


@router.delete("/passkeys/{key_id}")
def revoke_key(key_id: str, request: Request):
    session = write_access(request)
    with request.app.state.database.engine.begin() as connection:
        require_fresh_grant(connection, session)
        keys = connection.execute(select(m.passkeys.c.id).where(m.passkeys.c.admin_id == session["admin_id"], m.passkeys.c.revoked.is_(False))).scalars().all()
        if key_id not in keys:
            reject(404, "NOT_FOUND")
        if len(keys) <= 1:
            reject(409, "LAST_PASSKEY_REQUIRED")
        connection.execute(m.passkeys.update().where(m.passkeys.c.id == key_id).values(revoked=True))
        # Removing an authenticator also invalidates all other existing admin sessions.
        connection.execute(m.sessions.update().where(m.sessions.c.admin_id == session["admin_id"], m.sessions.c.token_hash != session["token_hash"]).values(revoked=True))
        audit(connection, "passkey.revoked", session["admin_id"], key_id)
    return {"ok": True}


@router.get("/sessions")
def session_list(request: Request):
    session, _ = session_for(request, admin=True)
    with request.app.state.database.engine.begin() as connection:
        rows = connection.execute(select(m.sessions.c.id, m.sessions.c.created_at, m.sessions.c.last_seen_at, m.sessions.c.expires_at).where(m.sessions.c.admin_id == session["admin_id"], m.sessions.c.kind == "admin", m.sessions.c.revoked.is_(False), m.sessions.c.expires_at > int(time.time()))).mappings()
        return {"current_id": session["id"], "items": [dict(row) for row in rows]}


@router.post("/sessions/revoke-all")
def revoke_all(request: Request, response: Response):
    session = write_access(request)
    with request.app.state.database.engine.begin() as connection:
        require_fresh_grant(connection, session)
        connection.execute(m.sessions.update().where(m.sessions.c.admin_id == session["admin_id"]).values(revoked=True))
        audit(connection, "admin.sessions_revoked", session["admin_id"])
    response.delete_cookie(ADMIN_COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return {"ok": True}


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: str, request: Request):
    session = write_access(request)
    with request.app.state.database.engine.begin() as connection:
        require_fresh_grant(connection, session)
        result = connection.execute(m.sessions.update().where(m.sessions.c.id == session_id, m.sessions.c.admin_id == session["admin_id"]).values(revoked=True))
        if not result.rowcount:
            reject(404, "NOT_FOUND")
        audit(connection, "admin.session_revoked", session["admin_id"], session_id)
    return {"ok": True}


@router.patch("/pricing/{code}")
def update_price(code: str, payload: PriceInput, request: Request):
    session = write_access(request)
    with request.app.state.database.engine.begin() as connection:
        require_fresh_grant(connection, session)
        result = connection.execute(m.offers.update().where(m.offers.c.code == code, m.offers.c.version == payload.version).values(price_minor=payload.price_minor, active=payload.active, version=payload.version + 1))
        if not result.rowcount:
            reject(409, "VERSION_CONFLICT")
        audit(connection, "pricing.updated", session["admin_id"], code)
    return {"ok": True}


@router.patch("/settings/{key}")
def update_setting(key: str, payload: SettingInput, request: Request):
    if key not in {"address", "email", "hours", "demo_stat"} or (key == "demo_stat" and (not payload.value.isdigit() or int(payload.value) > 1000000)):
        reject(422, "INVALID_SETTING")
    session = write_access(request)
    with request.app.state.database.engine.begin() as connection:
        require_fresh_grant(connection, session)
        result = connection.execute(m.settings_table.update().where(m.settings_table.c.key == key, m.settings_table.c.version == payload.version).values(value=payload.value, version=payload.version + 1))
        if not result.rowcount:
            reject(409, "VERSION_CONFLICT")
        audit(connection, "site.setting_updated", session["admin_id"], key)
    return {"ok": True}


@router.patch("/leads/{lead_id}")
def lead_status(lead_id: str, payload: LeadStatus, request: Request):
    session = write_access(request)
    with request.app.state.database.engine.begin() as connection:
        require_fresh_grant(connection, session)
        result = connection.execute(m.leads.update().where(m.leads.c.id == lead_id).values(status=payload.status))
        if not result.rowcount:
            reject(404, "NOT_FOUND")
        audit(connection, "lead.status_updated", session["admin_id"], lead_id)
    return {"ok": True}


@router.patch("/orders/{order_id}")
def order_status(order_id: str, payload: OrderStatus, request: Request):
    session = write_access(request)
    transitions = {"new": {"confirmed", "cancelled"}, "confirmed": {"ready", "cancelled"}, "ready": {"completed"}, "completed": set(), "cancelled": set()}
    with request.app.state.database.engine.begin() as connection:
        require_fresh_grant(connection, session)
        row = connection.execute(select(m.orders).where(m.orders.c.id == order_id)).mappings().first()
        if not row:
            reject(404, "NOT_FOUND")
        if payload.status not in transitions.get(row["status"], set()):
            reject(409, "INVALID_TRANSITION")
        connection.execute(m.orders.update().where(m.orders.c.id == order_id).values(status=payload.status))
        audit(connection, "order.status_updated", session["admin_id"], order_id)
    return {"ok": True}


@router.post("/backups", status_code=201)
def create_backup(request: Request):
    session = write_access(request)
    database = request.app.state.database
    rate_limit(request, "backup", 2, 3600)
    with database.engine.begin() as connection:
        require_fresh_grant(connection, session)
    backup_id, path = database.backup()
    with database.engine.begin() as connection:
        connection.execute(m.backups.insert().values(id=backup_id, filename=path.name, created_at=int(time.time()), size=path.stat().st_size))
        audit(connection, "database.backup_created", session["admin_id"], backup_id)
    return {"id": backup_id}


@router.get("/backups/{backup_id}")
def download_backup(backup_id: str, request: Request):
    database = request.app.state.database
    with database.engine.begin() as connection:
        row = connection.execute(select(m.backups).where(m.backups.c.id == backup_id)).mappings().first()
    if not row:
        reject(404, "NOT_FOUND")
    folder = database.path.parent / "backups"
    path = (folder / row["filename"]).resolve()
    if path.parent != folder.resolve() or not path.is_file():
        reject(404, "NOT_FOUND")
    return FileResponse(path, media_type="application/octet-stream", filename="mark1-backup.db")

@router.get("/automation")
def automation_state(request: Request):
    with request.app.state.database.engine.begin() as connection:
        settings = current(connection)
        runs = [dict(r) for r in connection.execute(select(m.automation_runs).order_by(m.automation_runs.c.created_at.desc()).limit(30)).mappings()]
        usage = [dict(r) for r in connection.execute(select(m.automation_usage).order_by(m.automation_usage.c.day.desc()).limit(30)).mappings()]
    return {"settings": settings, "runs": runs, "usage": usage}


@router.patch("/automation")
def automation_update(payload: AutomationInput, request: Request):
    session = write_access(request)
    return change_settings(request.app.state.database, payload, session=session)


@router.post("/automation/stop")
def automation_stop(payload: AutomationCommand, request: Request):
    session = write_access(request)
    return change_settings(request.app.state.database, payload, stop=True, session=session)


@router.post("/automation/run")
def automation_run(payload: AutomationCommand, request: Request):
    session = write_access(request)
    job = claim(request.app.state.database, manual=True, session=session, expected_version=payload.version)
    if not job:
        reject(409, "AUTOMATION_BUSY_OR_LIMIT")
    execute(request.app.state.database, request.app.state.gigachat, job)
    with request.app.state.database.engine.begin() as connection:
        run = connection.execute(select(m.automation_runs.c.status, m.automation_runs.c.error).where(m.automation_runs.c.id == job["id"])).mappings().one()
    return {"ok": run["status"] == "applied", "run_status": run["status"], "error": run["error"]}

@router.get("/orders/{order_id}/details")
def order_details(order_id: str, request: Request):
    with request.app.state.database.engine.begin() as connection:
        if not connection.execute(select(m.orders.c.id).where(m.orders.c.id == order_id)).first():
            reject(404, "NOT_FOUND")
        items = [dict(r) for r in connection.execute(select(m.items).where(m.items.c.order_id == order_id)).mappings()]
    return {"items": items}
