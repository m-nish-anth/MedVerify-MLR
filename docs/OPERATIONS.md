# PostgreSQL and container verification

Use a disposable database and synthetic fixtures. The bundled credentials are for the loopback Compose project only. The API and worker share the image built by the migration service. The migration owner seeds public sources. The restricted login runs checks. The worker stores LangGraph checkpoints in a separate database.

## Verify the ledger without changing it

On a freshly seeded local training database, choose unused destinations under .data. Preserve the first head outside the application for later comparison. The standalone check can run with the database offline.

```sh
uv run python -m app.cli verify-audit --export .data/head.json
uv run python -m app.cli verify-audit --compare .data/head.json --bundle .data/a20
uv run python -m app.cli verify-audit --check-bundle .data/a20 --compare .data/head.json
```

The CLI defaults to tenant demo and stream A20. It replays from genesis, checks links and sequence numbers, and compares the exported JSON, CSV and detached manifest.sha256. A modified history and a newly generated checksum can only be checked against an independently retained head up to that head's sequence. File checks cannot establish authorship. Anyone with local database access must be trusted. The training system has no validated e-signature workflow or external immutable audit custody and makes no 21 CFR Part 11 compliance claim.

## Repeat the recovery and backup drill

Use a fresh disposable training project and free loopback ports. In a POSIX shell with Docker Engine and Compose, run the following from the repository root.

```sh
export COMPOSE_PROJECT_NAME=medverify-rehearsal-$(date +%s)
mkdir -p tmp
docker compose build migrate
sh deploy/rehearse.sh "tmp/$COMPOSE_PROJECT_NAME"
sh deploy/restore.sh "tmp/$COMPOSE_PROJECT_NAME"
trivy image --scanners vuln --severity HIGH,CRITICAL --format json --output "tmp/$COMPOSE_PROJECT_NAME/scan.json" medverify:local
docker compose down
```

The script checks two upgrades, the migration revision, UID 10001, write retries and ledger continuity. It freezes writes and substitutes a broken API image with a known exit code. Recovery requires the original image ID, a read-only probe, a writable check and successful replay against the earlier ledger head. The initial schema refuses a destructive downgrade. Use an unused project name and evidence directory on each run. The script leaves volumes intact. The workflow runs Trivy on the assembled image and fails on high or critical findings with fixes. Review all findings, including those without a fix. See [checkpoint 4](CHECKPOINT4.md) and the [restore procedure](../deploy/RESTORE.md). Keep dumps and detailed logs private.

## Coordinated backup and recovery

Treat the application database and the worker checkpoint database as one recovery unit. The [paired rehearsal](../deploy/restore.sh) is limited to a disposable Compose project. Keep other clients and background writers disconnected throughout both dumps. A pair of sequential dumps has no shared transaction.

1. Stop admission, drain leased and queued jobs and pending resume messages, check the expected review threads and stop the worker. Investigate outstanding leases or missing interrupts. Refuse the snapshot if the drain fails.
2. Keep both dumps, source table digests, the A20 head, revision, image digest and the shared run identifier together. Store an independently protected copy of the manifest and trusted ledger head outside the application. A checksum next to a dump only detects accidental changes while that checksum remains trustworthy.
3. Require an intact pair from the same run. Restore both into fresh isolated targets using compatible roles. Check table digests, review and thread identities, ownership and ledger replay before considering a switch. An ahead-of-time graph can imply a decision absent from SQL. An older graph may lose an interrupt or resume. Fence both sides on disagreement. Revert both connection settings together if validation fails.
4. SQL owns the human decision. The worker uses tenant, run and review IDs to identify a graph. On a missing thread, `sync_review` can recreate the interrupt. It reads the SQL decision, resumes with that event ID and acknowledges only a matching receipt. A mismatch stops acknowledgement. A delivered outbox entry is no longer pending, so restarting the worker alone cannot rebuild every lost thread.
5. If checkpoints are lost, prefer a verified matching pair. If none exists, retain the original databases, reconcile every open and decided review against its event IDs in an isolated copy, require operator review and keep writes disabled until that reconciliation passes. No automated full graph reconstruction or live failover has been validated. Never infer a human decision from graph state.

