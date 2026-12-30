# MedVerify MLR

[![Verify MedVerify](https://github.com/m-nish-anth/MedVerify-MLR/actions/workflows/verify.yml/badge.svg?branch=main&event=push)](https://github.com/m-nish-anth/MedVerify-MLR/actions/workflows/verify.yml)

A reviewer can trace a disputed packaging claim to a versioned DailyMed row, correct one paragraph and replay the decision after a source change.

**Synthetic training only.** A label match cannot establish FDA approval, safety, effectiveness, legal compliance or permission to publish. There is no send or release action. Use fictional text without personal data.

[Releases](https://github.com/m-nish-anth/MedVerify-MLR/releases) · [Build history](CHANGELOG.md) · [Evidence and commit IDs](docs/COMMIT_MAP.md) · [Verification notes](docs/PUBLICATION.md) · [Actions](https://github.com/m-nish-anth/MedVerify-MLR/actions/workflows/verify.yml)

[Checkpoint 5](docs/CHECKPOINT5.md) · [Performance view](docs/performance.png) · [System design](docs/workflow.md) · [Peer kit](docs/PEER_TEST.md) · [Context and decisions](PROJECT_CONTEXT.md)

**Developer-tested on synthetic drafts.** On first use of three additional label series, adaptive retrieval found 21/24 references and provided strict proof for 5/9 supported claims. All nine distortions were held. After changing table handling and inquiry ranking, the same cases scored 24/24 for retrieval and 9/9 for support. Independent assessment remains pending. Qwen alone accepted all 20 regression distortions. The application requires deterministic verification.

This prototype does not establish 21 CFR Part 11 compliance. A checksum does not authenticate a signer. No validated electronic signature, trusted timestamp or independent immutable storage is provided.

**Checkpoint 5** adds package-count phrasing in both directions. The new hybrid checks passed 46 supported examples, 46 wrong counts and 46 swapped containers across 23 known presentations. The [timing evidence](docs/check5/rank-locked.json) separates 10.49 seconds of MiniLM preparation and warm-up from 150 measured adaptive graph checks with a 7.876 ms p95. Browser timings include the UI and worker and are reported separately.

```sh
uv run --frozen python -m app.cli demo
```

Install [uv](https://docs.astral.sh/uv/), run the demo command above, then open the [local-only workbench at 127.0.0.1:8000](http://127.0.0.1:8000/). Initial setup downloads the locked Python environment. The application then runs offline on SQLite with the public snapshots in Git, adaptive offline retrieval and deterministic checks. The login switcher is for a single-user loopback demo. Never expose this mode to a network.

![A20 pairs a real 300 count with a code whose row says 90](docs/workbench.png)

![Performance view showing developer evaluation results](docs/performance.png)

## What changed across five builds

| Build | What the reviewer gained | Recorded tests passed |
| --- | --- | ---: |
| [1](https://github.com/m-nish-anth/MedVerify-MLR/releases/tag/v0.1.0-checkpoint1) | A source row behind each count, one-paragraph corrections and a replayable review history | 49 |
| [2](https://github.com/m-nish-anth/MedVerify-MLR/releases/tag/v0.2.0-checkpoint2) | Product-aware retrieval, citation checks and an optional local model | 87 |
| [3](https://github.com/m-nish-anth/MedVerify-MLR/releases/tag/v0.3.0-checkpoint3) | Checks for missing inquiry evidence, constrained model output and rollback rehearsal | 111 |
| [4](https://github.com/m-nish-anth/MedVerify-MLR/releases/tag/v0.4.0-checkpoint4) | New label layouts, a preserved first-use evaluation and offline audit verification | 168 |
| [5](https://github.com/m-nish-anth/MedVerify-MLR/releases/tag/v0.5.0-checkpoint5) | More package word orders, separate startup and warm timings, paired database restore | 205 |

The [maintenance checks](docs/PUBLICATION.md) after Build 5 cover API errors, publication safeguards, worker health and concurrent PostgreSQL startup. All 218 local tests and [three hosted jobs](https://github.com/m-nish-anth/MedVerify-MLR/actions/runs/52648211289) passed. The table preserves the totals at each tag. The [updated release record](https://github.com/m-nish-anth/MedVerify-MLR/releases/download/v0.5.0-checkpoint5/MedVerify-MLR-Build-5-verified.pdf) identifies the revision that passed CI.

## Reproduce one decision

1. In A20 revision 3, compare both product codes in section 16. Expand **Retrieval trace** to inspect rankings. **Copy citation** copies the linked quotation, offsets and digest.
2. Select **Preview correction**. Compare 300 with 90, expand the 19 untouched hashes and inspect the two dependencies. **Apply and recheck** writes revision 4. An old preview must fail with HTTP 412.
3. Change the demo role to **Reviewer**, claim the case and record the reason for checking the evidence.
4. Change to **Curator**, open NORVASC, enter a reason and simulate a source refresh. Open the prior check in **Review queue** or **Audit trail**. It is stale. The original version remains available.
5. As **Author**, use **New document** to try an HCP inquiry. Switch to **Medical information** for the staff queue and optional event panel. A synthetic product complaint creates only a reference in **Safety desk**.
6. **Reset demo** starts a separate local SQLite training workspace. It leaves the previous history intact. **Export** creates a fresh training DOCX or PDF.

## Verification

```sh
uv sync --frozen
uv run playwright install chromium --only-shell
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy app review sources engine evals tools
uv run python -m app.cli seed
uv run python -m app.cli preflight
uv run python -m evals.verify_evidence
uv run python -m evals.pack_forms --output .data/pack-forms.json
uv run python -m app.cli evaluate --set locked --modes bm25,adaptive --output .data/compare-local.json
uv run python -m evals.gate .data/compare-local.json
uv run python -m app.cli stress --pages 200
uv run python -m tools.client
```

Run the MCP proof on a fresh seeded demo before simulating a refresh. PostgreSQL tests require a separate migrated test database. See [runbook](docs/runbook.md) for setup. An unconfigured dense backend is reported as unavailable in comparisons. To reproduce the real embedding experiment, first run `uv run python -m engine.search cache` to download and verify the pinned model. Set `SEARCH_BACKEND=onnx` in your environment, then run the following.

```sh
uv run python -m app.cli evaluate --set dev --modes dense,bm25,rrf
uv run python -m app.cli evaluate --set locked --modes adaptive,bm25,rrf,dense --repeats 3 --output .data/compare.json
```

## Architecture

```mermaid
flowchart LR
  A[Author] --> API[FastAPI / Jinja / HTMX]
  API --> SQL[(Documents, scopes, jobs, audit)]
  SQL --> W[Leased worker]
  L[5 immutable SPL snapshots] --> X[Canonical blocks]
  X --> R[Adaptive / BM25 / MiniLM / RRF]
  W --> G[LangGraph]
  G --> R
  R --> V[Tuple and span validator]
  V --> SQL
  API --> P[Single-block preview and apply]
  P --> SQL
  H[Reviewer] --> API
  SQL --> C[Durable review interrupt and resume]
  M[Medical staff] --> E[Isolated aggregate adapter]
```

Follow [container verification](docs/OPERATIONS.md) to build and start PostgreSQL, the API and the worker. Use a free loopback port 8000. This is a local training configuration with disposable credentials. The SQLite demo and Compose have separate histories. See the [security checks](docs/SECURITY_CHECKS.md), [pre-push gate](docs/PREPUSH.md) and [paired recovery rehearsal](deploy/RESTORE.md) before sharing or deploying this project.

[Source provenance](docs/SOURCES.md) · [Evaluation protocol](docs/EVALUATION.md) · [Ledger design](docs/PERSISTENCE.md) · [Local and private operations](docs/runbook.md) · [API contract](docs/openapi.json) · [Release checkpoint](PROGRESS.md)

The original MedVerify MLR code is available under the [MIT License](LICENSE). See [source provenance](docs/SOURCES.md) for the bundled label data.

The application bundles public label snapshots for reproducibility. The [FDA describes how current and approved labeling can differ](https://www.fda.gov/drugs/drug-approvals-and-databases/resources-information-approved-drugs). [Reported events](https://open.fda.gov/apis/drug/event/) are isolated from evidence. Frontend dependencies are vendored with their original license notices under `app/static`. No affiliation with FDA, NLM or Indegene is implied.
