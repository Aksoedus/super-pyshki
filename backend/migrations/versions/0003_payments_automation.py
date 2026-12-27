from alembic import op

revision = "0003_payments_automation"
down_revision = "0002_audit_index"
branch_labels = None
depends_on = None

# Frozen DDL, independent of subsequent model changes.
STATEMENTS = ('\nCREATE TABLE payment_attempts (\n\tid VARCHAR(36) NOT NULL, \n\torder_id VARCHAR(36) NOT NULL, \n\tprovider_id VARCHAR(100), \n\tstatus VARCHAR(30) NOT NULL, \n\tconfirmation_url TEXT, \n\tcreated_at INTEGER NOT NULL, \n\tchecked_at INTEGER NOT NULL, \n\tlease_until INTEGER NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (order_id), \n\tFOREIGN KEY(order_id) REFERENCES orders (id), \n\tUNIQUE (provider_id)\n)\n\n', '\nCREATE TABLE payment_events (\n\t"key" VARCHAR(150) NOT NULL, \n\tattempt_id VARCHAR(36) NOT NULL, \n\tstatus VARCHAR(30) NOT NULL, \n\tcreated_at INTEGER NOT NULL, \n\tPRIMARY KEY ("key"), \n\tFOREIGN KEY(attempt_id) REFERENCES payment_attempts (id)\n)\n\n', '\nCREATE TABLE automation_settings (\n\tid INTEGER NOT NULL, \n\tenabled BOOLEAN NOT NULL, \n\tgigachat_enabled BOOLEAN NOT NULL, \n\tinterval_minutes INTEGER NOT NULL, \n\tdaily_limit INTEGER NOT NULL, \n\tversion INTEGER NOT NULL, \n\tnext_run_at INTEGER NOT NULL, \n\tlast_run_at INTEGER, \n\tactive_run VARCHAR(36), \n\tlease_until INTEGER NOT NULL, \n\tPRIMARY KEY (id)\n)\n\n', '\nCREATE TABLE automation_runs (\n\tid VARCHAR(36) NOT NULL, \n\tstatus VARCHAR(30) NOT NULL, \n\tsource VARCHAR(20) NOT NULL, \n\tversion INTEGER NOT NULL, \n\tcreated_at INTEGER NOT NULL, \n\tfinished_at INTEGER, \n\ttokens INTEGER NOT NULL, \n\terror VARCHAR(80), \n\tPRIMARY KEY (id)\n)\n\n', '\nCREATE TABLE automation_daily_usage (\n\tday VARCHAR(10) NOT NULL, \n\trequests INTEGER NOT NULL, \n\ttokens INTEGER NOT NULL, \n\tPRIMARY KEY (day)\n)\n\n', '\nCREATE TABLE assortment_entries (\n\tcode VARCHAR(32) NOT NULL, \n\tdescription VARCHAR(240) NOT NULL, \n\tposition INTEGER NOT NULL, \n\tPRIMARY KEY (code), \n\tFOREIGN KEY(code) REFERENCES offer_variants (code)\n)\n\n')

def upgrade():
    for statement in STATEMENTS:
        op.execute(statement)
    op.execute("INSERT INTO automation_settings (id,enabled,gigachat_enabled,interval_minutes,daily_limit,version,next_run_at,last_run_at,active_run,lease_until) VALUES (1,0,0,15,96,1,0,NULL,NULL,0)")


def downgrade():
    raise RuntimeError("Use a reviewed restore procedure")
