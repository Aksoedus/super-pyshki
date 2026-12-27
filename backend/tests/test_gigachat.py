import json
from app.services.gigachat import GigaChat
from test_passkeys import env


def test_generation_uses_the_same_verified_ca_as_oauth(env, monkeypatch):
    calls = []

    def request(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/oauth"):
            return {"access_token": "synthetic-token", "expires_at": 9999999999999}
        return {"choices": [{"message": {"content": '{"items":[]}'}}], "usage": {"total_tokens": 15}}

    from dataclasses import replace
    settings = replace(env[2], gigachat_auth_key="synthetic-key")
    monkeypatch.setattr("app.services.gigachat.request_json", request)
    client = GigaChat(settings)
    text, tokens = client.generate([{"code": "classic"}])
    assert tokens == 15
    assert json.loads(text) == {"items": []}
    assert len(calls) == 2
    assert all(call[1]["ca_bundle"] == client.ca_bundle for call in calls)
    assert "secret" not in calls[1][1]["body"]["messages"][1]["content"]
