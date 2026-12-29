# Retrieval diagnosis and adaptive ranking

These are **seen developer regressions** on the same five pinned labels. We inspected errors before changing the engine. The [original results](locked.json) and [scoring rules](EVALUATION.md) explain how evidence groups differ from review dispositions. Each mode below ran with the same evidence-v2 validator and fixture model. Dense search used the cached MiniLM ONNX model and exact cosine ranking.

| Mode | Dev cases correct | Recall@5 on 50 | All groups hit | Supported READY | READY with required evidence | Distortion reason correct | Scope referral |
|---|---:|---:|---:|---:|---:|---:|---:|
| BM25 | 10/10 | 84% | 42/50 | 20/20 | 16/20 | 17/20 | 10/10 |
| Dense | 6/10 | 37% | 18/50 | 15/20 | 9/20 | 12/20 | 10/10 |
| Original RRF | 7/10 | 55% | 27/50 | 19/20 | 10/20 | 16/20 | 10/10 |
| Adaptive with ONNX available | 10/10 | 94% | 47/50 | 20/20 | 20/20 | 20/20 | 10/10 |
| Adaptive offline, no embeddings | 10/10 | 94% | 47/50 | 20/20 | 20/20 | 20/20 | 10/10 |

Every mode had zero unsafe READY outcomes among 30 challenges. Adaptive improved Recall@5 by 10 percentage points over BM25 and 39 over RRF. Its three misses were NORVASC-O1, LIPITOR-O1 and ZOCOR-O1. Their generic fictional inquiries retrieved indications context and went to staff, but missed the specific reference passages. Referral is a routing policy. The set provides no independent evidence of clinical accuracy or incremental benefit from dense search.

## The original seven BM25 misses

| Case | What happened |
|---|---|
| COZAAR-S2 | The dosage-form description ranked first. The packaging row ranked second. |
| ZOCOR-S4 | Both atoms cited dosage-form list items. Both required packaging rows were retrieved. |
| PLAVIX-S2 | The dosage-form item ranked second, the packaging paragraph eighth. |
| PLAVIX-S4 | Both atoms cited dosage-form items. The packaging paragraphs missed the combined top five. |
| COZAAR-D1 | The swapped imprint retrieved the wrong strength first. The claimed strength's imprint row was absent. |
| PLAVIX-D1 | The unrelated imprint drew in the other strength. No eligible description for the claimed strength reached validation. |
| PLAVIX-D3 | The altered unit displaced the relevant description. Validation lacked the source unit. |

All four supported cases already reached review. The failed check was citation coverage. All three distortions were held with EVIDENCE_NOT_RETRIEVED. Adaptive ranking retrieved the correct subject first, allowing the validator to report two binding mismatches and one unit mismatch.

## Why unweighted fusion lost recall

On LIPITOR-S2, the packaging row ranked first in BM25 and outside dense's first 20. Its contribution was 1/61. The winning candidate had ranks 2 and 5, scoring 1/62 + 1/65. The packaging row fell to ninth. On NORVASC-S4, one packaging paragraph fell from first to fourth, then dropped out of the combined five after interleaving atoms. On PLAVIX-S2 fusion actually helped, moving the packaging paragraph from eighth to fourth. Both BM25 and RRF found all five S1 package references.

The original lexical tokenizer already indexed both hyphenated and digit-only codes. Truncation did not explain these misses. Tokenizer truncation is disabled. Measuring the 1,670 indexed chunks including heading, qualifiers, derived codes and special tokens gave maxima of 184, 211, 183, 234 and 189 in NORVASC, LIPITOR, COZAAR, ZOCOR and PLAVIX order. All 23 package bindings retained their rows. Across other sections 46 canonical blocks had no dense chunk, including four with missing references. Oversize indivisible rows or lists remain excluded. The index now checks the full encoded input against 256 again before admitting a chunk.

## Adaptive behavior

- Within the active snapshot, match exact NDCs to indexed pack rows. For tablet descriptions, look up the numeric strength in the block body. Prefer packaging over dosage-form text. The asserted count, container, imprint or unit can still be wrong. Only the independent validator can establish a match.
- These lookups bypass embedding inference. For other queries, prefer the requested section within the candidate union. Available dense and lexical ranks contribute 0.3/(10 + rank) and 0.7/(10 + rank) respectively. Within a tier, first place in lexical alone beats sixth place in both. These weights are a design choice, with no claim of optimality.
- Absent weights or an overlength adaptive query leave BM25 active. Integrity failures still stop analysis. Each rank stores its actual path and both raw ranks where available. The result lists distinct paths. Structural candidates may have neither raw rank. Scores order candidates within a query and carry no probabilistic meaning.
- Validation checks scoped identifiers, citations, linked context, polarity and all residual clauses. Suspicious source instructions in a candidate or parent stop analysis before model use. Pattern screening is incomplete. A model cannot upgrade an unsupported judgment.

## Local replay

Use a prepared environment with cached weights for the first two comparisons. The last command works without a model cache.

```powershell
$env:MODEL_MODE = "fixture"
$env:SEARCH_BACKEND = "onnx"
uv run --no-sync python -m evals.runner --set dev --modes bm25,dense,rrf,adaptive
uv run --no-sync python -m evals.runner --set locked --modes bm25,dense,rrf,adaptive
$env:SEARCH_BACKEND = "fixture"
uv run --no-sync python -m evals.runner --set locked --modes bm25,adaptive
```
