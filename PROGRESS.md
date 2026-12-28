# MedVerify MLR · working record

Goal: local, no paid inference, synthetic assets and versioned public labels. Commit locally only. No clinical validation, independent reviewer or paid deployment is assumed.

## Engineering sequence

1. [x] Read the 30-page build guide and prior project context. Initialize Git and lock Python 3.12.8 dependencies.
2. [ ] Verify 5 DailyMed versions, build immutable evidence, BM25, MiniLM, pgvector and RRF. Run the ten pack cases.
3. [ ] Build strict extraction, coverage, deterministic validation, bounded model adapter and the labeled developer set.
4. [ ] Exercise scoped SQL storage, leases, durable graph resume, idempotency, decision replay, rollback and controlled revisions.
5. [ ] Integrate API and reviewer UI, role boundaries, staff tools, restricted handoff and aggregate failures.
6. [ ] Verify a real browser journey, MCP round trip, revision integrity, rich export, stress test and evaluation. Record actual counts.
7. [ ] Package CI, container and private deployment path, screenshots, recording, runbook and peer test kit. Check clean checkout, scan staged files and commit locally.

## Resume

Use this file and the test results as the checkpoint. Implementation ownership is split across sources/search, engine/evals, review/migrations, and the application/integration. No public push or paid requests. External peer timings and cloud execution remain explicitly separate from local tests.
