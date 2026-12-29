# Checkpoint 2 · measured results

The default is adaptive retrieval with deterministic validation. All cases use public sources and synthetic drafts. No clinical, independent or production validation has taken place.

![Comparison of recorded methods](performance.png)

## Decision quality

| Cohort and method | Evidence Recall@5 | Supported routed | Required citations | Correct reason | Unsafe ready | Errors |
|---|---:|---:|---:|---:|---:|---:|
| 50 regressions, BM25 | 84% | 20/20 | 16/20 | 27/30 | 0/30 | 0/50 |
| 50 regressions, unweighted RRF | 55% | 19/20 | 10/20 | 26/30 | 0/30 | 0/50 |
| 50 regressions, adaptive | 94% | 20/20 | 20/20 | 30/30 | 0/30 | 0/50 |
| 20 new cases, adaptive first pass | 95% | 8/8 | 5/8 | 12/12 | 0/12 | 0/20 |
| Same 20 after corroboration | 95% | 8/8 | 8/8 | 12/12 | 0/12 | 0/20 |

[Regression data](locked-v2.json) · [First challenge run](challenge-v2.json) · [Retest](challenge-retest.json) · [Development examples](dev-v2.json)

A generic hold would also prevent every unsafe pass but route 0/20 supported regressions. The four original BM25 misses were alternative citations, not false holds. [Failure investigation](RETRIEVAL.md) traces LIPITOR-S2 from BM25 rank 1 to RRF rank 9. No indexed chunk exceeded MiniLM's limit. A source-aware ranker protects precise identifiers and prefers matching attributes without trusting the similarity score as proof.

The [additional cases](../evals/challenge/cases.jsonl) were frozen before scoring. They share label series with the development set. No full NDC in their inputs appears in prior inputs. Maximum token Jaccard similarity to prior inputs was 0.462. The set was authored here, without independent adjudication. On first use three supported descriptions cited packaging, while the reference required dosage forms. The revised validator retains independently matching blocks from both sections. The retest is a seen regression. One new inquiry and three original inquiries missed a requested reference passage even though the referral rule sent them to staff.

The strict first-pass score was **17/20** including those three citation misses. The **20/20** result on the same cases after the change measures regression performance.

## Real local inference

On [adaptive retrieval with prompt v3](ablation-adaptive.json) Qwen2.5 1.5B extracted 40/40 promotional spans exactly. Model-only decisions passed all 20 distortions. This experimental branch cannot write to the application. The hybrid blocked every distortion but held four valid drafts. There were 82 model calls including two repairs per model-enabled variant. Both models ran locally with zero external fees. No hosting, hardware or electricity cost is claimed. See the [earlier BM25 ablation](MODEL.md) for the separate baseline.

| Ragas 0.4.4 on 15 nonclinical summaries | Faithfulness | Reference context precision | ID precision on 50 |
|---|---:|---:|---:|
| BM25 | 0.883 | 0.789 | 0.208 |
| Adaptive | 0.850 | 0.856 | 0.236 |

The 1.5B generator and 3B judge are distinct quantized models in the same family. Both judge metrics scored all 15 S1/S2/S4 examples with packaging and appearance contexts in retrieval order. ID precision is the share of retrieved IDs matching annotated evidence. No judge score affects the workflow. A higher context score did not produce more faithful summaries. [BM25 judgments](ragas.json) · [Adaptive judgments](ragas-adaptive.json) · [ID scores](locked-precision.json)

## Operations

Chromium ran against a local SQLite A20 session, one browser at a time. From click through two animation frames after the finding appeared, [30 rule runs](journey.json) measured p50 443 ms and p95 460 ms. [10 local model runs and sanitized OpenTelemetry spans](journey-model.json) measured p50 1,475 ms and p95 1,951 ms. These are repeated observations of a single known mismatch, including browser scheduling and polling. The [openFDA smoke](openfda-smoke.json) returned five aggregate buckets on a public query. The application still defaults to no network. [PostgreSQL and container checks](OPERATIONS.md) document exact boundaries.

## Verification after the typing change

On clean commit `bb6226f`, 87/87 tests passed including five PostgreSQL and two dense checks. Ruff checked formatting on 75 files and mypy passed on 49. [Branch coverage](evidence/cp2-branch.txt) counts 2,560/3,150 statements and 689/996 branch outcomes. The combined score is 78%. New Chromium measurements on A20 gave p50/p95 of [442.57/476.50 ms for rules](evidence/cp2-journey.json) and [1,475.10/1,971.00 ms with local Qwen](evidence/cp2-journey-model.json). The original timing files above remain unchanged.

Run `uv run python -m evals.verify_evidence` to reconcile all 19 saved JSON files and check the Performance PNG. The verifier reconstructs retrieval ranks from pinned block IDs. Some earlier experiments retained only one repetition or correctness flags. Their complete timings and individual proofs cannot be recovered. See the [checkpoint 2 release sheet](../output/pdf/MedVerify_release_record.pdf).

## Reproduce

Use the [model launch instructions](MODEL.md). Set REVIEW_VERSION=v2 only for the old experiment. To select the checkpoint 2 prompt, set `$env:REVIEW_VERSION="v3"` or use the local tag `v0.2.0-checkpoint2` for the complete earlier code. Then run the commands below with the 1.5B server running. Run the judge only after fetching and serving the second model with the same launcher and the --judge option. Use PowerShell from the project root.

```powershell
uv run python -m evals.ablation --set locked --retrieval adaptive --output tmp/ablation.json
uv run python -m evals.journey --attempts 10 --local-model --output tmp/timing.json
uv run python -m evals.local_judge generate --report docs/locked-v2.json --mode adaptive --summaries tmp/summaries.json
uv run --group judge python -m evals.local_judge judge --report docs/locked-v2.json --mode adaptive --summaries tmp/summaries.json --output tmp/score.json
uv run --group judge python -m evals.local_judge ids --report docs/locked-v2.json --output tmp/ids.json
uv run python -m app.cli evaluate --set challenge --modes adaptive --output tmp/retest.json
```

The browser dashboard combines a compact public snapshot from `uv run python -m evals.dashboard` with role-scoped runtime counts. Use TRACE_FILE=.data/spans.jsonl for local timing exports. Set no external trace credentials. Previews, claim checks, reviewer decisions and version refreshes resemble common MLR tasks. There is no Vault integration or authority to approve, send or distribute.
