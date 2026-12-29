# Checkpoint 5 · MedVerify MLR

Implementation `0921b53` · 29 December 2026 · synthetic, developer-tested · [Performance](performance.png) · [editable record](../output/pdf/MedVerify_release_record.pdf)

A reviewer can inspect a disputed package code, correct only the count, confirm that 19 other paragraphs kept their original hashes and see why the prior decision becomes stale after a source change. The application makes no publishing, clinical or compliance decision. Hosted Actions, independent labeling and the consenting peer session remain pending. No fees for external inference were incurred. Hardware and operator time have no assigned cost.

## Why the 2,415 ms figure changed

The [original run](check4/rank-locked.json) sampled five warm-up questions with product identifiers. Their structural matches bypassed the lazy MiniLM embedding path. Some timed queries still paid for an entire product index. That mixed different kinds of work in one percentile.

The [runner](../evals/runner.py) now issues an unpinned query per product, checks the selected backend, replays the full workload and then collects three shuffled passes at concurrency one. All repeats are retained, including outliers. Times use the nearest rank. Labels, votes, rankings and case counts cannot be enlarged by repeating an example. These are local graph measurements with fixture decisions. The preparation interval includes probes and case replay, excluding earlier manifest checks, program startup and model downloads.

| Run | Adaptive preparation | Warm graph p95 | Measured per method | Distinct cases |
|---|---:|---:|---:|---:|
| [Adaptive first](check5/rank-locked.json) | 10.488 s | 7.876 ms | 150 | 50 |
| [Adaptive last](check5/reverse-locked.json) | 0.221 s | 7.398 ms | 150 | 50 |
| [Challenge, adaptive first](check5/rank-challenge.json) | 10.328 s | 6.151 ms | 60 | 20 |

The reversed process ran dense cosine first. Its 10.660 s warm-up built the shared indexes. Both orders returned identical non-timing observations across all 200 case and method combinations on the regression set. All four methods also reproduced checkpoint 4 rankings and decisions on both cohorts. The change fixes the benchmark. It does not eliminate startup work or establish a production speedup.

## Accuracy and failure modes

| Seen developer cohort | Strict supported | Distortions held for the expected reason | Staff inquiries referred | Unsafe ready |
|---|---:|---:|---:|---:|
| [Regression, local hybrid](check5/ablation-locked.json) | 20/20 | 20/20 | 10/10 | 0/30 |
| [Challenge, local hybrid](check5/ablation-challenge.json) | 8/8 | 8/8 | 4/4 | 0/12 |
| [Three other label series, offline rules](check5/transfer-retest.json) | 9/9 | 9/9 | 6/6 | 0/15 |

Adaptive retrieval covered all required groups in the first five blocks in both primary cohorts. The ten regression inquiry references ranked first eight times, second once and third once. Their MRR@5 is 0.88333. The four challenge inquiry references all ranked first. The regression set allows multiple correct IDs for some questions, giving mean observed ID precision 0.248 against a maximum of 0.252. The challenge set has one annotated ID among five results for every question. Its observed 0.200 equals its maximum.

The [original transfer pass](../evals/transfer/first-pass.json) found 21/24 references and supplied strict proof for 5/9 supported cases. Those misses informed later changes. All eight label series are now seen. Preserve the first run and report retests separately.

The isolated v4 Qwen 2.5 1.5B run incorrectly accepted 20/20 regression distortions and 7/8 challenge distortions. The application requires source and tuple checks even with a model attached. No model weights were trained or changed. The gains below come from claim parsing and verification.

### Package wording experiment

Two fully matched forms now cover counts before the container and containers before the product code. The two expressions share the same count span for interpretation and correction. The code stays unchanged even when its final digits match the wrong count. Extra clauses, unsupported units and ambiguous quantities still prevent a pass.

The [case generator](../evals/pack_forms.py) checks a fixed catalogue of 23 presentations against the pinned source rows. Each form produces one supported statement, one wrong count and one container swap. The exact score requires a matching action, reason, full span, source offsets and appropriate correction or abstention.

| Configuration | Supported | Count mismatch with exact edit | Container mismatch | Unsafe passes |
|---|---:|---:|---:|---:|
| [v2.3 rules](check5/forms-before.json) | 0/46 | 0/46 | 0/46 | 0/92 |
| [v2.3 hybrid](check5/forms-hybrid-before.json) | 0/46 | 0/46 | 0/46 | 0/92 |
| [v2.4 rules](check5/forms.json) | 46/46 | 46/46 | 46/46 | 0/92 |
| [v2.4 hybrid](check5/forms-hybrid.json) | 46/46 | 46/46 | 46/46 | 0/92 |

The earlier parser held the unfamiliar phrasings generically. Each hybrid pass made 276 local calls with zero repairs. The 138 generated variations share templates and underlying rows. They measure a targeted regression, with no independent ground truth or clinical review.

## End-to-end observations

[Chromium run](check5/latency.json) · two fresh SQLite workspaces · 25 inputs each · one first-use and three warm passes · 200/200 expected outcomes. Each pass included five inquiries. The table covers warm promotional drafts only, from click through rendering. The hybrid endpoint was already running. These durations include queueing and polling on this machine.

