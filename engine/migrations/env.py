"""Alembic environment. The database URL and metadata come from the engine package, so the same migrations run on
SQLite (laptop, tests) and Postgres (Render)."""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from engine import config as app_config
from engine.db import Base

config = context.config
target_metadata = Base.metadata


def run_offline() -> None:
    context.configure(url=app_config.DATABASE_URL, target_metadata=target_metadata, literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    connectable = config.attributes.get("connection")
    if connectable is not None:  # called from engine.db.init_db with an open connection
        context.configure(connection=connectable, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = app_config.DATABASE_URL
    eng = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with eng.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
