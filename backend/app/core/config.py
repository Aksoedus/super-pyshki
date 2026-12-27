import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    environment: str
    secret_key: str = field(repr=False)
    database_path: Path
    origin: str
    rp_id: str
    setup_token: str = field(default="", repr=False)
    setup_expires_at: int = 0
    proxy_mode: str = "none"
    service_name: str = "mark-1"
    public_origin: str = ""
    yookassa_shop_id: str = ""
    yookassa_secret_key: str = field(default="", repr=False)
    gigachat_auth_key: str = field(default="", repr=False)
    gigachat_ca_bundle: str = ""
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_model: str = "GigaChat-2"

    @property
    def public_hosts(self):
        if not self.public_origin:
            return frozenset()
        parsed = urlsplit(self.public_origin)
        return frozenset({parsed.netloc.lower(), parsed.hostname.lower() + ":443"})

    def origin_for_host(self, host):
        return self.public_origin if host.lower() in self.public_hosts else self.origin

    @property
    def production(self):
        return self.environment == "production"

    @property
    def allowed_hosts(self):
        return (self.rp_id,)

    def validate(self):
        parsed = urlsplit(self.origin)
        if self.environment not in {"production", "development", "test"}:
            raise RuntimeError("Invalid APP_ENV")
        if len(self.secret_key) < 43:
            raise RuntimeError("SECRET_KEY must contain at least 32 random bytes encoded as URL-safe text")
        if parsed.hostname != self.rp_id or parsed.path not in {"", "/"} or parsed.query or parsed.fragment or parsed.username or parsed.password:
            raise RuntimeError("WEBAUTHN_ORIGIN and WEBAUTHN_RP_ID must describe the exact same host")
        if parsed.scheme != "https" and not (self.environment != "production" and parsed.scheme == "http" and self.rp_id == "localhost"):
            raise RuntimeError("HTTPS WebAuthn origin required")
        if self.production and self.database_path.as_posix() != "/data/database.db":
            raise RuntimeError("Production DATABASE_PATH must be /data/database.db")
        if not self.database_path.is_absolute():
            raise RuntimeError("DATABASE_PATH must be absolute")
        if self.setup_token and (len(self.setup_token) < 43 or not self.setup_expires_at):
            raise RuntimeError("A strong setup token and explicit UTC expiry are required")
        if self.proxy_mode not in {"none", "amvera"}:
            raise RuntimeError("Invalid PROXY_MODE")
        if self.public_origin:
            public = urlsplit(self.public_origin)
            try:
                valid_port = public.port in {None, 443}
            except ValueError:
                valid_port = False
            if (public.scheme != "https" or not public.hostname or public.path or public.query or public.fragment
                    or public.username or public.password or not valid_port or public.hostname == self.rp_id
                    or self.public_origin != "https://" + public.netloc.lower()):
                raise RuntimeError("PUBLIC_ORIGIN must be a distinct exact HTTPS origin")
        if bool(self.yookassa_shop_id) != bool(self.yookassa_secret_key):
            raise RuntimeError("Both YooKassa credentials are required")
        if self.yookassa_secret_key and (not self.yookassa_secret_key.startswith("test_") or not self.yookassa_shop_id.isdigit()):
            raise RuntimeError("Only YooKassa test credentials are allowed")
        return self

    @classmethod
    def from_env(cls):
        expiry = os.getenv("ADMIN_SETUP_TOKEN_EXPIRES_AT", "")
        try:
            parsed_expiry = datetime.fromisoformat(expiry.replace("Z", "+00:00")) if expiry else None
            if parsed_expiry and parsed_expiry.tzinfo is None:
                raise ValueError("Timezone required")
            expires = int(parsed_expiry.timestamp()) if parsed_expiry else 0
        except ValueError:
            raise RuntimeError("Invalid setup-token expiry; use UTC ISO 8601") from None
        return cls(
            yookassa_shop_id=os.getenv("YOOKASSA_SHOP_ID", ""),
            yookassa_secret_key=os.getenv("YOOKASSA_SECRET_KEY", ""),
            gigachat_auth_key=os.getenv("GIGACHAT_AUTH_KEY", ""),
            gigachat_ca_bundle=os.getenv("GIGACHAT_CA_BUNDLE", ""),
            gigachat_scope=os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
            gigachat_model=os.getenv("GIGACHAT_MODEL", "GigaChat-2"),
            environment=os.getenv("APP_ENV", "production"),
            secret_key=os.getenv("SECRET_KEY", ""),
            database_path=Path(os.getenv("DATABASE_PATH", "/data/database.db")),
            origin=os.getenv("WEBAUTHN_ORIGIN", "").rstrip("/"),
            rp_id=os.getenv("WEBAUTHN_RP_ID", ""),
            setup_token=os.getenv("ADMIN_SETUP_TOKEN", ""),
            setup_expires_at=expires,
            proxy_mode=os.getenv("PROXY_MODE", "none"),
            public_origin=os.getenv("PUBLIC_ORIGIN", "").rstrip("/"),
        ).validate()
