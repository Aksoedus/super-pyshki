import hashlib
import json
import time
from uuid import uuid4

from sqlalchemy import select

from app.models import schema as m
from app.security.sessions import reject


def calculate(connection, lines):
    total, snapshots = 0, []
    for line in lines:
        offer = connection.execute(select(m.offers).where(m.offers.c.code == line.code, m.offers.c.active.is_(True))).mappings().first()
        if not offer:
            reject(409, "OFFER_UNAVAILABLE")
        if line.version != offer["version"]:
            reject(409, "PRICE_CHANGED")
        subtotal = line.quantity * offer["price_minor"]
        total += subtotal
        snapshots.append({"offer_code": line.code, "name_snapshot": offer["name"], "unit_price_minor": offer["price_minor"], "quantity": line.quantity, "line_total_minor": subtotal})
    return total, snapshots


def contact_user(connection, session, name, email):
    user_id = session["user_id"]
    if not user_id:
        user_id = str(uuid4())
        connection.execute(m.users.insert().values(id=user_id, name=name, email=email, created_at=int(time.time())))
        connection.execute(m.sessions.update().where(m.sessions.c.token_hash == session["token_hash"]).values(user_id=user_id))
    return user_id


def create_order(database, session, payload, idempotency_key):
    if not idempotency_key or not 16 <= len(idempotency_key) <= 128:
        reject(400, "IDEMPOTENCY_KEY_REQUIRED")
    key_hash = hashlib.sha256(idempotency_key.encode()).hexdigest()
    canonical = payload.model_dump()
    canonical["items"] = sorted(canonical["items"], key=lambda item: item["code"])
    request_hash = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
    with database.engine.begin() as connection:
        existing = connection.execute(select(m.idempotency).where(m.idempotency.c.owner_hash == session["token_hash"], m.idempotency.c.key_hash == key_hash)).mappings().first()
        if existing:
            if existing["request_hash"] != request_hash:
                reject(409, "IDEMPOTENCY_CONFLICT")
            order = connection.execute(select(m.orders).where(m.orders.c.id == existing["order_id"])).mappings().one()
            return {"id": order["id"], "amount_minor": order["amount_minor"], "payment_status": order["payment_status"]}
        if not payload.items:
            reject(422, "EMPTY_ORDER")
        total, lines = calculate(connection, payload.items)
        now, order_id = int(time.time()), str(uuid4())
        payment_status = "pending" if database.settings.yookassa_secret_key else "not_configured"
        user_id = contact_user(connection, session, payload.name, payload.email)
        connection.execute(m.orders.insert().values(id=order_id, owner_hash=session["token_hash"], user_id=user_id, amount_minor=total, currency="RUB", status="new", payment_status=payment_status, created_at=now))
        for line in lines:
            connection.execute(m.items.insert().values(id=str(uuid4()), order_id=order_id, **line))
        connection.execute(m.payments.insert().values(id=str(uuid4()), order_id=order_id, provider="yookassa_test" if database.settings.yookassa_secret_key else "disabled", status=payment_status, amount_minor=total, currency="RUB", provider_event_id=None, created_at=now))
        connection.execute(m.idempotency.insert().values(owner_hash=session["token_hash"], key_hash=key_hash, request_hash=request_hash, order_id=order_id, created_at=now))
        return {"id": order_id, "amount_minor": total, "payment_status": payment_status}
