import base64
from urllib.parse import urlsplit
from uuid import UUID

from app.services.provider_http import request_json, ProviderError


def payment_id(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ProviderError("INVALID_PAYMENT_ID") from None


def confirmation_url(value):
    try:
        parsed = urlsplit(value or "")
        port = parsed.port
    except (ValueError, TypeError):
        raise ProviderError("INVALID_CONFIRMATION_URL") from None
    if parsed.scheme != "https" or parsed.hostname not in {"yoomoney.ru", "yookassa.ru"} or parsed.username or parsed.password or port not in {None, 443}:
        raise ProviderError("INVALID_CONFIRMATION_URL")
    return value


class YooKassa:
    def __init__(self, settings):
        self.settings = settings

    @property
    def enabled(self):
        return bool(self.settings.yookassa_secret_key)

    def call(self, method, path, body=None, key=None):
        credentials = base64.b64encode((self.settings.yookassa_shop_id + ":" + self.settings.yookassa_secret_key).encode()).decode()
        headers = {"Authorization": "Basic " + credentials}
        if key:
            headers["Idempotence-Key"] = key
        return request_json("https://api.yookassa.ru/v3/payments" + path, method=method, headers=headers, body=body)

    def create(self, attempt, order):
        return self.call("POST", "", {
            "amount": {"value": f'{order["amount_minor"] // 100}.{order["amount_minor"] % 100:02d}', "currency": "RUB"},
            "capture": True,
            "confirmation": {"type": "redirect", "return_url": (self.settings.public_origin or self.settings.origin) + "/?order=" + order["id"] + "#order"},
            "metadata": {"order_id": order["id"], "attempt_id": attempt["id"]},
            "description": "Супер пышки — заказ " + order["id"],
        }, attempt["id"])

    def get(self, identifier):
        return self.call("GET", "/" + payment_id(identifier))
