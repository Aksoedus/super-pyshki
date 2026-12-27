import copy
import time
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select
from app.models import schema as m
from app.services.payments import start_payment, apply_payment
from app.services.provider_http import ProviderError
from test_passkeys import env, headers


class Provider:
    enabled = True

    def __init__(self, settings):
        self.settings = replace(settings, yookassa_shop_id="123", yookassa_secret_key="test_synthetic")
        self.result = None
        self.calls = []

    def create(self, attempt, order):
        self.calls.append(attempt["id"])
        self.result = {"id": str(uuid4()), "test": True, "status": "pending", "paid": False,
                       "recipient": {"account_id": "123"},
                       "metadata": {"order_id": order["id"], "attempt_id": attempt["id"]},
                       "amount": {"currency": "RUB", "value": "90.00"},
                       "confirmation": {"confirmation_url": "https://yoomoney.ru/test"}}
        return self.result

    def get(self, identifier):
        return self.result


def new_order(c):
    h = headers(c)
    result = c.post("/api/v1/orders", headers={**h, "Idempotency-Key": str(uuid4())}, json={
        "name": "Synthetic", "email": "test@example.com", "items": [{"code": "classic", "quantity": 2, "version": 1}]})
    assert result.status_code == 201
    return result.json()["id"], h


def test_payment_replay_and_duplicate_webhook(env):
    c, a, s = env
    provider = Provider(s)
    a.state.yookassa = provider
    identifier, h = new_order(c)
    url = "/api/v1/orders/" + identifier + "/payment"
    assert c.post(url).status_code == 403
    assert c.post(url, headers=h).status_code == 200
    assert c.post(url, headers=h).status_code == 200
    assert len(provider.calls) == 1
    provider.result.update(status="succeeded", paid=True)
    notification = {"type": "notification", "event": "payment.succeeded", "object": {"id": provider.result["id"], "amount": {"value": "1.00"}}}
    for _ in range(2):
        assert c.post("/api/v1/payments/yookassa/webhook", json=notification).status_code == 200
    assert c.get("/api/v1/orders/" + identifier).json()["payment_status"] == "succeeded"
    with a.state.database.engine.begin() as conn:
        assert len(conn.execute(select(m.payment_events)).all()) == 2


@pytest.mark.parametrize("fault", ["test", "amount", "currency", "order", "recipient", "paid", "id"])
def test_forged_provider_fields_do_not_mark_paid(env, fault):
    c, a, s = env
    provider = Provider(s)
    a.state.yookassa = provider
    identifier, h = new_order(c)
    c.post("/api/v1/orders/" + identifier + "/payment", headers=h)
    value = copy.deepcopy(provider.result)
    value.update(status="succeeded", paid=True)
    if fault == "test": value["test"] = False
    if fault == "amount": value["amount"]["value"] = "0.90"
    if fault == "currency": value["amount"]["currency"] = "USD"
    if fault == "order": value["metadata"]["order_id"] = str(uuid4())
    if fault == "recipient": value["recipient"]["account_id"] = "wrong"
    if fault == "paid": value["paid"] = False
    if fault == "id": value["id"] = str(uuid4())
    with pytest.raises(ProviderError):
        apply_payment(a.state.database, provider, value["metadata"]["attempt_id"], value)
    assert c.get("/api/v1/orders/" + identifier).json()["payment_status"] != "succeeded"


def test_payment_ownership_and_cancellation(env):
    c, a, s = env
    provider = Provider(s)
    a.state.yookassa = provider
    identifier, h = new_order(c)
    c.post("/api/v1/orders/" + identifier + "/payment", headers=h)
    provider.result["status"] = "canceled"
    response = c.post("/api/v1/orders/" + identifier + "/payment", headers=h)
    assert response.json()["status"] == "canceled"
    c.cookies.clear()
    assert c.post("/api/v1/orders/" + identifier + "/payment", headers=headers(c)).status_code == 404


