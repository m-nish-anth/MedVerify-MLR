"""Tenant-bound storage and transaction helpers."""

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import RLock
from uuid import uuid4

import rfc8785
import sqlalchemy as sa
from sqlalchemy.pool import StaticPool


@dataclass(frozen=True)
class Actor:
    tenant: str = "demo"
    user: str = "author"
    role: str = "author"


class Fault(Exception):
    def __init__(self, status: int, detail: str):
        self.status, self.detail = status, detail
        super().__init__(detail)


def require(condition, status: int = 422, message: str = "Invalid request") -> None:
    if not condition:
        raise Fault(status, message)


def uid() -> str:
    return str(uuid4())


def clock(seconds: int = 0) -> str:
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(timespec="microseconds")


def digest(value) -> str:
    return sha256(rfc8785.dumps(value)).hexdigest()


def body_hash(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def make_engine(url: str) -> sa.Engine:
    options: dict = {"pool_pre_ping": True, "hide_parameters": True}
    sqlite = url.startswith("sqlite")
    if sqlite:
        options.update(connect_args={"check_same_thread": False, "timeout": 15})
        if sa.engine.make_url(url).database in (None, "", ":memory:"):
            options.update(poolclass=StaticPool)
    else:
        options.update(pool_size=4, max_overflow=2)
    db = sa.create_engine(url, **options)
    if sqlite:

        @sa.event.listens_for(db, "connect")
        def configure(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=15000")

    return db


class Tx:
    def __init__(self, connection: sa.Connection, tenant: str):
        self.conn = connection
        self.tenant = tenant

    def filters(self, table, **keys):
        return sa.and_(table.c.tenant_id == self.tenant, *(table.c[k] == v for k, v in keys.items()))

    def query(self, table, **keys):
        return sa.select(table).where(self.filters(table, **keys))

    def get(self, table, *, locked=False, optional=False, **keys) -> dict:
        stmt = self.query(table, **keys)
        if locked:
            stmt = stmt.with_for_update()
        row = self.conn.execute(stmt).mappings().one_or_none()
        if row is None:
            if optional:
                return {}
            raise Fault(404, "Resource not found")
        return dict(row)

    def add(self, table, **values):
        self.conn.execute(table.insert().values(tenant_id=self.tenant, **values))

    def update(self, table, values, **keys):
        result = self.conn.execute(table.update().where(self.filters(table, **keys)).values(**values))
        require(result.rowcount == 1, 409, "Concurrent modification")


class Database:
    def __init__(self, url: str):
        self.engine = make_engine(url)
        self._memory_lock = RLock() if isinstance(self.engine.pool, StaticPool) else nullcontext()

    def audit_access(self) -> bool:
        """Check the effective PostgreSQL login, including inherited privileges."""
        from .schema_v1 import metadata

        if self.engine.dialect.name != "postgresql":
            return False  # SQLite isolation is application-only.
        private = [t.name for t in metadata.tables.values() if "tenant_id" in t.c]
        with self.engine.connect() as conn:
            return bool(
                conn.scalar(
                    sa.text("""
                SELECT current_user = 'medverify_app'
                   AND NOT rolsuper AND NOT rolbypassrls
                   AND NOT has_schema_privilege('public', 'CREATE')
                   AND (SELECT count(*) FROM pg_class
                        WHERE relnamespace = 'public'::regnamespace
                          AND relname = ANY(:tables) AND NOT pg_has_role(relowner, 'MEMBER')
                          AND relforcerowsecurity AND row_security_active(oid)
                          AND NOT has_table_privilege(oid, 'DELETE, TRUNCATE')) = :expected
                   AND NOT EXISTS (
                       SELECT FROM unnest(ARRAY['source_version','source_block','chunk',
                                                'source_quarantine']) AS t
                       WHERE has_table_privilege(t, 'INSERT, UPDATE, DELETE, TRUNCATE'))
                   AND NOT has_any_column_privilege('public.event', 'UPDATE')
                   AND NOT has_any_column_privilege('public.revision', 'UPDATE')
                FROM pg_roles r WHERE rolname = current_user
            """),
                    {"tables": private, "expected": len(private)},
                )
            )

    @contextmanager
    def transaction(self, tenant: str, *, write=False, engine=None) -> Iterator[Tx]:
        require(tenant and len(tenant) <= 128, 403, "Missing tenant")
        engine = engine or self.engine
        # The lock protects a shared in-memory SQLite connection only. File DBs use BEGIN IMMEDIATE.
        with self._memory_lock, engine.begin() as conn:
            if conn.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
            else:
                if not write:
                    conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                conn.execute(
                    sa.text("SELECT set_config('medverify.tenant', :tenant, true)"), {"tenant": tenant}
                )
                if write:
                    # The prototype serializes small mutation transactions per tenant. Analysis runs outside.
                    conn.execute(
                        sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:tenant, 0))"),
                        {"tenant": tenant},
                    )
            yield Tx(conn, tenant)
