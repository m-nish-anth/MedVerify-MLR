# MedVerify MLR build history

The first build asked whether a team could trace one disputed package count to a specific label row, correct it and replay the decision. Later builds tested where that workflow broke, from missing citations to a database restore that stalled at API restart.

These five local checkpoints use synthetic drafts and public DailyMed snapshots. Developers wrote and scored the cases. **Ready for review** sends a draft to a person. The application cannot approve or publish it. The results establish neither clinical validity nor regulatory compliance.

Each section lists its commits in order, ending at the release tag. Test counts come from the recorded full runs. A **strict** supported result requires the expected citations as well as the right action. **Recall@5** measures how much of the requested evidence appeared among the first five retrieved blocks. A referral can succeed even when retrieval misses the passage.

Short commit IDs below match the original measurements. The [commit map](docs/COMMIT_MAP.md) links all 16 to their public equivalents. [GitHub Releases](https://github.com/m-nish-anth/MedVerify-MLR/releases) collects the tagged builds and their evidence.

## Maintenance after Build 5

[Initial publication](https://github.com/m-nish-anth/MedVerify-MLR/commit/66bacfbee5a39539a382c08dc3ebf010803218b1) applied response protections to early request rejections and missing documentation routes. The publication checker scans PDF metadata and form widgets, counts Git identities without printing addresses and can reject all local recordings. New tests replay the paragraph edit and trace the metric denominators and a model failure to the original observations. The first maintenance run passed 213 tests locally.

[Worker fixes](https://github.com/m-nish-anth/MedVerify-MLR/commit/4b85cb5d2c6ac35e3e8addcacfcbd2f72f27e84e) resolved both failures from the first hosted run. Compose now checks worker progress. PostgreSQL workers release their waiting snapshots so another worker can finish building graph indexes on an empty database. All 218 local tests and the three hosted jobs passed. See the [verification notes](docs/PUBLICATION.md) for evidence and remaining limits.

## Build 5 · Package wording, benchmark repair and paired recovery

`v0.5.0-checkpoint5` · [Release notes](docs/CHECKPOINT5.md) · [Verification record](docs/check5/verification.json) · [Evidence checksums](docs/check5/SHA256SUMS)

**Correcting a count without changing the code.** The old parser held two unfamiliar word orders with a generic reason. A count could also repeat the final digits of the product code. The parser and editor now share the count's exact text span. Extra clauses and ambiguous quantities still block a pass.

Across 23 known presentations and two word orders, [rules](docs/check5/forms.json) and [local hybrid review](docs/check5/forms-hybrid.json) each passed 46/46 supported cases, proposed the exact edit for 46/46 wrong counts and identified 46/46 container swaps. The [previous rules](docs/check5/forms-before.json) scored zero in all three categories. Both versions had zero unsafe passes in 92 negative cases. These 138 variations share templates and source rows.

**Accounting for startup.** Build 4's 2,415 ms graph p95 included first-use MiniLM indexing because the warm-up queries took an identifier shortcut. The runner now exercises each product's embedding path and replays the workload before timing three shuffled passes. [Adaptive first](docs/check5/rank-locked.json) took 10.488 seconds to prepare and measured 7.876 ms warm p95 across 150 observations of 50 cases. [Adaptive last](docs/check5/reverse-locked.json) measured 7.398 ms after dense search built the indexes. All 200 case and method combinations agreed across orders on rankings and decisions. The difference reflects what the timer includes.

The [browser study](docs/check5/latency.json) included queueing, polling and rendering. Warm promotional drafts took 379.4 ms p95 with rules and 1,264 ms with local Qwen plus rules, 60 observations per mode.

**Restoring both databases.** The first restore matched three review threads, then Compose expected a migration service that had run in disposable containers. Restarting the original services without dependencies fixed the rehearsal. The [second restore](docs/check5/recovery.txt) matched counts and row digests for 20 application and four graph tables, linked all three reviews to their threads and preserved the audit head after a refused downgrade. This used a stopped write workload and existing cluster roles. Live failover remains untested.

**Verification.** [205 tests passed](docs/check5/coverage.txt) with 85.5% statement and 75.9% branch coverage. A clean offline clone passed 197, excluding eight PostgreSQL or dense checks. The [image scan](docs/check5/trivy.json) still reported 53 high-severity Debian package findings across 16 vulnerability IDs, with no listed fixes and zero critical findings in that database.

- `0921b53` separated warm-up, extended package parsing and added checks for publication, access boundaries and paired restores.
- `d8d5ffc` reversed the benchmark order, tested conflicting worker receipts and refreshed the release record.
- `b742826` fixed the restart procedure and recorded recovery, scans and evidence digests.

## Build 4 · First use on three additional label series

`v0.4.0-checkpoint4` · [Release notes](docs/CHECKPOINT4.md) · [Frozen inputs](evals/transfer/freeze.json) · [Restore log](docs/check4/recovery.txt)

**Where the previous engine failed.** The evaluation added JANUVIA, VIAGRA and ZETIA while the application catalog stayed at five products. The team committed the cases, references, source hashes and scorer before running the unchanged build 3 engine. It found all 18 promotional references but could not prove three package layouts and one multi-strength imprint.

| Measure | [First use](evals/transfer/first-pass.json) | [Same cases after fixes](docs/check4/transfer-retest.json) |
| --- | ---: | ---: |
| Required references in the first five | 21/24 | 24/24 |
| Supported with strict proof | 5/9 | 9/9 |
| Distortions held | 9/9 | 9/9 |
| Holds with the intended reason | 5/9 | 9/9 |
| Inquiry passages found | 3/6 | 6/6 |
| Inquiries referred to staff | 6/6 | 6/6 |

The validator learned to align lines within table cells, read package-size columns and require separate column evidence for shared strength descriptions. Inquiry ranking began using headings, subsections and length-normalized text matches. The retest measures fixes on cases the developers had inspected.

**Checking other explanations.** A four-way comparison held the engine, model and 50 cases constant. Moving from prompt v3 to v4 raised strict hybrid support from 11/20 to 13/20 with BM25 and from 16/20 to 20/20 with adaptive retrieval. Candidate formatting and allowed IDs changed with the prompt. Qwen alone passed 20/30 unsafe cases in every configuration.

**Verification.** [168 tests passed](docs/check4/coverage.txt), including seven excluded from the 161-test offline clone run. A PostgreSQL restore matched 20 table counts and replayed the same A20 audit head. The worker's separate checkpoint database remained outside that backup.

- `c90037c` added offline audit bundle verification, tightened browser origin and role checks and documented project decisions.
- `7c3d669` froze 24 developer-labeled cases across three additional series.
- `375e7fb` saved the first run before changing the engine.
- `3c372c5` extended table handling and inquiry retrieval, compared model settings, timed 200 browser checks and added restore verification.
- `73b0c6a` recorded the full run, recovery drill, scan and handoff.

## Build 3 · Inquiry evidence and constrained local review

`v0.3.0-checkpoint3` · [Release notes](docs/CHECKPOINT3.md) · [Regression rankings](docs/evidence/rank-locked.json) · [Challenge rankings](docs/evidence/rank-challenge.json)

**A referral could hide a retrieval miss.** All 14 questions already reached staff, but four lacked a requested passage. Ranking indications text within its section raised inquiry Recall@5 from 70% to 100% on ten regression questions and from 75% to 100% on four reused challenges. The gate began checking retrieval separately from routing. All 56 promotional rankings stayed unchanged.

**Local review.** Prompt v4 supplied compact candidate rows, constrained assertion IDs and required exact copying. On the 50 regressions, hybrid false holds fell from four to zero and repairs from two to zero. The isolated model still let through [20/30 unsafe regressions](docs/evidence/ablation-locked.json) and [7/12 unsafe challenges](docs/evidence/ablation-challenge.json). The hybrid had zero unsafe passes in both cohorts. Deterministic validation remained mandatory.

**Verification.** [111 tests passed](docs/evidence/cp3-branch.txt). The first [Compose rollback drill](docs/evidence/recovery.txt) ran the API and worker as a non-root user on an emulated Linux host. After a candidate exited with code 42, the original image restored read-only service in 85 seconds. Replay verified the ledger from sequence 5 through 7 after writes resumed.

- `e3c0319` prepared a consent-based 25-minute peer session and browser-tested the worksheet. No participant results were recorded.
- `9dff8b9` updated the pinned image, rehearsed recovery and added image scanning to the CI workflow.
- `8c98345` shipped the inquiry ranking, prompt v4, stricter gate and measurements.

## Build 2 · Adaptive retrieval and citation checks

`v0.2.0-checkpoint2` · [Release notes](docs/CHECKPOINT2.md) · [Failure analysis](docs/RETRIEVAL.md) · [Regression data](docs/locked-v2.json)

**Why retrieval changed.** Combining lexical and dense ranks pushed the correct LIPITOR-S2 package row from first to ninth. Adaptive search now prioritizes exact product codes and matching strengths within the active snapshot. The validator independently checks the claimed attributes. On 50 seen cases, Recall@5 rose from 84% with BM25 to 94% with adaptive retrieval. All 20 supported claims carried the required citations and all 20 distortions received the expected reason. Three inquiries still missed their requested passages.

**First use versus retest.** Twenty new drafts used the same five label series. On the [first run](docs/challenge-v2.json), three supported claims cited packaging when the references required dosage forms. Keeping corroborating matches from both sections raised the strict score from 17/20 to 20/20 on the [retest](docs/challenge-retest.json).

**Why rules stayed in control.** [Local Qwen](docs/ablation-adaptive.json) copied 40/40 promotional spans exactly yet accepted all 20 distortions when judging alone. Hybrid review blocked all 20 but held four supported drafts. On 15 summaries, Ragas context precision rose from 0.789 to 0.856 while faithfulness fell from 0.883 to 0.850. Neither judge score affected a decision.

**Verification.** [87 tests passed](docs/evidence/cp2-branch.txt) at `bb6226f`, including five PostgreSQL and two dense checks. Browser timing repeated one known mismatch. Compose configuration passed validation, with container recovery still untested.

- `50446d3` added adaptive retrieval, validation, local model and judge experiments, operational measurements and audit exports.
- `bb6226f` recorded results and tightened typing in the browser timing harness.
- `93d2620` added saved-evidence reconciliation and refreshed the demonstration and release record.

## Build 1 · Traceable review and single-paragraph correction

`v0.1.0-checkpoint1` · [Release notes](docs/RESULTS.md) · [Raw baseline](docs/locked.json) · [PostgreSQL checks](docs/postgres-dev.json)

**The first working review.** Five pinned DailyMed snapshots supplied 1,670 indexed chunks and 23 package bindings. In draft A20, an author could trace a claimed count of 300 to a row specifying 90. Applying the correction preserved 19 other paragraphs. A stale preview returned HTTP 412. Refreshing the source marked the reviewer's prior decision stale while retaining its history.

**Choosing a baseline.** On 50 developer cases, BM25 achieved 84% Recall@5, compared with 37% for dense cosine and 55% for reciprocal rank fusion. BM25 became the default. All 20 supported drafts reached review, but only 16 cited every required reference. All 20 distortions were held, 17 for the expected reason. Ten fictional inquiries went to staff.

**Verification.** The full run passed 49 tests with 81% statement coverage. A clean offline clone passed 47 with two optional checks skipped. The [200-page stress fixture](docs/stress.json) preserved 1,999 of 1,999 unrelated blocks. Global replacement changed all 19 neighbors in a smaller repeated-number example. That comparison measured string replacement only.

- `afaffea` built the local workbench, versioned retrieval, review ledger, scoped edits, exports and evaluation harness.
- `ea82336` recorded the verified local release, limitations and follow-up checks.

## Replaying a checkpoint

Use a separate working tree for each tag to keep demo state and generated files apart. For example, from the repository root run the following for build 5.

```sh
git worktree add --detach ../medverify-build5 v0.5.0-checkpoint5
cd ../medverify-build5
uv sync --frozen
uv run --frozen python -m evals.verify_evidence
uv run --frozen python -m app.cli demo
```

For another build, use its tag and a new directory. Follow that checkout's README and release notes for the commands available at the time. Build 1 predates the evidence verifier. The verifier checks retained observations. Fresh dense, model, browser and database runs require the corresponding weights, local endpoint, Chromium or disposable PostgreSQL setup. Earlier reports retained fewer observations, so some original timings cannot be reconstructed.

All eight label series had been seen by build 5. Independent annotation, a consenting peer study, hosted CI and production recovery remained unverified at that checkpoint.
