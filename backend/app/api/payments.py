from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import select

from app.schemas import Input
from app.models import schema as m
from app.security.sessions import session_for, protect_write, rate_limit, reject
from app.services.payments import start_payment, apply_payment, cancel_order
from app.services.provider_http import ProviderError
from app.services.yookassa import payment_id

router = APIRouter(prefix="/api/v1", tags=["payments"])


class Notification(Input):
    type: str = Field(max_length=30)
    event: str = Field(max_length=60)
    object: dict


@router.post("/orders/{order_id}/payment")
def payment(order_id: str, request: Request):
    pair = session_for(request)
    protect_write(request, pair)
    rate_limit(request, "payment", 10, 300)
    try:
        return start_payment(request.app.state.database, request.app.state.yookassa, order_id, pair[0]["token_hash"])
    except ProviderError:
        reject(503, "PAYMENT_UNAVAILABLE")


@router.post("/payments/yookassa/webhook")
def webhook(payload: Notification, request: Request):
    rate_limit(request, "payment_webhook", 120, 60)
    provider = request.app.state.yookassa
    if not provider.enabled:
        reject(503, "PAYMENT_NOT_CONFIGURED")
    if payload.type != "notification" or payload.event not in {"payment.succeeded", "payment.canceled", "payment.waiting_for_capture"}:
        reject(422, "INVALID_NOTIFICATION")
    try:
        identifier = payment_id(payload.object.get("id"))
        data = provider.get(identifier)
        if data.get("id") != identifier:
            raise ProviderError("PAYMENT_ID_MISMATCH")
        attempt_id = data.get("metadata", {}).get("attempt_id")
        with request.app.state.database.engine.begin() as connection:
            row = connection.execute(select(m.payment_attempts.c.id).where(m.payment_attempts.c.id == attempt_id)).first()
        if not row:
            reject(404, "NOT_FOUND")
        apply_payment(request.app.state.database, provider, attempt_id, data)
    except ProviderError:
        reject(503, "PAYMENT_VERIFICATION_FAILED")
    return {"ok": True}


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, request: Request):
    pair = session_for(request)
    protect_write(request, pair)
    rate_limit(request, "order_cancel", 10, 300)
    try:
        return cancel_order(request.app.state.database, request.app.state.yookassa, order_id, pair[0]["token_hash"])
    except ProviderError:
        reject(503, "PAYMENT_UNAVAILABLE")
