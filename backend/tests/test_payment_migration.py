from pathlib import Path
from app.core.config import Settings
from app.db.database import Database
from sqlalchemy import inspect


def test_upgrade_previous_schema_makes_backup_and_keeps_settings(tmp_path):
    settings = Settings("test", "synthetic-migration-secret-" * 3, tmp_path / "database.db", "https://localhost", "localhost")
    db = Database(settings)
    db.migrate("0002_audit_index")
    with db.engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO site_settings (key,value,version) VALUES ('address','Existing address',7)")
    db.initialize()
    db.initialize()
    with db.engine.begin() as conn:
        assert conn.exec_driver_sql("SELECT value,version FROM site_settings WHERE key='address'").one() == ("Existing address", 7)
        assert "payment_attempts" in inspect(conn).get_table_names()
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM automation_settings").scalar_one() == 1
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
    assert list((tmp_path / "backups").glob("*.db"))
    db.close()