def test_uncertain_payment_reuses_key_and_expires_safely(env):
    c, a, s = env
    provider = Provider(s)
    identifier, _ = new_order(c)
    with a.state.database.engine.begin() as conn:
        owner = conn.execute(select(m.orders.c.owner_hash).where(m.orders.c.id == identifier)).scalar_one()
    original = provider.create
    def timeout(attempt, order):
        provider.calls.append(attempt["id"])
        raise ProviderError("TIMEOUT")
    provider.create = timeout
    with pytest.raises(ProviderError):
        start_payment(a.state.database, provider, identifier, owner)
    provider.create = original
    start_payment(a.state.database, provider, identifier, owner)
    assert len(set(provider.calls)) == 1


def test_live_key_rejected(env):
    with pytest.raises(RuntimeError):
        replace(env[2], yookassa_shop_id="123", yookassa_secret_key="live_forbidden").validate()


def test_cancel_before_payment_keeps_history_and_allows_next_order(env):
    c, a, _ = env
    identifier, h = new_order(c)
    url = "/api/v1/orders/" + identifier + "/cancel"
    assert c.post(url).status_code == 403
    assert c.post(url, headers=h).status_code == 200
    assert c.post(url, headers=h).status_code == 200
    assert c.get("/api/v1/orders/" + identifier).json()["status"] == "cancelled"
    second, _ = new_order(c)
    assert second != identifier
    with a.state.database.engine.begin() as conn:
        assert len(conn.execute(select(m.orders)).all()) == 2


def test_cancel_pending_keeps_real_provider_status(env):
    c, a, s = env
    provider = Provider(s)
    a.state.yookassa = provider
    identifier, h = new_order(c)
    c.post("/api/v1/orders/" + identifier + "/payment", headers=h)
    result = c.post("/api/v1/orders/" + identifier + "/cancel", headers=h)
    assert result.status_code == 200
    order = c.get("/api/v1/orders/" + identifier).json()
    assert order["status"] == "cancelled"
    assert order["payment_status"] == "pending"
    assert c.post("/api/v1/orders/" + identifier + "/payment", headers=h).status_code == 409
    # Late success must still be recorded honestly for the owner.
    provider.result.update(status="succeeded", paid=True)
    notification = {"type": "notification", "event": "payment.succeeded", "object": {"id": provider.result["id"]}}
    assert c.post("/api/v1/payments/yookassa/webhook", json=notification).status_code == 200
    order = c.get("/api/v1/orders/" + identifier).json()
    assert order["status"] == "cancelled" and order["payment_status"] == "succeeded"


def test_cancel_checks_provider_and_rejects_already_paid(env):
    c, a, s = env
    provider = Provider(s)
    a.state.yookassa = provider
    identifier, h = new_order(c)
    c.post("/api/v1/orders/" + identifier + "/payment", headers=h)
    provider.result.update(status="succeeded", paid=True)
    assert c.post("/api/v1/orders/" + identifier + "/cancel", headers=h).status_code == 409
    assert c.get("/api/v1/orders/" + identifier).json()["status"] == "new"


def test_cancel_foreign_order_denied(env):
    c, a, s = env
    identifier, _ = new_order(c)
    c.cookies.clear()
    assert c.post("/api/v1/orders/" + identifier + "/cancel", headers=headers(c)).status_code == 404


def test_cancel_provider_outage_preserves_order(env):
    c, a, s = env
    provider = Provider(s)
    a.state.yookassa = provider
    identifier, h = new_order(c)
    c.post("/api/v1/orders/" + identifier + "/payment", headers=h)
    def unavailable(identifier):
        raise ProviderError("TIMEOUT")
    provider.get = unavailable
    assert c.post("/api/v1/orders/" + identifier + "/cancel", headers=h).status_code == 503
    assert c.get("/api/v1/orders/" + identifier).json()["status"] == "new"
