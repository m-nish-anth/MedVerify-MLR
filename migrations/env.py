"""Migrations use a separate identity from the runtime service."""

import os
from pathlib import Path

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from review.schema_v1 import include_chunk, metadata

load_dotenv()
include_chunk()
url = (
    os.getenv("MIGRATION_DATABASE_URL")
    or os.getenv("DATABASE_URL")
    or context.config.get_main_option("sqlalchemy.url")
)
if not url:
    raise RuntimeError("Set MIGRATION_DATABASE_URL")
address = make_url(url)
if address.get_backend_name() == "sqlite" and address.database:
    Path(address.database).parent.mkdir(parents=True, exist_ok=True)

if context.is_offline_mode():
    raise RuntimeError("Use an online database for extension and role checks")

engine = create_engine(address, poolclass=NullPool)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
