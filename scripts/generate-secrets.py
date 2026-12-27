import argparse
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from private_secrets import STORE, copy_setup_token, load_bundle, save_bundle


def main():
    parser = argparse.ArgumentParser(description="Generate private deployment values in Windows DPAPI, never print them")
    parser.add_argument("--origin")
    parser.add_argument("--copy-setup-token", action="store_true")
    args = parser.parse_args()
    if args.copy_setup_token:
        copy_setup_token()
        print("Setup token copied to clipboard. Paste only into the site's HTTPS /admin/setup page.")
        return
    if STORE.exists():
        load_bundle()
        print("Existing encrypted secret bundle preserved; no values displayed or rotated.")
        return
    origin = (args.origin or "").rstrip("/")
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username:
        raise RuntimeError("An exact HTTPS origin is required")
    save_bundle({"APP_ENV": "production", "SECRET_KEY": secrets.token_urlsafe(48), "DATABASE_PATH": "/data/database.db", "WEBAUTHN_RP_ID": parsed.hostname, "WEBAUTHN_ORIGIN": origin, "ADMIN_SETUP_TOKEN": secrets.token_urlsafe(48), "ADMIN_SETUP_TOKEN_EXPIRES_AT": (datetime.now(UTC) + timedelta(hours=24)).isoformat(), "PROXY_MODE": "amvera"})
    # Confirm decryption succeeds without ever displaying values.
    loaded = load_bundle()
    assert len(loaded["SECRET_KEY"]) >= 43
    print("Encrypted DPAPI bundle generated and verified. 8 runtime values; no plaintext file created.")
    print("Initial setup token expires in 24 hours. Secret values are not printed.")


if __name__ == "__main__":
    main()
