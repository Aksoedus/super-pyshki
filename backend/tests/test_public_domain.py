import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from test_passkeys import Authenticator, setup

PUBLIC = "https://shop.example"
ADMIN = "https://localhost"


@pytest.fixture
def domain_client(tmp_path):
    settings = Settings("test", "synthetic-domain-secret-" * 4, tmp_path / "database.db", ADMIN, "localhost",
                        "synthetic-domain-setup-" * 4, int(time.time()) + 3600, public_origin=PUBLIC)
    with TestClient(create_app(settings), base_url=ADMIN) as client:
        yield client, settings


def public_quote(client):
    context = client.get(PUBLIC + "/api/v1/auth/context").json()
    offer = client.get(PUBLIC + "/api/v1/pricing").json()["offers"][0]
    body = {"items": [{"code": offer["code"], "quantity": 2, "version": offer["version"]}]}
    headers = {"Origin": PUBLIC, "X-CSRF-Token": context["csrf_token"]}
    return body, headers, offer["price_minor"] * 2


def test_public_landing_and_quote(domain_client):
    client, _ = domain_client
    assert client.get(PUBLIC + "/").status_code == 200
    body, headers, amount = public_quote(client)
    result = client.post(PUBLIC + "/api/v1/quote", json=body, headers=headers)
    assert result.status_code == 200
    assert result.json()["amount_minor"] == amount


def test_public_origin_is_bound_to_request_host(domain_client):
    client, _ = domain_client
    body, headers, _ = public_quote(client)
    headers["Origin"] = ADMIN
    assert client.post(PUBLIC + "/api/v1/quote", json=body, headers=headers).status_code == 403
    headers["Origin"] = "https://evil.example"
    assert client.post(PUBLIC + "/api/v1/quote", json=body, headers=headers).status_code == 403
    assert client.post(PUBLIC + "/api/v1/quote", json=body, headers={"Origin": PUBLIC}).status_code == 403


def test_admin_pages_redirect_to_existing_passkey_origin(domain_client):
    client, _ = domain_client
    for path in ["/admin", "/admin/", "/admin/login", "/admin/setup"]:
        response = client.get(PUBLIC + path, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == ADMIN + path


def test_public_host_cannot_expose_admin_even_with_admin_cookie(domain_client):
    client, settings = domain_client
    setup(client, settings, Authenticator())
    assert client.get(ADMIN + "/api/v1/admin/overview").status_code == 200
    raw = client.cookies.get("__Host-mark1-admin")
    cookie = {"Cookie": "__Host-mark1-admin=" + raw}
    for path in ["/api/v1/admin/overview", "/api/v1/admin/passkeys", "/api/v1/admin/records/leads"]:
        assert client.get(PUBLIC + path, headers=cookie).status_code == 404
    context = client.get(PUBLIC + "/api/v1/auth/context", headers=cookie).json()
    assert context["authenticated"] is False
    assert client.post(PUBLIC + "/api/v1/auth/options", headers=cookie, json={"purpose": "login"}).status_code == 404
    assert client.post(PUBLIC + "/api/v1/auth/setup/options", json={"token": settings.setup_token}).status_code == 404
    assert client.get(ADMIN + "/api/v1/admin/overview").status_code == 200


def test_unknown_hosts_stay_rejected(domain_client):
    client, _ = domain_client
    assert client.get("https://evil.example/").status_code == 400


@pytest.mark.parametrize("origin", ["http://shop.example", "https://shop.example/path", "https://user@shop.example", "https://shop.example?x=1", ADMIN])
def test_invalid_public_origin_fails_closed(tmp_path, origin):
    with pytest.raises(RuntimeError):
        Settings("test", "synthetic-domain-secret-" * 4, tmp_path / "database.db", ADMIN, "localhost", public_origin=origin).validate()


def test_indexing_is_limited_to_the_storefront(domain_client):
    client, _ = domain_client
    page = client.get(PUBLIC + "/")
    assert "x-robots-tag" not in page.headers
    assert 'rel="canonical" href="https://shop.example/"' in page.text
    assert 'content="noindex' not in page.text
    assert "Disallow: /admin" in client.get(PUBLIC + "/robots.txt").text
    assert "Disallow: /\n" not in client.get(PUBLIC + "/robots.txt").text
    for url in (ADMIN + "/", ADMIN + "/admin/login", PUBLIC + "/api/v1/pricing"):
        assert "noindex" in client.get(url).headers["x-robots-tag"]
