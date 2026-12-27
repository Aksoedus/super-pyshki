from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, Integer, LargeBinary, MetaData, String, Table, Text, UniqueConstraint

metadata = MetaData()

users = Table("users", metadata,
    Column("id", String(36), primary_key=True), Column("name", String(80), nullable=False),
    Column("email", String(254), nullable=False), Column("created_at", Integer, nullable=False))

admins = Table("admin_users", metadata,
    Column("id", String(36), primary_key=True), Column("user_handle", LargeBinary, nullable=False, unique=True),
    Column("name", String(80), nullable=False), Column("role", String(20), nullable=False),
    Column("active", Boolean, nullable=False), Column("created_at", Integer, nullable=False))

passkeys = Table("passkeys", metadata,
    Column("id", String(36), primary_key=True), Column("admin_id", ForeignKey("admin_users.id"), nullable=False),
    Column("credential_id", LargeBinary, nullable=False, unique=True), Column("public_key", LargeBinary, nullable=False),
    Column("sign_count", Integer, nullable=False), Column("device_type", String(30), nullable=False),
    Column("backed_up", Boolean, nullable=False), Column("label", String(80), nullable=False),
    Column("revoked", Boolean, nullable=False), Column("created_at", Integer, nullable=False), Column("last_used_at", Integer))

sessions = Table("admin_sessions", metadata,
    Column("token_hash", String(64), primary_key=True), Column("id", String(36), nullable=False, unique=True),
    Column("admin_id", ForeignKey("admin_users.id")), Column("user_id", ForeignKey("users.id")),
    Column("kind", String(20), nullable=False), Column("created_at", Integer, nullable=False),
    Column("last_seen_at", Integer, nullable=False), Column("expires_at", Integer, nullable=False),
    Column("revoked", Boolean, nullable=False), Column("reauth_until", Integer, nullable=False))

bootstrap = Table("bootstrap_state", metadata,
    Column("id", Integer, primary_key=True), Column("completed", Boolean, nullable=False),
    Column("token_hash", String(64)), Column("expires_at", Integer, nullable=False),
    Column("user_handle", LargeBinary, nullable=False), Column("completed_at", Integer))

challenges = Table("webauthn_challenges", metadata,
    Column("id", String(36), primary_key=True), Column("session_hash", ForeignKey("admin_sessions.token_hash"), nullable=False),
    Column("admin_id", ForeignKey("admin_users.id")), Column("purpose", String(20), nullable=False),
    Column("challenge", LargeBinary, nullable=False), Column("user_handle", LargeBinary),
    Column("bootstrap_proof", String(64)), Column("label", String(80), nullable=False),
    Column("expires_at", Integer, nullable=False), Column("used", Boolean, nullable=False))

offers = Table("offer_variants", metadata,
    Column("code", String(32), primary_key=True), Column("name", String(80), nullable=False),
    Column("price_minor", Integer, nullable=False), Column("version", Integer, nullable=False), Column("active", Boolean, nullable=False),
    CheckConstraint("price_minor > 0 AND price_minor <= 1000000"))

leads = Table("leads", metadata,
    Column("id", String(36), primary_key=True), Column("user_id", ForeignKey("users.id"), nullable=False),
    Column("name", String(80), nullable=False), Column("email", String(254), nullable=False),
    Column("message", Text, nullable=False), Column("status", String(20), nullable=False), Column("created_at", Integer, nullable=False))

orders = Table("orders", metadata,
    Column("id", String(36), primary_key=True), Column("owner_hash", ForeignKey("admin_sessions.token_hash"), nullable=False),
    Column("user_id", ForeignKey("users.id"), nullable=False), Column("amount_minor", Integer, nullable=False),
    Column("currency", String(3), nullable=False), Column("status", String(30), nullable=False),
    Column("payment_status", String(30), nullable=False), Column("created_at", Integer, nullable=False),
    CheckConstraint("amount_minor > 0"))

