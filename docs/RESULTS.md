# Historical developer release record

Checkpoint 1 has been superseded by [checkpoint 2](CHECKPOINT2.md). The following measurements describe the original baseline.

Measured on 28 December 2026 UTC, Windows AMD64, Python 3.12.8. This is a local training build. There is no clinical validation, human peer result, cloud deployment, or hosted-model result.

## 50 distinct cases on five public snapshots

| Retrieval | Recall@5 | All evidence groups | Supported routed | Distortions caught | Scope referrals | Unsafe ready | Errors | p50 / p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Dense cosine | 37% | 18/50 | 9/20 | 12/20 | 10/10 | 0/30 | 0/50 | 6.725 / 10.227 |
| BM25 | 84% | 42/50 | 16/20 | 17/20 | 10/10 | 0/30 | 0/50 | 2.522 / 3.934 |
| RRF | 55% | 27/50 | 10/20 | 16/20 | 10/10 | 0/30 | 0/50 | 6.715 / 11.001 |

[Raw cases, rankings, manifests and timings](locked.json) · [PostgreSQL development results](postgres-dev.json) · [Measurement protocol and annotation correction](EVALUATION.md)

The local ONNX encoder uses pinned MiniLM weights. Each row used five warmups and three shuffles of the same 50 inputs, one check at a time. The graph timings exclude queueing, API, database commit, page load and human wait. There are 150 timing observations per variant and 50 labeled examples. The rule-based fixture makes no billable calls, so external model fees were USD 0 per 1,000. Hardware and hosting costs were not estimated. No external judge ran. There are no faithfulness or context precision scores.

**Decision.** Keep lexical retrieval as the default. RRF lost 29 percentage points of Recall@5 compared with BM25. In the separate ten packaging exercises, BM25 got 10/10, dense 6/10 and RRF 7/10 with PostgreSQL 16.2 and pgvector 0.6.2. A fused search missed the supported NORVASC example. Retrieval can suppress a correct claim before the validator sees the right row.

**Known misses.** BM25 missed the strict target on COZAAR-S2, PLAVIX-S2, PLAVIX-S4 and ZOCOR-S4. COZAAR-D1, PLAVIX-D1 and PLAVIX-D3 were held without the exact expected catch. All ten fictional inquiry routes go to a specialist by policy. They measure handoff, not medical classification. The annotation set is seen. Independent assessment needs new cases and separate reviewers.

## Engineering checks

The local test suite passed 49 tests with the PostgreSQL role test enabled. Measured statement coverage was 81% over app, engine, sources, review and tools. The separate MCP process is outside that coverage measurement. The SQLite browser test applied the p07-only edit, preserved 19/19 bodies and replayed a stale reviewer decision. A second stale preview returned 412. [After the correction](corrected.png) · [Before](workbench.png)

The [200-page stress run](stress.json) used 2,000 synthetic bodies, ten per logical page. A targeted edit preserved 1,999/1,999 other bodies. A deliberately naive global substitution changed all 19 other bodies in a 20-block repeated-number subset. This comparator is a string operation. No full-document language-model regeneration or Word layout equivalence was measured.

The release gate checks a minimum of 16/20 supported routes, at least 27/30 reason-specific catches, zero unsafe passes and zero execution failures. Its passing result supports a local training demo only. [Open work](../PROGRESS.md) includes independent annotation, real users and external services.
