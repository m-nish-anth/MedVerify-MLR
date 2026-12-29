# Checkpoint 2 · 29 December 2026

Paused near the requested 98% limit. Implementation 50446d3 plus the final typing fix and [measured results](docs/CHECKPOINT2.md). Local commits only. No push, paid inference, cloud deployment or human test. The running preview uses .data/checkpoint2.db on port 8000. Both GPU inference servers and the disposable PostgreSQL instance were stopped after testing.

Verified 87 tests, 81% statement coverage, Ruff and mypy. An offline local clone with cached dependencies passed readiness, BM25 and adaptive gates and 80 tests with 7 environment-dependent checks excluded. The full run included PostgreSQL and dense tests. Adaptive retrieval, multi-section proof, local inference, separate Ragas judge, measured browser timing, OpenTelemetry, audit downloads, live openFDA smoke, Docker Compose config and the Performance view are implemented. The earlier release form and captioned video describe checkpoint 1.

## Resume here

1. Refresh the release PDF, recording and older documentation for v2. Review docs/CHECKPOINT2.md including first-pass and repeated results. Verify after the final journey typing fix.
2. Focus on inquiry reference misses, better local model discrimination and fresh independent cases. Preserve all prior runs. Explore cost caps and telemetry robustness. Keep the deterministic validator mandatory.
3. A Docker engine, remote CI, hosted rollback and a human peer session remain unverified. Follow docs/OPERATIONS.md and the peer kit. No publication, paid calls or cloud provisioning without explicit authorization.

---

# MedVerify MLR · checkpoint 1

**Paused by request near the account limit.** Local build afaffea on main. No remote, push, paid inference or deployment. Use only synthetic data, no paid calls and local commits. The account reported 93% used in its five-hour window at the checkpoint. Reset was scheduled for 29 December 2026, 07:51 IST.

## Completed and verified

- [x] Reviewed all 30 guide pages and relevant previous chat. Split implementation across corpus, claims, ledger and integration.
- [x] Verified five DailyMed snapshots. Canonical blocks, 23 package bindings, BM25, ONNX MiniLM, pgvector, fusion, strict validator, developer evaluation and bounded optional model adapter.
- [x] FastAPI workbench, session roles, queue, independent human decision, single-block preview and apply, undo, dependency checks, stale replay, audit export and restricted handoff. Local app available with `uv run --frozen python -m app.cli demo`.
- [x] PostgreSQL 16.2 and pgvector 0.6.2 on a disposable Windows loopback server. Alembic, restricted login, 1,670 indexed chunks, ten dev comparisons, smoke test and role isolation passed. Test server stopped. Local default uses SQLite.
- [x] Real FastMCP stdio proof and Chromium journey, mobile width check, DOCX/PDF exports, 200 logical pages, captioned recording and [developer results](docs/RESULTS.md). The 50 cases are seen and developer-labeled.
- [x] Full run 49 passed, 81% measured statement coverage. Ruff and mypy passed. Offline clean local clone with cached dependencies passed seed, readiness, BM25 gate and 47 tests. Only the two optional PostgreSQL and dense tests skipped there.
- [x] Local Git commit, Docker and CI definitions, private deployment adapter and runbook, peer protocol. The [release form](output/pdf/MedVerify_release_record.pdf) is a separate copy. The supplied guide is unchanged.

## Next session in priority order

1. Recheck git status, usage, PROGRESS.md and docs/RESULTS.md. Run Docker Compose on a Docker-capable host. Exercise fresh migrations, container networking, image scan and rollback. GitHub Actions has not executed. Do not publish or push.
2. Investigate the four supported misses and three incomplete reason matches. Keep the existing cases as regressions. Compare identifier-aware retrieval on fresh independently adjudicated data. Add a full timed queue-to-UI cohort, cold and cached runs, operational dashboard and independent review of safety screening and access boundaries.
3. Exercise the optional local model against a pinned no-cost server. Current extraction is rule-based and the model advises on candidate findings. Additional extraction baselines, live Ragas, paid cost budgets and external telemetry are unverified or outstanding. Keep paid and remote inference disabled.
4. Run the peer protocol with a consenting human and capture one feedback-driven change and retest. No peer results exist yet. Arrange a separate reviewer for the labels. Evaluate a whole-document model comparator independently of the current deterministic stress test.
5. Private Cloud Run and Cloud SQL instructions and mocked task tests are included. No cloud resources, real aggregate feed test, external checkpoint custody, image promotion, or hosted recovery exercise occurred. Continue local work only unless explicitly authorized. This is a training prototype.
