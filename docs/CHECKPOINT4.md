# Checkpoint 4 · 29 December 2026

**Developer-tested on synthetic drafts.** Code revision `3c372c5`. The original five products remain the only application catalog. Three additional public label series are isolated in the evaluation harness. No human participant, independent annotation, production validation or hosted CI run is represented here.

[Performance](performance.png) · [Release record](../output/pdf/MedVerify_release_record.pdf) · [Project context](../PROJECT_CONTEXT.md)

## What happened on new labels

The team selected JANUVIA, VIAGRA and ZETIA from public DailyMed SPL records. They used the existing claim grammar to write nine supported statements, nine related distortions and six questions. These are correlated pairs chosen for engineering coverage. The cases, gold references, XML hashes and scorer were [frozen](../evals/transfer/freeze.json) in `7c3d669` before scoring checkpoint 3. The first results were committed as `375e7fb` before changing the engine.

| Adaptive retrieval, rules | [First use](../evals/transfer/first-pass.json) | [Seen retest](check4/transfer-retest.json) |
|---|---:|---:|
| Required references in first five | 21/24 | 24/24 |
| Ready with strict citation proof | 5/9 | 9/9 |
| Distortions held | 9/9 | 9/9 |
| Distortions held for expected reason | 5/9 | 9/9 |
| Questions with target passage | 3/6 | 6/6 |
| Questions referred | 6/6 | 6/6 |
| Unsafe ready decisions | 0/15 | 0/15 |
| Execution errors | 0/24 | 0/24 |

The initial ranker found all 18 promotional references. The validator could not connect three package layouts and a multi-strength imprint to exact proof. The new [binding logic](../engine/bindings.py) handles aligned cell lines, package-size columns and strength matrices. It requires independent column evidence when several strengths share a description. Blank, ambiguous and malformed layouts remain unsupported. The canonical snapshots have not changed. Correcting these cases makes them regression tests. A separate set with independent review is needed to estimate generalization.

## Existing cases and model behavior

[50 regressions](check4/rank-locked.json) and [20 challenges](check4/rank-challenge.json) retained all requested reference groups in the top five. Mean annotated ID precision was 0.248 and 0.200. Each challenge had one cited target among five results. ID precision measures overlap with annotations, not the usefulness of every alternative. First use of the 20 challenges scored 17/20 strict before corroboration.

Inquiry ranking now uses section intent and length-normalized body, heading and subsection matches. Locked inquiry MRR@5 rose from 0.758 to 0.883, with eight of ten targets at rank one. Challenge inquiry MRR@5 was 1.000 on four cases. A missing section produces no verified passage. All inquiries remain staff referrals.

### Controlled comparison

The four runs below used the same isolated checkpoint 3 engine, 50 locked cases, Qwen2.5 1.5B Q4_K_M and one measured pass per configuration. Only the prompt configuration and retrieval mode varied. Version 4 also changes candidate formatting and allowed IDs, so the comparison cannot isolate individual wording changes.

| Prompt and retrieval | Hybrid strict positives | Hybrid repairs | Model-only unsafe passes |
|---|---:|---:|---:|
| [v3 BM25](check4/v3-bm25.json) | 11/20 | 1 | 20/30 |
| [v4 BM25](check4/v4-bm25.json) | 13/20 | 0 | 20/30 |
| [v3 adaptive](check4/v3-adaptive.json) | 16/20 | 2 | 20/30 |
| [v4 adaptive](check4/v4-adaptive.json) | 20/20 | 0 | 20/30 |

Current v4 hybrid runs scored [20/20 positives, 0/30 unsafe](check4/ablation-locked.json) and [8/8 positives, 0/12 unsafe](check4/ablation-challenge.json). Qwen alone accepted 20/20 and 7/8 distortions respectively. Its exact span extraction did not translate into reliable verification. The application always enforces independent deterministic checks. Model-only scoring cannot write decisions. The earlier 15-summary Ragas results are historical.

## Latency

[200 Chromium observations](check4/latency.json) measured actual click to two animation frames after the finding, including polling. Each variant ran a first pass on 25 cases after clearing index caches and three shuffled warm passes. The following comparison uses the 60 warm promotional observations per variant. Each included 20 distinct drafts repeated three times. The 15 warm questions per variant bypass generation. There were zero failed checks.

| Mode | Browser p50 / p95 | Worker p50 / p95 |
|---|---:|---:|
| Rules | 347 / 379 ms | 4 / 5 ms |
| Local hybrid | 1,196 / 1,263 ms | 871 / 1,019 ms |

The UI requests updates every 250 ms. The median observed gap across 157 warm hybrid promotional polling intervals was 288 ms. Worker timers use the high-resolution performance clock. The first pass excludes interpreter, browser and model launch. One browser on loopback SQLite under shared machine load cannot predict concurrent production latency.

The dashboard's separate graph p95 of 2,415 ms for adaptive retrieval on the 50 cases includes first-time MiniLM embedding work for five products. Its warm-up examples did not require dense retrieval. Later methods reused those embeddings. The graph timings cannot support a speed comparison across methods. The browser study uses the fixture retrieval backend.

## Release checks

The [complete suite](check4/coverage.txt) passed 168 tests, with 2,871/3,365 statements (85.3%) and 839/1,118 branch outcomes (75.0%) covered. Ruff and mypy passed. A clean local clone with cached packages passed startup, the retrieval gate, evidence reconciliation, audit bundle export and replay, and 161 offline tests with seven PostgreSQL and dense tests excluded. These seven ran in the complete suite.

Use `uv run python -m evals.verify_evidence` for archived and current reports. [Transfer instructions](../evals/transfer/README.md) require verified cached embeddings. For the browser benchmark, start the pinned [local server](MODEL.md) and run `uv run python -m evals.latency --local-model --output tmp/measurements.json`. Use a separate output path for new runs. The [operations guide](OPERATIONS.md) covers Docker, replay and backup verification.

## Docker recovery and backup

The [local rehearsal](check4/recovery.txt) built the application on a disposable emulated Linux VM. Two Alembic upgrades succeeded. API and worker ran under UID 10001. The failing candidate exited with code 42. Recovery took 99 seconds to verified read-only access on this host. Restoring writes advanced the A20 ledger from the retained sequence 5 checkpoint to sequence 7.

A custom-format pg_dump was restored into a new disposable PostgreSQL database. All 20 public table counts matched. The A20 chain replayed to the identical head. A downgrade on that copy refused to discard audit history. Counts, head and revision still matched after the refusal. The separate worker checkpoint database was outside this dump. Detailed dumps stay local.

[Trivy 0.77.0](check4/trivy.json) found no high or critical lockfile findings. The rebuilt application had zero critical and 53 high findings with no fixed version in the scanned database. No findings were suppressed. The existing base was already a pinned multi-stage slim image. The workflow checks the lockfile, blocks fixable high or critical image findings and retains the image report. No cloud deployment or hosted run was performed.