| Configuration | Attempts | Queue p95 | Worker p95 | Browser p50 | Browser p95 |
|---|---:|---:|---:|---:|---:|
| Offline rules | 60 | 33.92 ms | 5.67 ms | 346.0 ms | 379.4 ms |
| Local hybrid | 60 | 31.54 ms | 997.93 ms | 947.4 ms | 1,264 ms |

A separate 30-attempt A20 journey per mode produced 60 expected holds. The medians were 442.52 ms and 1,475.78 ms under concurrent local load. These repeated A20 probes use a different input mix. The demo capture verified 16 matching audit digests across CSV and JSON. Both cohort views opened the timing and wording details at 360, 390 and 1,440 pixels without browser errors or page overflow.

## Release verification

The full [coverage run](check5/coverage.txt) passed 205 tests with 85.5% statement coverage and 75.9% branch coverage. Ruff passed both checks and mypy passed on 56 source files. The clean local clone at `d8d5ffc` installed from the locked dependency cache, passed 197 offline tests and excluded eight PostgreSQL or dense-search tests. Those eight passed in the full run. Six PostgreSQL checks also passed with a separate graph connection configured. Seed, preflight, MCP reads, an out-of-scope refusal, the benchmark gate and standalone audit replay passed. The 200-page stress fixture changed one of 2,000 blocks.

The [local security review](SECURITY_CHECKS.md) covered all nine POST routes, role and tenant boundaries, protected XML parsing, escaped output, log canaries, ledger permissions and tamper detection. A hidden-character regression now screens both joined and separated representations without altering source offsets. Zero of nine scripted adversarial answers reached review. This is a scoped developer check. The [publication gate](PREPUSH.md) scans reachable history, the index and nonignored files. It preserves explicitly reviewed synthetic media and local examples by digest. Review historical author metadata before sharing.

The [Trivy 0.77.0 record](check5/trivy.json) retains 53 high-severity package findings across 16 vulnerability IDs in the Debian layer. No critical findings or listed fixes were returned by the 29 December database. The Python layer and lockfile had zero high or critical findings. Unresolved operating-system risk remains. Keep the stack local and re-scan before release. The scan covers the application image and Python lockfile only.

The Docker run used a local emulated Linux guest, Compose and PostgreSQL with pgvector. The application ran as UID 10001. Two migration passes reached `0001_workbench`. The broken candidate exited with code 42. The original image recovered read-only service in 95 seconds. The ledger survived the return to writes. This is a controlled rehearsal on synthetic data.

The first paired restore matched three threads but Compose expected a completed migration service when starting the API again. Migrations had run in disposable containers. The [corrected procedure](../deploy/RESTORE.md) restarts the original API and worker without triggering dependencies. The [SQL replay test](../tests/integration/test_ledger.py) also verifies that a conflicting graph receipt cannot acknowledge a pending decision. A fresh saver replays the SQL decision and duplicate delivery leaves the audit head unchanged.

On the [second restore](check5/recovery.txt), both fresh targets matched the original counts and row digests for 20 application and four graph tables. Three review IDs matched three checkpoint threads. The graph owner could connect to the restored checkpoint database and the application role could not. The destructive downgrade was refused. Both databases and A20 sequence 7 still matched after that refusal. The Trivy image configuration was checked against the exported OCI index, platform manifest and 16 layer digests. This exercise used existing cluster roles and a quiescent training stack. It does not demonstrate a production failover.

See the [verification summary](check5/verification.json) for exact denominators. On a fresh checkout of `v0.5.0-checkpoint5`, run `sha256sum -c docs/check5/SHA256SUMS` from the repository root with a compatible checksum utility. This [digest list](check5/SHA256SUMS) identifies the evidence, release media and configuration at this checkpoint. Keep a trusted copy separately.

## Reproduction

Use the [README](../README.md) for setup. The following examples use a POSIX shell and a fresh output directory. The ONNX weights and the [pinned local model](MODEL.md) must already be available. Only the hybrid and local model commands use the loopback endpoint.

```sh
mkdir -p tmp/recheck
uv run python -m evals.verify_evidence
uv run python -m evals.pack_forms --output tmp/recheck/forms.json
uv run python -m evals.pack_forms --hybrid --output tmp/recheck/forms-hybrid.json
for cohort in locked challenge; do
  SEARCH_BACKEND=onnx uv run python -m app.cli evaluate --set "$cohort" --modes adaptive,bm25,rrf,dense --repeats 3 --output "tmp/recheck/rank-$cohort.json"
  uv run python -m evals.ablation --set "$cohort" --retrieval adaptive --output "tmp/recheck/ablation-$cohort.json"
done
uv run python -m evals.gate tmp/recheck/rank-locked.json
SEARCH_BACKEND=onnx uv run python -m app.cli evaluate --set locked --modes dense,rrf,bm25,adaptive --repeats 3 --output tmp/recheck/reverse.json
SEARCH_BACKEND=onnx uv run python -m evals.transfer_eval --output tmp/recheck/transfer.json
uv run python -m evals.latency --local-model --output tmp/recheck/latency.json
uv run python -m evals.journey --attempts 30 --output tmp/recheck/journey.json
uv run python -m evals.journey --attempts 30 --local-model --output tmp/recheck/journey-model.json
```

The verifier recomputes metrics, group ranks, timing coverage and percentiles from retained observations. [The reverse-order test](../tests/test_evidence.py) checks the second process separately. Older reports retain fewer timing samples. Saved model flags alone cannot reproduce an inference. Rerun the model when behavioral verification is needed.
