import time
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from sqlalchemy import select
from app.models import schema as m
from app.security.sessions import reject, audit
from app.services.provider_http import ProviderError
from app.services.yookassa import payment_id, confirmation_url


def owned_order(connection, identifier, owner):
    order = connection.execute(select(m.orders).where(m.orders.c.id == identifier, m.orders.c.owner_hash == owner)).mappings().first()
    if not order:
        reject(404, "NOT_FOUND")
    return dict(order)


def apply_payment(database, provider, attempt_id, data):
    with database.engine.begin() as connection:
        attempt = connection.execute(select(m.payment_attempts).where(m.payment_attempts.c.id == attempt_id)).mappings().one()
        order = connection.execute(select(m.orders).where(m.orders.c.id == attempt["order_id"])).mappings().one()
        try:
            identifier = payment_id(data["id"])
            amount = Decimal(data["amount"]["value"])
            valid = (amount.is_finite() and amount * 100 == order["amount_minor"]
                     and data["amount"]["currency"] == order["currency"] == "RUB"
                     and data["metadata"]["order_id"] == order["id"]
                     and data["metadata"]["attempt_id"] == attempt["id"]
                     and data["recipient"]["account_id"] == provider.settings.yookassa_shop_id
                     and data["test"] is True
                     and data["status"] in {"pending", "succeeded", "canceled"}
                     and (data["status"] != "succeeded" or data["paid"] is True)
                     and (not attempt["provider_id"] or attempt["provider_id"] == identifier))
        except (KeyError, TypeError, InvalidOperation, ValueError):
            valid = False
        if not valid:
            raise ProviderError("PAYMENT_VERIFICATION_FAILED")
        state = data["status"]
        if attempt["status"] in {"succeeded", "canceled"} and state != attempt["status"]:
            raise ProviderError("PAYMENT_STATUS_CONFLICT")
        url = attempt["confirmation_url"]
        if state == "pending":
            url = confirmation_url(data.get("confirmation", {}).get("confirmation_url") or url)
        now = int(time.time())
        connection.execute(m.payment_attempts.update().where(m.payment_attempts.c.id == attempt_id).values(
            provider_id=identifier, status=state, confirmation_url=url, checked_at=now, lease_until=0))
        key = identifier + ":" + state
        if not connection.execute(select(m.payment_events.c.key).where(m.payment_events.c.key == key)).first():
            connection.execute(m.payment_events.insert().values(key=key, attempt_id=attempt_id, status=state, created_at=now))
        connection.execute(m.payments.update().where(m.payments.c.order_id == order["id"]).values(provider="yookassa_test", status=state, provider_event_id=identifier))
        connection.execute(m.orders.update().where(m.orders.c.id == order["id"]).values(payment_status=state))
        return {"status": state, "confirmation_url": url if state == "pending" else None}


def start_payment(database, provider, order_id, owner):
    if not provider.enabled:
        reject(503, "PAYMENT_NOT_CONFIGURED")
    now = int(time.time())
    with database.engine.begin() as connection:
        order = owned_order(connection, order_id, owner)
        if order["status"] == "cancelled":
            reject(409, "ORDER_CANCELLED")
        row = connection.execute(select(m.payment_attempts).where(m.payment_attempts.c.order_id == order_id)).mappings().first()
        if row and row["status"] in {"succeeded", "canceled"}:
            return {"status": row["status"], "confirmation_url": None}
        if row and row["lease_until"] > now:
            reject(409, "PAYMENT_IN_PROGRESS")
        if not row:
            row = {"id": str(uuid4()), "order_id": order_id, "status": "creating", "created_at": now, "checked_at": 0, "lease_until": now + 90}
            connection.execute(m.payment_attempts.insert().values(**row))
        elif not row["provider_id"] and now - row["created_at"] > 23 * 3600:
            reject(409, "PAYMENT_REVIEW_REQUIRED")
        else:
            connection.execute(m.payment_attempts.update().where(m.payment_attempts.c.id == row["id"]).values(lease_until=now + 90))
        attempt = dict(row)
    try:
        data = provider.get(attempt["provider_id"]) if attempt.get("provider_id") else provider.create(attempt, order)
        return apply_payment(database, provider, attempt["id"], data)
    finally:
        with database.engine.begin() as connection:
            connection.execute(m.payment_attempts.update().where(m.payment_attempts.c.id == attempt["id"]).values(lease_until=0))


def reconcile(database, provider):
    if not provider.enabled:
        return
    now = int(time.time())
    with database.engine.begin() as connection:
        row = connection.execute(select(m.payment_attempts).where(
            m.payment_attempts.c.status.not_in(["succeeded", "canceled"]),
            m.payment_attempts.c.checked_at < now - 60,
            m.payment_attempts.c.lease_until < now).order_by(m.payment_attempts.c.checked_at).limit(1)).mappings().first()
        if not row:
            return
        connection.execute(m.payment_attempts.update().where(m.payment_attempts.c.id == row["id"]).values(lease_until=now + 90, checked_at=now))
        order = dict(connection.execute(select(m.orders).where(m.orders.c.id == row["order_id"])).mappings().one())
        attempt = dict(row)
    try:
        if attempt["provider_id"]:
            data = provider.get(attempt["provider_id"])
        elif order["status"] != "cancelled" and now - attempt["created_at"] < 23 * 3600:
            data = provider.create(attempt, order)
        else:
            return
        apply_payment(database, provider, attempt["id"], data)
    except ProviderError:
        pass
    finally:
        with database.engine.begin() as connection:
            connection.execute(m.payment_attempts.update().where(m.payment_attempts.c.id == attempt["id"]).values(lease_until=0))


def cancel_order(database, provider, order_id, owner):
    with database.engine.begin() as connection:
        order = owned_order(connection, order_id, owner)
        if order["status"] == "cancelled":
            return {"status": "cancelled", "payment_status": order["payment_status"]}
        if order["status"] != "new" or order["payment_status"] == "succeeded":
            reject(409, "ORDER_CANNOT_CANCEL")
        attempt = connection.execute(select(m.payment_attempts).where(m.payment_attempts.c.order_id == order_id)).mappings().first()
        if attempt and attempt["lease_until"] > int(time.time()):
            reject(409, "PAYMENT_IN_PROGRESS")
        identifier = attempt["provider_id"] if attempt else None
        attempt_id = attempt["id"] if attempt else None
    if identifier:
        if not provider.enabled:
            reject(503, "PAYMENT_NOT_CONFIGURED")
        apply_payment(database, provider, attempt_id, provider.get(identifier))
    with database.engine.begin() as connection:
        order = owned_order(connection, order_id, owner)
        if order["status"] == "cancelled":
            return {"status": "cancelled", "payment_status": order["payment_status"]}
        if order["status"] != "new" or order["payment_status"] == "succeeded":
            reject(409, "ORDER_CANNOT_CANCEL")
        attempt = connection.execute(select(m.payment_attempts).where(m.payment_attempts.c.order_id == order_id)).mappings().first()
        if attempt and attempt["lease_until"] > int(time.time()):
            reject(409, "PAYMENT_IN_PROGRESS")
        connection.execute(m.orders.update().where(m.orders.c.id == order_id).values(status="cancelled"))
        audit(connection, "order.cancelled_by_customer", None, order_id)
        return {"status": "cancelled", "payment_status": order["payment_status"]}
