import base64
import hmac
import json
import secrets
import time
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from webauthn import generate_authentication_options, generate_registration_options, options_to_json, verify_authentication_response, verify_registration_response
from webauthn.helpers.structs import AuthenticatorAttachment, AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, ResidentKeyRequirement, UserVerificationRequirement

from app.db.database import keyed_hash
from app.models import schema as m
from app.security.sessions import audit, issue_session, reject, require_fresh_grant


def decode_id(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        reject(400, "INVALID_CREDENTIAL")
    try:
        return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (ValueError, TypeError):
        reject(400, "INVALID_CREDENTIAL")


def setup_open(database):
    with database.engine.begin() as connection:
        state = connection.execute(select(m.bootstrap).where(m.bootstrap.c.id == 1)).mappings().one()
        owner_exists = connection.execute(select(m.admins.c.id)).first() is not None
        return not state["completed"] and not owner_exists and bool(state["token_hash"]) and state["expires_at"] > time.time()


def registration_options(database, session, *, token=None, label="Passkey", backup=False):
    settings = database.settings
    now = int(time.time())
    with database.engine.begin() as connection:
        state = connection.execute(select(m.bootstrap).where(m.bootstrap.c.id == 1)).mappings().one()
        if backup:
            require_fresh_grant(connection, session)
            owner = connection.execute(select(m.admins).where(m.admins.c.id == session["admin_id"])).mappings().one()
            user_handle, admin_id = owner["user_handle"], owner["id"]
            proof = None
            purpose = "backup"
        else:
            owner_exists = connection.execute(select(m.admins.c.id)).first() is not None
            proof = keyed_hash(settings, "setup", token or "")
            if state["completed"] or owner_exists or state["expires_at"] <= now or not state["token_hash"] or not hmac.compare_digest(proof, state["token_hash"]):
                reject(403, "SETUP_UNAVAILABLE")
            user_handle, admin_id, purpose = state["user_handle"], None, "setup"
        existing = connection.execute(select(m.passkeys.c.credential_id).where(m.passkeys.c.admin_id == admin_id, m.passkeys.c.revoked.is_(False))).scalars().all() if admin_id else []
        if len(existing) >= 10:
            reject(409, "PASSKEY_LIMIT")
        challenge_id, challenge = str(uuid4()), secrets.token_bytes(32)
        connection.execute(m.challenges.insert().values(id=challenge_id, session_hash=session["token_hash"], admin_id=admin_id, purpose=purpose, challenge=challenge, user_handle=user_handle, bootstrap_proof=proof, label=label, expires_at=now + 120, used=False))
        options = generate_registration_options(rp_id=settings.rp_id, rp_name="Супер пышки · mark-1", user_name="owner", user_id=user_handle, user_display_name="Владелец сайта", challenge=challenge, timeout=120000,
            authenticator_selection=AuthenticatorSelectionCriteria(authenticator_attachment=None if backup else AuthenticatorAttachment.PLATFORM, resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED),
            exclude_credentials=[PublicKeyCredentialDescriptor(id=credential_id) for credential_id in existing])
    return {"challenge_id": challenge_id, "publicKey": json.loads(options_to_json(options))}


def consume_challenge(database, session, challenge_id, allowed):
    with database.engine.begin() as connection:
        challenge = connection.execute(select(m.challenges).where(m.challenges.c.id == challenge_id, m.challenges.c.session_hash == session["token_hash"])).mappings().first()
        if not challenge or challenge["used"] or challenge["expires_at"] <= time.time() or challenge["purpose"] not in allowed:
            reject(400, "INVALID_CHALLENGE")
        result = connection.execute(m.challenges.update().where(m.challenges.c.id == challenge_id, m.challenges.c.used.is_(False)).values(used=True))
        if result.rowcount != 1:
            reject(400, "INVALID_CHALLENGE")
        return dict(challenge)


def registration_verify(database, session, challenge_id, credential, response):
    challenge = consume_challenge(database, session, challenge_id, {"setup", "backup"})
    settings = database.settings
    try:
        result = verify_registration_response(credential=credential, expected_challenge=challenge["challenge"], expected_rp_id=settings.rp_id, expected_origin=settings.origin, require_user_verification=True)
    except Exception:
        with database.engine.begin() as connection:
            audit(connection, "passkey.registration_rejected")
        reject(400, "INVALID_CREDENTIAL")
    now = int(time.time())
    try:
        with database.engine.begin() as connection:
            if challenge["purpose"] == "setup":
                state = connection.execute(select(m.bootstrap).where(m.bootstrap.c.id == 1)).mappings().one()
                if state["completed"] or state["expires_at"] <= now or not state["token_hash"] or not hmac.compare_digest(state["token_hash"], challenge["bootstrap_proof"]):
                    reject(403, "SETUP_UNAVAILABLE")
                if connection.execute(select(m.admins.c.id)).first():
                    reject(403, "SETUP_UNAVAILABLE")
                admin_id = str(uuid4())
                connection.execute(m.admins.insert().values(id=admin_id, user_handle=challenge["user_handle"], name="Владелец", role="owner", active=True, created_at=now))
                connection.execute(m.bootstrap.update().where(m.bootstrap.c.id == 1).values(completed=True, token_hash=None, expires_at=0, completed_at=now))
            else:
                admin_id = session["admin_id"]
                if challenge["admin_id"] != admin_id:
                    reject()
                owner = connection.execute(select(m.admins).where(m.admins.c.id == admin_id)).mappings().one()
                if not owner["active"] or owner["role"] != "owner":
                    reject()
            count = connection.execute(select(func.count()).select_from(m.passkeys).where(m.passkeys.c.admin_id == admin_id, m.passkeys.c.revoked.is_(False))).scalar_one()
            if count >= 10:
                reject(409, "PASSKEY_LIMIT")
            connection.execute(m.passkeys.insert().values(id=str(uuid4()), admin_id=admin_id, credential_id=result.credential_id, public_key=result.credential_public_key, sign_count=result.sign_count, device_type=result.credential_device_type.value, backed_up=result.credential_backed_up, label=challenge["label"], revoked=False, created_at=now, last_used_at=None))
            audit(connection, "owner.setup_completed" if challenge["purpose"] == "setup" else "passkey.added", admin_id)
            if challenge["purpose"] == "setup":
                issue_session(connection, settings, response, admin_id)
    except IntegrityError:
        reject(409, "CREDENTIAL_ALREADY_REGISTERED")
    return {"ok": True}


def authentication_options(database, session, reauthenticate=False):
    now = int(time.time())
    with database.engine.begin() as connection:
        query = select(m.passkeys).join(m.admins).where(m.passkeys.c.revoked.is_(False), m.admins.c.active.is_(True), m.admins.c.role == "owner")
        if reauthenticate:
            query = query.where(m.passkeys.c.admin_id == session["admin_id"])
        credentials = connection.execute(query).mappings().all()
        if not credentials:
            reject(403, "AUTHENTICATION_UNAVAILABLE")
        challenge_id, challenge = str(uuid4()), secrets.token_bytes(32)
        connection.execute(m.challenges.insert().values(id=challenge_id, session_hash=session["token_hash"], admin_id=session["admin_id"] if reauthenticate else None, purpose="reauth" if reauthenticate else "login", challenge=challenge, user_handle=None, bootstrap_proof=None, label="", expires_at=now + 120, used=False))
        options = generate_authentication_options(rp_id=database.settings.rp_id, challenge=challenge, timeout=120000, allow_credentials=[PublicKeyCredentialDescriptor(id=row["credential_id"]) for row in credentials], user_verification=UserVerificationRequirement.REQUIRED)
    return {"challenge_id": challenge_id, "publicKey": json.loads(options_to_json(options))}


def authentication_verify(database, session, challenge_id, credential, response):
    challenge = consume_challenge(database, session, challenge_id, {"login", "reauth"})
    credential_id = decode_id(credential.get("id"))
    with database.engine.begin() as connection:
        stored = connection.execute(select(m.passkeys).where(m.passkeys.c.credential_id == credential_id, m.passkeys.c.revoked.is_(False))).mappings().first()
        owner = connection.execute(select(m.admins).where(m.admins.c.id == stored["admin_id"])).mappings().first() if stored else None
    if not stored or not owner or not owner["active"] or owner["role"] != "owner" or (challenge["purpose"] == "reauth" and challenge["admin_id"] != owner["id"]):
        reject(400, "INVALID_CREDENTIAL")
    user_handle = credential.get("response", {}).get("userHandle")
    if user_handle and not hmac.compare_digest(decode_id(user_handle), owner["user_handle"]):
        reject(400, "INVALID_CREDENTIAL")
    try:
        # Synced/backup-eligible passkeys may have a zero or non-monotonic counter.
        synced = stored["device_type"] == "multi_device"
        result = verify_authentication_response(credential=credential, expected_challenge=challenge["challenge"], expected_rp_id=database.settings.rp_id, expected_origin=database.settings.origin, credential_public_key=stored["public_key"], credential_current_sign_count=0 if synced else stored["sign_count"], require_user_verification=True)
        if result.credential_device_type.value != stored["device_type"]:
            raise ValueError("Backup-eligibility changed")
    except Exception:
        with database.engine.begin() as connection:
            audit(connection, "passkey.authentication_rejected", owner["id"])
        reject(400, "INVALID_CREDENTIAL")
    with database.engine.begin() as connection:
        current = connection.execute(select(m.passkeys).where(m.passkeys.c.id == stored["id"])).mappings().one()
        active_owner = connection.execute(select(m.admins).where(m.admins.c.id == owner["id"])).mappings().one()
        if current["revoked"] or not active_owner["active"] or active_owner["role"] != "owner":
            reject()
        if not synced and (result.new_sign_count or current["sign_count"]) and result.new_sign_count <= current["sign_count"]:
            reject(400, "INVALID_CREDENTIAL")
        connection.execute(m.passkeys.update().where(m.passkeys.c.id == stored["id"]).values(sign_count=max(result.new_sign_count, current["sign_count"]), backed_up=result.credential_backed_up, last_used_at=int(time.time())))
        if challenge["purpose"] == "reauth":
            connection.execute(m.sessions.update().where(m.sessions.c.token_hash == session["token_hash"]).values(reauth_until=int(time.time()) + 120))
        else:
            issue_session(connection, database.settings, response, owner["id"])
        audit(connection, "admin.reauthenticated" if challenge["purpose"] == "reauth" else "admin.login", owner["id"])
    return {"ok": True}
