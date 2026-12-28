# Run, verify and recover

## Local modes

Use Python 3.12.8 and uv 0.11.14 from the repository root. No key is needed. Keep .env, .data, model caches and private inputs out of Git. Run `uv run --frozen python -m app.cli demo` and visit http://127.0.0.1:8000. The default is an embedded worker and SQLite. Stop the server with Ctrl+C. Use one API process. Sessions expire after one hour or a restart.

For a full local stack run `docker compose up --build api worker`. The migration service seeds the fixture against the same DB. The loopback database is on port 55432. The restricted role can read the corpus and write scoped application data. The migrator registers public snapshots. The graph has a separate database owner. The Compose-only credentials are disposable. Keep port bindings on 127.0.0.1.

For host-side development with the Compose database, use the two SQLAlchemy URLs in .env.example, uncommenting them in .env and removing the SQLite URL. Stop the Compose API/worker first when using a host API/worker pair.

```sh
uv sync --frozen
docker compose up -d --wait db
uv run alembic upgrade head
uv run python -m app.cli seed --mode fixture
uv run python -m app.cli preflight
uv run python -m app.cli demo
```

From a second shell, `uv run python -m tools.smoke http://127.0.0.1:8000` expects a fresh A20. It submits a repeatable known hold, checks the denial and verifies history. For the isolated PostgreSQL test use TEST_POSTGRES_URL set to the restricted login on a migrated disposable database.

## Optional features

* For local vectors, explicitly cache the model using `uv run python -m engine.search cache`. Use SEARCH_BACKEND=onnx with RETRIEVAL_MODE=rrf or dense to experiment. For exact PostgreSQL cosine search, populate the migrated database with `uv run python -m engine.search index` as migrator, then run with SEARCH_BACKEND=pgvector and the restricted DATABASE_URL. The same model files must be available to the worker. A missing model invalidates dense comparisons. A bad index requires a rebuild.
* For a local chat-completions endpoint set MODEL_MODE=local, MODEL_URL to the loopback endpoint, and MODEL_ID and MODEL_REV to the locally installed model and revision. The optional remote adapter needs HTTPS and ALLOW_NETWORK=true. Keep network access disabled for the no-cost demo. Never supply real documents. The benchmark refuses non-fixture model mode.
* ENABLE_EVENTS=false and ENABLE_EXPORTS=false disable their respective endpoints. Live aggregate requests need ALLOW_NETWORK=true. The event panel uses bounded retries and cannot change a claim. A failed retrieval is unavailable. See [openFDA query examples](https://open.fda.gov/apis/drug/event/example-api-queries/).
* `uv run python -m tools.client` uses a real private stdio client, lists capabilities, reads a bounded span and tests a foreign run. The trusted launcher constrains identity. Staff and evidence tools run separately. No writable MCP capability exists.
* For audit checkpoints, use `uv run python -m review.verify --export .data/head-001.json` and retain the file separately under independent control. Verify with `uv run python -m review.verify --compare .data/head-001.json`. Local consistency alone cannot detect every privileged rollback. See [persistence](PERSISTENCE.md).

## Optional private Google Cloud configuration

This is an unexecuted deployment recipe. No cloud resources have been created. Use a private sandbox with billing alerts, an approved private client and synthetic data only. Keep Docker digests, migration revision, model, prompt, policy, evaluation report and catalog hashes together.

1. Build and scan the non-root image, publish to an authorized private registry and pin the resulting digest. Use short-lived workload identity. Provision [Cloud SQL for PostgreSQL](https://cloud.google.com/sql/docs/postgres/connect-run) with vector, a non-owner medverify_app login and a separate checkpoint database. Run migrations and the initial seed in a one-off private job with EMBEDDED_WORKER=false. Never grant migration rights to the runtime. Provide a read-only snapshot copy and retain the hashes separately.
2. Use two [private Cloud Run services](https://cloud.google.com/run/docs/securing/ingress), internal ingress, no unauthenticated access, one process per instance, one instance per service initially, and low concurrency. Set MEDVERIFY_ENV=private, PUBLIC_HOST to the exact host without scheme, EMBEDDED_WORKER=false, MODEL_MODE=fixture, SEARCH_BACKEND=fixture, ENABLE_EVENTS=false, TRACE_CONTENT=false. Inject DATABASE_URL from Secret Manager and use the configured Cloud SQL connection. The default API command honors PORT.
3. For the worker override the command with `sh -c 'exec uvicorn app.cloud:worker --host 0.0.0.0 --port "$PORT" --no-access-log'`. Supply CHECKPOINT_DATABASE_URL in psycopg form. Set ALLOW_NETWORK=true on these private services only when authorizing task delivery. Keep remote modeling disabled. Only the task invoker and recovery scheduler identities should have permission to invoke the worker. Cloud Run must enforce [OIDC verification](https://cloud.google.com/run/docs/authenticating/service-to-service). Never expose this endpoint on a public or unauthenticated server.
4. Configure a [Cloud Tasks queue](https://cloud.google.com/run/docs/triggering/using-tasks) with bounded retries. On the API set TASK_QUEUE to projects/PROJECT/locations/REGION/queues/QUEUE, WORKER_URL to the exact https run.app service URL without trailing slash and TASK_IDENTITY to the invoker service account email. Grant the API enqueuer and narrowly scoped act-as permissions. The dispatcher sends only the run UUID. Schedule a private OIDC POST of `{}` to /work every minute to reclaim missed jobs and resume committed decisions. Each sweep leases at most one check. Limit throughput accordingly.
5. For API access use an authenticated internal proxy that supplies Cloud Run identity via X-Serverless-Authorization and preserves the application bearer header. Store ACCESS_TOKENS as a Secret Manager JSON object keyed by pseudonymous username, each value containing role and a unique random token of at least 32 characters. Use separate people for author and review. Sessions are process-local. Restarting a container requires sign-in. For multiple replicas replace this session store first.
6. Check live and ready endpoints, synthetic hold, denied action, queue progress, source hashes and replay. Disable task dispatch, delete unused secrets, queue, scheduler, services and database after the authorized exercise. Retain only authorized reports. No infrastructure script auto-applies changes.

## Incident and rollback

Set READ_ONLY=true on API and worker and restart them if a source digest fails or a check is suspect. Inspect the opaque trace ID, queue age, manifest, model availability and audit head. Fix the source in a new version or rebuild the pinned index. Keep the existing event stream. Restore a compatible prior application image, prompt and index without reversing the audit migration. Reconcile expired leases and pending resume events, recheck readiness, then restart writes and replay a known hold. A saved head mismatch requires investigation before reuse. A prior review cannot authorize a revised input.

The PostgreSQL smoke test and role isolation ran on a disposable local instance. Docker execution, hosted IAM, image scanning, a live cloud rollback and independently administered checkpoint retention still require external verification.
