from alembic import op

revision = "0002_audit_index"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_audit_created_at", "audit_log", ["created_at"])


def downgrade():
    raise RuntimeError("Automatic downgrade is disabled; use a reviewed restore procedure")
