import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, select
from sqlalchemy.pool import NullPool

from app.models import schema as m

ROOT = Path(__file__).resolve().parents[3]
BACKEND = Path(__file__).resolve().parents[2]


def keyed_hash(settings, purpose, value):
    return hmac.new(settings.secret_key.encode(), (purpose + "|" + value).encode(), hashlib.sha256).hexdigest()


class Database:
    def __init__(self, settings):
        self.settings = settings
        self.path = settings.database_path
        self.engine = create_engine("sqlite:///" + str(self.path), connect_args={"check_same_thread": False, "timeout": 10}, poolclass=NullPool)

        @event.listens_for(self.engine, "connect")
        def prepare(connection, _):
            connection.isolation_level = None
            connection.execute("PRAGMA busy_timeout=10000")
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA synchronous=FULL")

        @event.listens_for(self.engine, "begin")
        def begin(connection):
            connection.exec_driver_sql("BEGIN IMMEDIATE")

    def backup(self):
        folder = self.path.parent / "backups"
        folder.mkdir(exist_ok=True)
        backup_id = str(uuid4())
        destination = folder / ("mark1-" + backup_id + ".db")
        # SQLite's online Backup API produces a consistent snapshot, including any journal state.
        with sqlite3.connect(self.path) as source, sqlite3.connect(destination) as target:
            source.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Backup integrity check failed")
        return backup_id, destination

    def migrate(self, revision="head"):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existed = self.path.exists() and self.path.stat().st_size > 0
        if existed:
            with self.engine.connect() as connection:
                tables = inspect(connection).get_table_names()
                if tables and "alembic_version" not in tables:
                    self.backup()
                    raise RuntimeError("Unversioned existing database: backup created; explicit migration review required")
                version = connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() if "alembic_version" in tables else None
            if version and version != "0003_payments_automation" and revision == "head":
                self.backup()
        with sqlite3.connect(self.path) as connection:
            mode = connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
            if mode.lower() != "delete":
                raise RuntimeError("DELETE journal mode required on this storage")
        config = Config()
        config.set_main_option("script_location", str(BACKEND / "migrations"))
        with self.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, revision)

    def initialize(self):
        self.migrate()
        content = json.loads((ROOT / "frontend/content/site.json").read_text(encoding="utf-8"))
        now = int(time.time())
        with self.engine.begin() as connection:
            for offer in content["offers"]:
                if not connection.execute(select(m.offers.c.code).where(m.offers.c.code == offer["code"])).first():
                    connection.execute(m.offers.insert().values(code=offer["code"], name=offer["name"], price_minor=offer["price_minor"], version=1, active=True))
            seed = {"address": content["address"], "email": content["email"], "hours": content["hours"], "demo_stat": "0"}
            for key, value in seed.items():
                if not connection.execute(select(m.settings_table.c.key).where(m.settings_table.c.key == key)).first():
                    connection.execute(m.settings_table.insert().values(key=key, value=value, version=1))
            row = connection.execute(select(m.bootstrap).where(m.bootstrap.c.id == 1)).mappings().first()
            admin_exists = connection.execute(select(m.admins.c.id)).first() is not None
            if row is None:
                connection.execute(m.bootstrap.insert().values(id=1, completed=admin_exists, token_hash=keyed_hash(self.settings, "setup", self.settings.setup_token) if self.settings.setup_token else None, expires_at=self.settings.setup_expires_at, user_handle=secrets.token_bytes(32), completed_at=now if admin_exists else None))
            elif not row["completed"] and not admin_exists and self.settings.setup_token:
                connection.execute(m.bootstrap.update().where(m.bootstrap.c.id == 1).values(token_hash=keyed_hash(self.settings, "setup", self.settings.setup_token), expires_at=self.settings.setup_expires_at))

    def close(self):
        self.engine.dispose()
