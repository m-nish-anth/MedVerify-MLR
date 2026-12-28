"""Version 1 schema. Keep this snapshot stable for Alembic upgrades."""

import sqlalchemy as sa

metadata = sa.MetaData()


def col(name, kind=sa.String, *, null=False, key=False):
    return sa.Column(name, kind, nullable=null, primary_key=key)


def private(name, *columns):
    return sa.Table(name, metadata, col("tenant_id", key=True), *columns)


def ref(target, *columns):
    keys = ["tenant_id", *columns]
    return sa.ForeignKeyConstraint(
        keys,
        [f"{target}.{key}" for key in keys],
        ondelete="RESTRICT",
    )


# Global reference data is writable only by the migrator/curator seed process.
source = sa.Table(
    "source_version",
    metadata,
    col("source_id", key=True),
    col("setid"),
    col("version", sa.Integer),
    col("spl_id"),
    col("raw_hash"),
    col("manifest", sa.JSON),
    col("state"),
    sa.UniqueConstraint("setid", "version"),
)
source_block = sa.Table(
    "source_block",
    metadata,
    col("source_id", key=True),
    col("id", key=True),
    col("section"),
    col("heading"),
    col("kind"),
    col("path"),
    col("position", sa.Integer),
    col("text", sa.Text),
    col("hash"),
    col("qualifiers", sa.JSON),
    sa.ForeignKeyConstraint(["source_id"], ["source_version.source_id"]),
)
quarantine = sa.Table(
    "source_quarantine",
    metadata,
    col("setid", key=True),
    col("version", sa.Integer, key=True),
    col("raw_hash", key=True),
    col("created_at"),
)

scope = private(
    "source_scope",
    col("product", key=True),
    col("market", key=True),
    col("language", key=True),
    col("audience", key=True),
    col("purpose", key=True),
    col("policy"),
    col("source_id"),
    col("valid_from"),
    col("valid_to", null=True),
    col("generation", sa.Integer),
    sa.ForeignKeyConstraint(["source_id"], ["source_version.source_id"]),
)
document = private(
    "document",
    col("document_id", key=True),
    col("author"),
    col("revision", sa.Integer),
    col("product"),
    col("market"),
    col("language"),
    col("audience"),
    col("purpose"),
    col("created_at"),
)
revision = private(
    "revision",
    col("document_id", key=True),
    col("revision", sa.Integer, key=True),
    col("parent", sa.Integer, null=True),
    col("blocks", sa.JSON),
    col("etag"),
    col("created_at"),
    ref("document", "document_id"),
    sa.ForeignKeyConstraint(
        ["tenant_id", "document_id", "parent"],
        ["revision.tenant_id", "revision.document_id", "revision.revision"],
    ),
)
dependency = private(
    "dependency",
    col("document_id", key=True),
    col("revision", sa.Integer, key=True),
    col("block_id", key=True),
    col("requires", key=True),
    ref("revision", "document_id", "revision"),
)
run = private(
    "run",
    col("run_id", key=True),
    col("trace_id"),
    col("document_id"),
    col("revision", sa.Integer),
    col("product"),
    col("kind"),
    col("blocks", sa.JSON),
    col("source", sa.JSON, null=True),
    col("source_id", null=True),
    col("request_digest"),
    col("execution"),
    col("disposition", null=True),
    col("result", sa.JSON),
    col("created_at"),
    col("finished_at", null=True),
    col("stale", sa.Boolean),
    ref("revision", "document_id", "revision"),
    sa.ForeignKeyConstraint(["source_id"], ["source_version.source_id"]),
)
atom = private(
    "atom",
    col("run_id", key=True),
    col("atom_id", key=True),
    col("payload", sa.JSON),
    ref("run", "run_id"),
)
evidence = private(
    "evidence",
    col("evidence_id", key=True),
    col("run_id"),
    col("source_id"),
    col("block_id"),
    col("start", sa.Integer),
    col("end", sa.Integer),
    col("quote_hash"),
    col("payload", sa.JSON),
    ref("run", "run_id"),
    sa.CheckConstraint('"start" >= 0 AND "end" > "start"'),
    sa.ForeignKeyConstraint(["source_id", "block_id"], ["source_block.source_id", "source_block.id"]),
)
review = private(
    "review",
    col("review_id", key=True),
    col("run_id"),
    col("status"),
    col("assignee", null=True),
    col("lease_until", null=True),
    col("version", sa.Integer),
    col("decision", null=True),
    col("reason", sa.Text, null=True),
    col("created_at"),
    col("decided_at", null=True),
    col("event_id", null=True),
    ref("run", "run_id"),
    sa.UniqueConstraint("tenant_id", "run_id"),
)
patch = private(
    "patch",
    col("patch_id", key=True),
    col("run_id"),
    col("document_id"),
    col("revision", sa.Integer),
    col("actor"),
    col("preview", sa.JSON),
    col("digest"),
    col("applied_at", null=True),
    ref("run", "run_id"),
    ref("revision", "document_id", "revision"),
)
head = private("audit_head", col("stream", key=True), col("seq", sa.Integer), col("digest"))
event = private(
    "event",
    col("stream", key=True),
    col("seq", sa.Integer, key=True),
    col("event_id"),
    col("payload", sa.JSON),
    col("digest"),
    ref("audit_head", "stream"),
    sa.UniqueConstraint("tenant_id", "event_id"),
)
job = private(
    "job",
    col("run_id", key=True),
    col("lease_id", null=True),
    col("lease_until", null=True),
    col("attempts", sa.Integer),
    col("status"),
    col("created_at"),
    col("last_error", null=True),
    ref("run", "run_id"),
)
outbox = private(
    "outbox",
    col("outbox_id", key=True),
    col("topic"),
    col("aggregate_id"),
    col("created_at"),
    col("delivered_at", null=True),
    sa.UniqueConstraint("tenant_id", "topic", "aggregate_id"),
)
receipt = private(
    "request_key",
    col("actor", key=True),
    col("route", key=True),
    col("request_key", key=True),
    col("request_digest"),
    col("response", sa.JSON),
    col("created_at"),
)
restricted = private("restricted_case", col("case_id", key=True), col("reference"), col("created_at"))

