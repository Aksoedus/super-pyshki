import time
from uuid import uuid4

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.models import schema as m
from app.schemas import LeadInput, OrderInput, QuoteInput
from app.security.sessions import protect_write, rate_limit, reject, session_for
from app.services.shop import calculate, contact_user, create_order

router = APIRouter(prefix="/api/v1", tags=["public"])


@router.get("/pricing")
def pricing(request: Request):
    with request.app.state.database.engine.begin() as connection:
        return {"currency": "RUB", "offers": [dict(row) for row in connection.execute(select(m.offers).where(m.offers.c.active.is_(True))).mappings()]}


@router.get("/site")
def site(request: Request):
    with request.app.state.database.engine.begin() as connection:
        return {row["key"]: {"value": row["value"], "version": row["version"]} for row in connection.execute(select(m.settings_table)).mappings()}


@router.post("/quote")
def quote(payload: QuoteInput, request: Request):
    pair = session_for(request)
    protect_write(request, pair)
    rate_limit(request, "quote", 90)
    with request.app.state.database.engine.begin() as connection:
        total, _ = calculate(connection, payload.items)
    return {"amount_minor": total, "currency": "RUB"}


@router.post("/leads", status_code=201)
def lead(payload: LeadInput, request: Request):
    pair = session_for(request)
    protect_write(request, pair)
    rate_limit(request, "lead", 3, 600)
    with request.app.state.database.engine.begin() as connection:
        user_id = contact_user(connection, pair[0], payload.name, payload.email)
        lead_id = str(uuid4())
        connection.execute(m.leads.insert().values(id=lead_id, user_id=user_id, name=payload.name, email=payload.email, message=payload.message, status="new", created_at=int(time.time())))
    return {"id": lead_id, "saved": True}


@router.post("/orders", status_code=201)
def order(payload: OrderInput, request: Request):
    pair = session_for(request)
    protect_write(request, pair)
    rate_limit(request, "order", 5, 300)
    return create_order(request.app.state.database, pair[0], payload, request.headers.get("idempotency-key"))


@router.get("/orders/{order_id}")
def order_status(order_id: str, request: Request):
    pair = session_for(request)
    with request.app.state.database.engine.begin() as connection:
        row = connection.execute(select(m.orders).where(m.orders.c.id == order_id, m.orders.c.owner_hash == pair[0]["token_hash"])).mappings().first()
        if not row:
            reject(404, "NOT_FOUND")
        return {key: row[key] for key in ("id", "amount_minor", "currency", "status", "payment_status")}

@router.get("/assortment")
def assortment(request: Request):
    with request.app.state.database.engine.begin() as connection:
        rows = connection.execute(select(m.assortment).join(m.offers, m.offers.c.code == m.assortment.c.code).where(m.offers.c.active.is_(True)).order_by(m.assortment.c.position)).mappings()
        return {"items": [dict(row) for row in rows]}


@router.get("/payment-config")
def payment_config(request: Request):
    return {"enabled": request.app.state.yookassa.enabled, "test": True}
