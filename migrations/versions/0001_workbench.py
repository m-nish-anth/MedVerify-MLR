"""Create public corpus and tenant-owned workbench ledger."""

from alembic import op

from review.schema_v1 import create_schema

revision = "0001_workbench"
down_revision = None


def upgrade():
    create_schema(op.get_bind())


def downgrade():
    raise RuntimeError(
        "The initial schema contains audit history. Roll back the application image instead."
    )
