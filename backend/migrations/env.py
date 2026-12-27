from alembic import context

connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError("Use the application migration command with an explicit connection")
context.configure(connection=connection, transaction_per_migration=False)
with context.begin_transaction():
    context.run_migrations()
