# Persistence and recovery

The trusted entry point is `review.service.Store`. Only the HTTP session or an authenticated service supplies an `Actor`. Every private table has a tenant key, including both ends of private foreign keys. Immutable public source versions, canonical blocks and the optional vector index are shared. A seed with a different hash for an existing version records a quarantine entry and stops. Simulated refresh advances a local generation and invalidates prior checks while retaining the real SPL version and bytes.

## Transaction boundary

A command checks the role before consulting a receipt keyed by tenant, actor, route and idempotency key. The JCS digest includes the role, body and If-Match. A conflicting retry fails. One transaction commits the mutation, event, audit head, outbox and receipt. PostgreSQL uses a transaction-scoped advisory lock per tenant for short writes and row locks for claims and confirmation. File SQLite uses BEGIN IMMEDIATE and foreign keys. Analysis executes after the worker commits the lease. A new lease fences out an expired worker, and duplicate completion reads the existing result. Decision resumption has a separate outbox topic. Event notifications remain available for an optional consumer.

Previews expire in 15 minutes. Confirmation locks the document before the patch, verifies the active generation, revision ETag, author, proposal digest and old body, then changes a single exact UTF-8 body. Each prior review remains bound to its original revision and becomes stale. New jobs cover the target and transitive dependents. A dangling dependency flags the entire draft. A missing real-world relationship with no recorded reference cannot be inferred reliably. Undo creates another revision. Review claims expire in ten minutes. Only a separate reviewer can check a supported promotional claim with valid persisted citations.

## PostgreSQL

Provision a non-superuser, non-owner login named `medverify_app` without BYPASSRLS **before** migration. Use a separate owner for `MIGRATION_DATABASE_URL` at migration and initial seed only. Keep the runtime on `DATABASE_URL` with the restricted login. Use the psycopg SQLAlchemy URL form `postgresql+psycopg://`. Run `uv run alembic upgrade head`. The initial migration enables vector and grants read-only access to global references. Runtime has no update/delete grant on events or revisions. Test a disposable instance with `TEST_POSTGRES_URL` set to the restricted runtime URL and `uv run pytest -m postgres`.

[PostgreSQL row policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) are forced on private tables. Each transaction binds its tenant with [transaction-local set_config](https://www.postgresql.org/docs/current/functions-admin.html). This limits accidental cross-tenant reads and pool leaks. An attacker with arbitrary SQL under the service identity could change the tenant parameter. Protect credentials and restrict direct database access. SQLite provides application-level isolation only.

## Independent checkpoint

From an environment with DATABASE_URL set, run the following with the destination on independently controlled storage. Choose a new file for each export.

```sh
uv run python -m review.verify --stream A20 --export /mnt/audit/a20-001.json
uv run python -m review.verify --stream A20 --compare /mnt/audit/a20-001.json
```

Replay checks the sequence, predecessor, stream, event ID, [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785) canonical payload, SHA-256 and head. A retained checkpoint also detects restoration below the trusted sequence. Local consistency alone cannot rule out privileged rewrites. Keep exports out of the application account's write control after transfer. On mismatch freeze writes, retain evidence, compare against a separate backup and investigate before resuming. The initial migration deliberately refuses to drop audit history.
