import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from sqlalchemy import select
from app.models import schema as m
from app.schemas import AutomationInput, AutomationCommand
from app.services.automation import claim, execute, change_settings
from app.services.provider_http import ProviderError
from test_passkeys import env


class Generator:
    def generate(self, offers):
        return json.dumps({"items": [{"code": o["code"], "description": "Сладкая пауза"} for o in offers]}), 42


def enable(db, **values):
    with db.engine.begin() as conn:
        conn.execute(m.automation_settings.update().values(enabled=True, next_run_at=0, **values))


def test_two_workers_claim_once_and_preserve_prices(env):
    db = env[1].state.database
    enable(db)
    with db.engine.begin() as conn:
        before = conn.execute(select(m.offers)).all()
    with ThreadPoolExecutor(2) as pool:
        jobs = list(pool.map(lambda _: claim(db), range(2)))
    assert sum(job is not None for job in jobs) == 1
    execute(db, Generator(), next(job for job in jobs if job))
    with db.engine.begin() as conn:
        assert conn.execute(select(m.offers)).all() == before
        assert len(conn.execute(select(m.assortment)).all()) == 3


def test_stop_discards_inflight_result_and_accounts_usage(env):
    db = env[1].state.database
    enable(db, gigachat_enabled=True)
    job = claim(db)
    change_settings(db, AutomationCommand(version=1), stop=True)
    execute(db, Generator(), job)
    with db.engine.begin() as conn:
        assert not conn.execute(select(m.assortment)).all()
        run = conn.execute(select(m.automation_runs)).mappings().one()
        assert run["status"] == "discarded"
        assert conn.execute(select(m.automation_usage.c.tokens)).scalar_one() == 42


@pytest.mark.parametrize("text", ['{"items":[{"code":"unknown","description":"hi"}]}', '{"items":[]}', '<script>alert(1)</script>', '{}'])
def test_bad_generation_preserves_assortment(env, text):
    db = env[1].state.database
    enable(db)
    execute(db, Generator(), claim(db))
    with db.engine.begin() as conn:
        before = conn.execute(select(m.assortment)).all()
        conn.execute(m.automation_settings.update().values(gigachat_enabled=True, next_run_at=0))
    class Bad:
        def generate(self, offers): return text, 11
    execute(db, Bad(), claim(db))
    with db.engine.begin() as conn:
        assert conn.execute(select(m.assortment)).all() == before


def test_daily_limit_and_missed_intervals(env):
    db = env[1].state.database
    enable(db, gigachat_enabled=True, daily_limit=1)
    job = claim(db)
    execute(db, Generator(), job)
    assert claim(db, manual=True) is None
    with db.engine.begin() as conn:
        assert conn.execute(select(m.automation_usage.c.requests)).scalar_one() == 1


def test_expired_result_cannot_overwrite_new_run(env):
    db = env[1].state.database
    enable(db)
    old = claim(db)
    with db.engine.begin() as conn:
        conn.execute(m.automation_settings.update().values(lease_until=0, next_run_at=0))
    new = claim(db)
    execute(db, Generator(), old)
    with db.engine.begin() as conn:
        assert not conn.execute(select(m.assortment)).all()
    execute(db, Generator(), new)
    assert claim(db) is None


def test_admin_automation_access_control(env):
    c = env[0]
    for path in ("/automation", "/records/payment_attempts"):
        assert c.get("/api/v1/admin" + path).status_code == 401

def test_rotation_changes_order_and_settings_survive_reopen(env):
    from app.db.database import Database
    db = env[1].state.database
    enable(db)
    execute(db, Generator(), claim(db))
    with db.engine.begin() as conn:
        before = list(conn.execute(select(m.assortment.c.code).order_by(m.assortment.c.position)).scalars())
    execute(db, Generator(), claim(db, manual=True))
    reopened = Database(db.settings)
    reopened.initialize()
    with reopened.engine.begin() as conn:
        after = list(conn.execute(select(m.assortment.c.code).order_by(m.assortment.c.position)).scalars())
        assert before != after
        assert conn.execute(select(m.automation_settings.c.enabled)).scalar_one()
    reopened.close()

def test_html_rejected_even_with_valid_existing_codes(env):
    db = env[1].state.database
    enable(db, gigachat_enabled=True)
    job = claim(db)
    class Html:
        def generate(self, offers):
            return json.dumps({"items": [{"code": o["code"], "description": "<img src=x onerror=alert(1)>"} for o in offers]}), 12
    execute(db, Html(), job)
    with db.engine.begin() as conn:
        assert not conn.execute(select(m.assortment)).all()
        assert conn.execute(select(m.automation_runs.c.status)).scalar_one() == "failed"
