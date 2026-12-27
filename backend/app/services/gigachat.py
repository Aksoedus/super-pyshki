import json
from pathlib import Path
import threading
import time
from urllib.parse import urlencode
from uuid import uuid4

from app.services.provider_http import request_json, ProviderError


class GigaChat:
    def __init__(self, settings):
        self.settings = settings
        self.ca_bundle = settings.gigachat_ca_bundle or str(Path(__file__).resolve().parents[1] / "trust/russian_trusted_root_ca.crt")
        self.lock = threading.Lock()
        self.token = ""
        self.expires = 0

    def access_token(self):
        with self.lock:
            if self.expires > time.time() + 60:
                return self.token
            if not self.settings.gigachat_auth_key:
                raise ProviderError("GIGACHAT_NOT_CONFIGURED")
            result = request_json(
                "https://ngw.devices.sberbank.ru:9443/api/v2/oauth", method="POST",
                headers={"Authorization": "Basic " + self.settings.gigachat_auth_key, "RqUID": str(uuid4()), "Content-Type": "application/x-www-form-urlencoded"},
                form=urlencode({"scope": self.settings.gigachat_scope}).encode(),
                ca_bundle=self.ca_bundle)
            self.token = result["access_token"]
            self.expires = result["expires_at"] / 1000
            return self.token

    def generate(self, offers):
        result = request_json("https://api.giga.chat/v1/chat/completions",
            method="POST", headers={"Authorization": "Bearer " + self.access_token()},
            body={"model": self.settings.gigachat_model, "stream": False, "max_tokens": 700, "temperature": 0.6,
                  "messages": [
                      {"role": "system", "content": 'Верни только JSON {"items":[{"code":"код","description":"описание до 240 символов"}]}. Включи каждый переданный код ровно один раз и поменяй их порядок. Не добавляй ингредиенты, цены и свойства продукта. Напиши короткие маркетинговые описания без HTML.'},
                      {"role": "user", "content": json.dumps(offers, ensure_ascii=False)}]},
            ca_bundle=self.ca_bundle)
        tokens = result.get("usage", {}).get("total_tokens", 0)
        if type(tokens) is not int or tokens < 0:
            tokens = 0
        # Return raw text so usage is accounted for even when its JSON is invalid.
        return result["choices"][0]["message"]["content"], tokens