items = Table("order_items", metadata,
    Column("id", String(36), primary_key=True), Column("order_id", ForeignKey("orders.id"), nullable=False),
    Column("offer_code", ForeignKey("offer_variants.code"), nullable=False), Column("name_snapshot", String(80), nullable=False),
    Column("unit_price_minor", Integer, nullable=False), Column("quantity", Integer, nullable=False), Column("line_total_minor", Integer, nullable=False),
    UniqueConstraint("order_id", "offer_code"), CheckConstraint("quantity > 0 AND quantity <= 100"),
    CheckConstraint("unit_price_minor > 0 AND line_total_minor = unit_price_minor * quantity"))

payments = Table("payments", metadata,
    Column("id", String(36), primary_key=True), Column("order_id", ForeignKey("orders.id"), nullable=False, unique=True),
    Column("provider", String(30), nullable=False), Column("status", String(30), nullable=False),
    Column("amount_minor", Integer, nullable=False), Column("currency", String(3), nullable=False),
    Column("provider_event_id", String(255), unique=True), Column("created_at", Integer, nullable=False))

settings_table = Table("site_settings", metadata,
    Column("key", String(50), primary_key=True), Column("value", Text, nullable=False), Column("version", Integer, nullable=False))

audit = Table("audit_log", metadata,
    Column("id", String(36), primary_key=True), Column("admin_id", ForeignKey("admin_users.id")),
    Column("event", String(80), nullable=False), Column("target", String(80), nullable=False), Column("created_at", Integer, nullable=False))

idempotency = Table("idempotency_keys", metadata,
    Column("owner_hash", ForeignKey("admin_sessions.token_hash"), primary_key=True), Column("key_hash", String(64), primary_key=True),
    Column("request_hash", String(64), nullable=False), Column("order_id", ForeignKey("orders.id"), nullable=False), Column("created_at", Integer, nullable=False))

limits = Table("rate_limits", metadata,
    Column("key", String(64), primary_key=True), Column("count", Integer, nullable=False), Column("window_start", Integer, nullable=False))

backups = Table("database_backups", metadata,
    Column("id", String(36), primary_key=True), Column("filename", String(100), nullable=False),
    Column("created_at", Integer, nullable=False), Column("size", Integer, nullable=False))

payment_attempts = Table("payment_attempts", metadata,
    Column("id", String(36), primary_key=True),
    Column("order_id", ForeignKey("orders.id"), nullable=False, unique=True),
    Column("provider_id", String(100), unique=True),
    Column("status", String(30), nullable=False),
    Column("confirmation_url", Text),
    Column("created_at", Integer, nullable=False),
    Column("checked_at", Integer, nullable=False),
    Column("lease_until", Integer, nullable=False))

payment_events = Table("payment_events", metadata,
    Column("key", String(150), primary_key=True),
    Column("attempt_id", ForeignKey("payment_attempts.id"), nullable=False),
    Column("status", String(30), nullable=False),
    Column("created_at", Integer, nullable=False))

automation_settings = Table("automation_settings", metadata,
    Column("id", Integer, primary_key=True),
    Column("enabled", Boolean, nullable=False),
    Column("gigachat_enabled", Boolean, nullable=False),
    Column("interval_minutes", Integer, nullable=False),
    Column("daily_limit", Integer, nullable=False),
    Column("version", Integer, nullable=False),
    Column("next_run_at", Integer, nullable=False),
    Column("last_run_at", Integer),
    Column("active_run", String(36)),
    Column("lease_until", Integer, nullable=False))

automation_runs = Table("automation_runs", metadata,
    Column("id", String(36), primary_key=True),
    Column("status", String(30), nullable=False),
    Column("source", String(20), nullable=False),
    Column("version", Integer, nullable=False),
    Column("created_at", Integer, nullable=False),
    Column("finished_at", Integer),
    Column("tokens", Integer, nullable=False),
    Column("error", String(80)))

automation_usage = Table("automation_daily_usage", metadata,
    Column("day", String(10), primary_key=True),
    Column("requests", Integer, nullable=False),
    Column("tokens", Integer, nullable=False))

assortment = Table("assortment_entries", metadata,
    Column("code", ForeignKey("offer_variants.code"), primary_key=True),
    Column("description", String(240), nullable=False),
    Column("position", Integer, nullable=False))
