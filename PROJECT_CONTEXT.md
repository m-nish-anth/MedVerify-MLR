# MedVerify MLR · project context

Read this file with [PROGRESS.md](PROGRESS.md) at session start. Keep enduring design decisions here. Record the tested revision, new measurements, blockers and exact resume instructions in PROGRESS.md at each checkpoint. The repository and saved observations take precedence over retrospective suggestions.

## Product brief

M Nishanth's Indegene applied AI portfolio project began with the 30-page *01_MedVerify_MLR* build guide. The task is to help a reviewer identify an unsupported statement in synthetic promotional material, inspect its precise source and safely revise one paragraph. The opening A20 example deliberately pairs two genuine counts with the wrong product code. Trace the held paragraph, correct 300 to 90, preserve the other 19 body hashes, inspect two dependents, record a human decision and invalidate it after a simulated source change.

The application handles synthetic training material. A positive result means ready for a human reviewer. It provides no clinical advice, approval, distribution, patient handling or automated response to an inquiry. Keep safety routing separate from review and from aggregate event counts. The prototype does not establish 21 CFR Part 11 compliance. It has no validated electronic signature process, independent trusted timestamping, immutable external record store or production identity deployment.

## User decisions

- Local first. No paid inference, paid cloud resources or external messaging. Publication is authorized for [the MedVerify MLR repository](https://github.com/m-nish-anth/MedVerify-MLR), its five checkpoint releases and repository checks. Keep recordings out of Git history, release assets and workflow uploads. The original local history stays separate. See the [commit map](docs/COMMIT_MAP.md).
- Frontend work is on hold. After publication, ask the owner for the additional requirement before planning or changing the interface. The existing interface, static assets and benchmark inputs stay as they are.
- Keep the optional local model and private cloud configuration. Never commit weights, tokens, working databases, traces or personal data. Default startup uses offline fixtures and SQLite on loopback. PostgreSQL runs use a separate owner, runtime login and checkpoint database.
- Use parallel agents when requested. Monitor the shared Codex usage window and pause near 98%, preserving a handoff first. The user wants defensible accuracy and end-to-end checks. Uploaded suggestions are optional evidence to evaluate.
- The user has no consenting peer or independent labels yet. Keep all evaluations developer-tested. [Peer protocol](docs/PEER_TEST.md) and the local worksheet support the future session. Never simulate a participant, testimonial, peer timing, hosted workflow result or clinical review.

## How the parts fit

1. [Source manifest](sources/manifest.py) validates pinned public XML snapshots. [Parser](sources/parse_spl.py) builds citable blocks with section, row, qualifiers, offset and digest. A change to canonical text must not silently change a pinned manifest.
2. [Analysis](engine/pipeline.py) screens intake, extracts exact spans, retrieves scoped passages, optionally obtains constrained model votes and independently validates tuples and qualifiers. Preserve every assertion. Unknown or inconsistent evidence must hold. Inquiries route to medical staff regardless of passage rank. Model-only measurements live in an isolated research harness. Policy `evidence-v2.4` shares the exact count match between parsing and correction. Keep invisible-character screening separate from the original text and offsets.
3. [Service](review/service.py) owns writes, permissions, preconditions and idempotency. The worker leases jobs and checkpoints human interruptions. [Audit](review/audit.py) binds the event chain to tenant and stream. Preserve original events and externally retained checkpoints. The first database migration deliberately refuses to destroy the ledger.
4. [API](app/api.py) serves the browser, exports and typed endpoints. Maintain the OpenAPI snapshot and authorization tests. Performance combines role-scoped live counts with a generated static research snapshot. [Operations](docs/OPERATIONS.md) covers recovery. [Runbook](docs/runbook.md) covers the private deployment option.

## Measurement history

| Milestone | Source of truth | Key distinction |
|---|---|---|
| Initial implementation `afaffea` | [First results](docs/RESULTS.md) | Five public label series, 50 developer cases, BM25 baseline and controlled edit |
| Checkpoint 2 `bb6226f`, refreshed tag `v0.2.0-checkpoint2` | [Report](docs/CHECKPOINT2.md) | 17/20 strict first challenge run, 20/20 on the seen retest. Same-family Qwen judge used on 15 summary tasks |
| Checkpoint 3 `8c98345` | [Report](docs/CHECKPOINT3.md) | 111 tests, 14/14 inquiry references, v4 hybrid false holds 0/20. Qwen alone missed all 20 regression distortions. Real emulated Docker rollback and scan |
| Checkpoint 4 implementation `3c372c5` | [Report](docs/CHECKPOINT4.md) | Transfer freeze `7c3d669`, original predictions `375e7fb`. All eight label series are now seen. 168 tests, 200 clicks and a verified PostgreSQL restore |
| Checkpoint 5 implementation `0921b53`, additional regression tests `d8d5ffc` | [Report](docs/CHECKPOINT5.md) | 205 tests. Warm MiniLM timings separate from preparation. Two new package phrasings and 138 dependent variations. Mandatory source checks remain in place. [Security tests](docs/SECURITY_CHECKS.md) and [local publication gate](docs/PREPUSH.md) |

## How to interpret the current evidence

- Performance uses a generated snapshot. The locked and challenge runs warm every product with an unpinned probe, replay the workload and record every timed repeat. Keep the startup cost visible. The 7.876 ms adaptive graph p95 excludes browser, queue and local LLM. Warm hybrid browser p95 was 1,264 ms on 60 promotional checks.
- [Package variations](evals/pack_forms.py) cover 23 existing catalogue entries with two templates. They are developer regression cases. Baseline results preceded the new grammar. Do not count repeats, derived variants or old transfer cases as fresh independent labels. Qwen alone still missed 20/20 locked distortions and 7/8 challenge distortions.
- Keep the main database and worker checkpoints together. [Recovery instructions](docs/OPERATIONS.md#coordinated-backup-and-recovery) specify quiescing, paired dumps, matching review threads, row digests and a trusted audit head. A missing or conflicting receipt cannot supply a human decision. The [paired recovery drill](docs/check5/recovery.txt) matched 20 application tables, four graph tables and three review threads. Restart with `--no-deps` after a disposable migration.
- Local scan exceptions pin exact reviewed files and example lines. Preserve the original history. In the publishing checkout run the [publication checks](docs/PUBLICATION.md) with `--no-video`. The tool reports counts of Git identities without displaying addresses. Review any identity change separately.

## Repeatable handoff

Check Git status and protect user changes. Use `uv sync --frozen`, install Chromium using Playwright, then run `uv run python -m evals.verify_evidence`, the full test suite, Ruff checks and mypy as described in [README](README.md). Record any skips. PostgreSQL and dense tests require deliberate setup. Use [model setup](docs/MODEL.md) for loopback inference. Never copy development credentials to hosted services. Compare denominators, failure counts, citations and unsafe passes alongside accuracy. Save new runs under a distinct name. Verify the UI, ledger and release media before advancing the checkpoint.