The first checkpoint 5 rehearsal exposed a restart dependency on the disposable migration container. For a paused rehearsal with a verified original image and unchanged schema, use `READ_ONLY=false docker compose up -d --no-deps --wait worker api` to restore the original writable service state before retrying the isolated drill. Keep other clients disconnected. The corrected script uses this mode on the original databases after restoring the copies.

## Manual same-image restart

Use an unused project name and free loopback ports 8000 and 55432. From the project root in a POSIX shell, run the following.

```sh
export COMPOSE_PROJECT_NAME=medverify-rehearsal
docker compose config --quiet
docker compose build migrate
docker compose up -d --wait --wait-timeout 180 api worker
docker compose ps --all
uv run --frozen python -m tools.smoke http://127.0.0.1:8000
docker compose exec -T api python -m review.verify --export /tmp/before.json
docker compose cp api:/tmp/before.json ./before.json
READ_ONLY=true docker compose up -d --no-deps --wait api worker
uv run --frozen python -m tools.smoke http://127.0.0.1:8000 --read-only
docker compose up -d --no-deps --wait api worker
uv run --frozen python -m tools.smoke http://127.0.0.1:8000
docker compose cp ./before.json api:/tmp/before.json
docker compose exec -T api python -m review.verify --compare /tmp/before.json
```

The migration must exit successfully. Each writable smoke invocation queues a fresh known hold and retries it once. Read-only mode should deny new work with HTTP 503 while retaining access to verified history. Keep the checkpoint outside the application and retain the image ID, database revision and report together.

For an actual rollback, first rehearse against a disposable copy. Leave writes frozen. Set `MEDVERIFY_IMAGE` to a compatible previous local image with the matching prompts and index. Start API and worker with `--no-deps` to avoid rebuilding or seeding. Repeat the checkpoint comparison and read-only probe before restoring writes. Preserve the database and all audit events. Use `docker compose down` to stop. Only add `--volumes` to discard this disposable project's database after retaining the evidence.

## Reproduce the database tests

The workflow in [verify.yml](../.github/workflows/verify.yml) provides the four local connection URLs. Set them in the test process and set `EMBEDDED_WORKER=false`. Run the following against a new Compose database.

```sh
docker compose up -d --wait db
uv run --frozen alembic upgrade head
uv run --frozen python -m app.cli seed
uv run --frozen python -m app.cli preflight
uv run --frozen pytest -q -m postgres
```

The tests require a seeded `TEST_POSTGRES_URL` and create fresh synthetic tenants. Supply `MIGRATION_DATABASE_URL` for the owner rejection check and `CHECKPOINT_DATABASE_URL` for PostgreSQL graph replay. Unset database overrides before the SQLite suite. Python socket restrictions in CI apply to pytest's process. They do not establish host-wide or subprocess network isolation.

## Checkpoint 2 evidence

On a fresh Windows loopback PostgreSQL 16.2 database with pgvector 0.6.2, migration, seeding, readiness and five PostgreSQL tests passed. Concurrent checks covered three worker connections, competing reviews and edits, a database error during receipt insertion, duplicate graph delivery, tenant isolation, stale reads and lease expiry. The local checkpoint test used a migration account on the original disposable database. The separate Compose graph owner still needs verification.

Both writable and read-only HTTP smoke probes passed on the fresh database. On the existing 1,670-chunk index, ordered top-five NORVASC block IDs agreed between ONNX and pgvector for dense and RRF on three queries, `58151-354-77 bottle`, `How Supplied` and `package strength tablets`. This is a small parity check.

Checksum-verified standalone Compose v2.39.4 accepted both configurations. No Docker engine was available. The container build, Linux network and filesystem behavior, image scan, hosted workflow and previous-image rollback remain unverified. CI rehearses a same-image restart.