sa.Index("ix_review_queue", review.c.tenant_id, review.c.status, review.c.created_at)
sa.Index("ix_job_queue", job.c.tenant_id, job.c.status, job.c.created_at)
sa.Index("ix_run_reverse", run.c.tenant_id, run.c.source_id)
sa.Index("ix_run_document", run.c.tenant_id, run.c.document_id, run.c.revision)
sa.Index(
    "ix_dependency_reverse",
    dependency.c.tenant_id,
    dependency.c.document_id,
    dependency.c.revision,
    dependency.c.requires,
)


def include_chunk():
    if "chunk" not in metadata.tables:
        from engine.search import chunk_table

        chunk_table(metadata)


def create_schema(conn):
    include_chunk()
    postgres = conn.dialect.name == "postgresql"
    if postgres:
        conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
    metadata.create_all(conn)
    if not postgres:
        return
    has_role = conn.scalar(sa.text("SELECT EXISTS(SELECT FROM pg_roles WHERE rolname='medverify_app')"))
    mutable = {scope, document, run, review, patch, head, job, outbox}
    for table in metadata.sorted_tables:
        # Identifiers here are from this fixed schema, never input strings.
        name = conn.dialect.identifier_preparer.quote(table.name)
        permissions = "SELECT"
        if "tenant_id" in table.c:
            permissions += ", INSERT"
            if table in mutable:
                permissions += ", UPDATE"
            conn.exec_driver_sql(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY")
            conn.exec_driver_sql(f"ALTER TABLE {name} FORCE ROW LEVEL SECURITY")
            predicate = "tenant_id = nullif(current_setting('medverify.tenant', true), '')"
            conn.exec_driver_sql(
                f"CREATE POLICY tenant_boundary ON {name} USING ({predicate}) WITH CHECK ({predicate})"
            )
        if has_role:
            conn.exec_driver_sql(f"REVOKE ALL ON {name} FROM medverify_app")
            conn.exec_driver_sql(f"GRANT {permissions} ON {name} TO medverify_app")
    if has_role:
        conn.exec_driver_sql("GRANT SELECT ON alembic_version TO medverify_app")
