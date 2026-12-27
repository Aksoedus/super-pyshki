import json
import time
import threading
from datetime import datetime, timezone, timedelta
from uuid import uuid4

from sqlalchemy import select
from app.models import schema as m
from app.security.sessions import reject, require_fresh_grant, audit
from app.services.provider_http import ProviderError


def current(connection):
    return dict(connection.execute(select(m.automation_settings).where(m.automation_settings.c.id == 1)).mappings().one())


def change_settings(database, payload, stop=False, session=None):
    now = int(time.time())
    with database.engine.begin() as connection:
        settings = current(connection)
        if session:
            require_fresh_grant(connection, session)
            audit(connection, "automation.stopped" if stop else "automation.settings_changed", session["admin_id"])
        if settings["version"] != payload.version:
            reject(409, "VERSION_CONFLICT")
        values = payload.model_dump(exclude={"version"})
        if stop:
            values = {"enabled": False}
        connection.execute(m.automation_settings.update().where(m.automation_settings.c.id == 1).values(
            **values, version=settings["version"] + 1,
            next_run_at=now + values.get("interval_minutes", settings["interval_minutes"]) * 60))
    return {"ok": True}


def claim(database, manual=False, session=None, expected_version=None):
    now = int(time.time())
    day = datetime.now(timezone(timedelta(hours=3))).date().isoformat()
    with database.engine.begin() as connection:
        settings = current(connection)
        if session:
            require_fresh_grant(connection, session)
            if settings["version"] != expected_version:
                reject(409, "VERSION_CONFLICT")
            audit(connection, "automation.manual_run", session["admin_id"])
        if settings["active_run"] and settings["lease_until"] > now:
            return None
        if settings["active_run"]:
            connection.execute(m.automation_runs.update().where(m.automation_runs.c.id == settings["active_run"], m.automation_runs.c.status == "running").values(status="expired", finished_at=now))
        if not manual and (not settings["enabled"] or settings["next_run_at"] > now):
            return None
        run_id = str(uuid4())
        if settings["gigachat_enabled"]:
            usage = connection.execute(select(m.automation_usage).where(m.automation_usage.c.day == day)).mappings().first()
            if usage and usage["requests"] >= settings["daily_limit"]:
                connection.execute(m.automation_settings.update().values(next_run_at=now + settings["interval_minutes"] * 60))
                connection.execute(m.automation_runs.insert().values(id=run_id, status="limit", source="gigachat", version=settings["version"], created_at=now, finished_at=now, tokens=0, error="DAILY_LIMIT"))
                return None
            if usage:
                connection.execute(m.automation_usage.update().where(m.automation_usage.c.day == day).values(requests=usage["requests"] + 1))
            else:
                connection.execute(m.automation_usage.insert().values(day=day, requests=1, tokens=0))
        offers = [dict(row) for row in connection.execute(select(m.offers.c.code).where(m.offers.c.active.is_(True)).order_by(m.offers.c.code)).mappings()]
        previous = list(connection.execute(select(m.assortment.c.code).order_by(m.assortment.c.position)).scalars())
        allowed = {o["code"] for o in offers}
        rotation_codes = [c for c in previous if c in allowed]
        rotation_codes.extend(o["code"] for o in offers if o["code"] not in rotation_codes)
        connection.execute(m.automation_runs.insert().values(id=run_id, status="running", source="gigachat" if settings["gigachat_enabled"] else "rotation", version=settings["version"], created_at=now, tokens=0))
        # Two bounded external requests fit in this lease. Old results are fenced by active_run.
        connection.execute(m.automation_settings.update().where(m.automation_settings.c.id == 1).values(
            active_run=run_id, lease_until=now + 180, next_run_at=now + settings["interval_minutes"] * 60))
        return {"id": run_id, "settings": settings, "offers": offers, "day": day, "rotation_codes": rotation_codes}


def validate_items(text, allowed):
    data = json.loads(text)
    if type(data) is not dict or set(data) != {"items"} or type(data["items"]) is not list:
        raise ValueError("Invalid shape")
    items = data["items"]
    if not items or len(items) != len(allowed):
        raise ValueError("Invalid assortment")
    codes = set()
    for item in items:
        if type(item) is not dict or set(item) != {"code", "description"}:
            raise ValueError("Invalid fields")
        if item["code"] not in allowed or item["code"] in codes:
            raise ValueError("Invalid code")
        if type(item["description"]) is not str or not 1 <= len(item["description"]) <= 240 or any(c in item["description"] for c in "<>"):
            raise ValueError("Invalid text")
        codes.add(item["code"])
    return items


def _execute(database, client, job):
    tokens, items, error = 0, None, None
    try:
        if job["settings"]["gigachat_enabled"]:
            text, tokens = client.generate(job["offers"])
            items = validate_items(text, {o["code"] for o in job["offers"]})
        else:
            codes = job["rotation_codes"]
            if not codes:
                raise ValueError("Empty catalog")
            shift = 1
            items = [{"code": c, "description": ""} for c in codes[shift:] + codes[:shift]]
    except ProviderError:
        error = "GIGACHAT_UNAVAILABLE"
    except Exception:
        error = "INVALID_GENERATION"
    now = int(time.time())
    with database.engine.begin() as connection:
        settings = current(connection)
        valid_codes = set(connection.execute(select(m.offers.c.code).where(m.offers.c.active.is_(True))).scalars())
        valid = settings["active_run"] == job["id"] and settings["version"] == job["settings"]["version"] and settings["lease_until"] >= now
        if items and {i["code"] for i in items} != valid_codes:
            valid = False
        state = "failed" if error else "discarded"
        if valid and not error:
            connection.execute(m.assortment.delete())
            for position, item in enumerate(items):
                connection.execute(m.assortment.insert().values(**item, position=position))
            state = "applied"
        if tokens:
            usage = connection.execute(select(m.automation_usage).where(m.automation_usage.c.day == job["day"])).mappings().first()
            if usage:
                connection.execute(m.automation_usage.update().where(m.automation_usage.c.day == job["day"]).values(tokens=usage["tokens"] + tokens))
        connection.execute(m.automation_runs.update().where(m.automation_runs.c.id == job["id"]).values(status=state, tokens=tokens, error=error, finished_at=now))
        if settings["active_run"] == job["id"]:
            connection.execute(m.automation_settings.update().where(m.automation_settings.c.id == 1).values(active_run=None, lease_until=0, last_run_at=now))


def execute(database, client, job):
    with database.engine.begin() as connection:
        settings = current(connection)
        if settings["active_run"] != job["id"] or settings["lease_until"] < int(time.time()):
            connection.execute(m.automation_runs.update().where(m.automation_runs.c.id == job["id"]).values(status="discarded", finished_at=int(time.time())))
            return
    finished = threading.Event()

    def renew():
        while not finished.wait(30):
            try:
                with database.engine.begin() as connection:
                    connection.execute(m.automation_settings.update().where(
                        m.automation_settings.c.id == 1,
                        m.automation_settings.c.active_run == job["id"]).values(lease_until=int(time.time()) + 180))
            except Exception:
                # A subsequent renewal can recover after a transient database lock.
                continue

    heartbeat = threading.Thread(target=renew, name="mark1-generation-lease", daemon=True)
    heartbeat.start()
    try:
        _execute(database, client, job)
    finally:
        finished.set()
        heartbeat.join(timeout=12)
