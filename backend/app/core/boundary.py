import json
from uuid import uuid4
from urllib.parse import urlsplit

from starlette.responses import JSONResponse, RedirectResponse

CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"


class SecurityBoundary:
    """Pure ASGI boundary: validate Host/TLS and buffer at most 64 KiB before routing."""
    def __init__(self, app, settings):
        self.app, self.settings = app, settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        host = headers.get(b"host", b"").decode("latin-1").lower()
        allowed = {urlsplit(self.settings.origin).netloc.lower(), self.settings.rp_id.lower() + ":443"}
        allowed.update(self.settings.public_hosts)
        public_site = host in self.settings.public_hosts
        scope["state"]["public_site"] = public_site
        health_probe = scope["path"] == "/health"

        async def secure_send(message):
            if message["type"] == "http.response.start":
                pairs = list(message.get("headers", []))
                protected = {
                    b"content-security-policy": CSP.encode(), b"x-content-type-options": b"nosniff", b"x-frame-options": b"DENY",
                    b"referrer-policy": b"no-referrer", b"cache-control": b"no-store", b"x-robots-tag": b"noindex, nofollow",
                    b"permissions-policy": b"camera=(), microphone=(), geolocation=(), payment=(), publickey-credentials-create=(self), publickey-credentials-get=(self)",
                    b"x-request-id": request_id.encode(),
                }
                if public_site and message["status"] == 200 and (scope["path"] == "/" or scope["path"].startswith("/assets/")):
                    protected.pop(b"x-robots-tag")
                if self.settings.production:
                    protected[b"strict-transport-security"] = b"max-age=31536000"
                pairs = [(k, v) for k, v in pairs if k.lower() not in protected]
                message["headers"] = pairs + list(protected.items())
            await send(message)

        if not health_probe and host not in allowed:
            return await JSONResponse({"code": "HOST_REJECTED"}, 400)(scope, receive, secure_send)
        secure = scope.get("scheme") == "https" or (self.settings.proxy_mode == "amvera" and headers.get(b"x-forwarded-proto", b"").lower() == b"https")
        if self.settings.production and not secure and not health_probe:
            if scope["method"] not in {"GET", "HEAD"}:
                return await JSONResponse({"code": "HTTPS_REQUIRED"}, 400)(scope, receive, secure_send)
            return await RedirectResponse(self.settings.origin_for_host(host) + scope["path"], status_code=308)(scope, receive, secure_send)
        if public_site:
            path = scope["path"]
            if path == "/admin" or path.startswith("/admin/"):
                if scope["method"] in {"GET", "HEAD"}:
                    return await RedirectResponse(self.settings.origin + path, status_code=303)(scope, receive, secure_send)
                return await JSONResponse({"code": "NOT_FOUND"}, 404)(scope, receive, secure_send)
            if path.startswith("/api/v1/admin") or (path.startswith("/api/v1/auth/") and (path != "/api/v1/auth/context" or scope["method"] != "GET")):
                return await JSONResponse({"code": "NOT_FOUND"}, 404)(scope, receive, secure_send)
        body = bytearray()
        if scope["method"] not in {"GET", "HEAD"}:
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > 65536:
                    return await JSONResponse({"code": "REQUEST_TOO_LARGE"}, 413)(scope, receive, secure_send)
                if not message.get("more_body", False):
                    break
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay if scope["method"] not in {"GET", "HEAD"} else receive, secure_send)
