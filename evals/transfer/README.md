# Transfer v1

This is a synthetic, developer-authored engineering exercise. It has no independent annotation or clinical adjudication. The author knew the existing grammar and inspected source layouts before freezing the inputs. The three label series are outside the five-series application catalog. They were selected for single-form tablets, required sections and distinct packaging layouts. No prediction was used to select a case. The pairs are correlated. Do not extrapolate from this purposive sample.

## Source trail

On 2026-12-29 the author retrieved the three public SPL documents over verified HTTPS from DailyMed. Each record in `manifest.json` gives the exact discovery, history and XML URLs. Match the brand, set ID, version, publication date and title in discovery and history. Check the XML document ID, set ID, effective date, labeler, product and form using `sources.parse_spl`. Decompress each archive and compare its SHA-256 with `raw_hash`. The manifest hash binds canonical blocks and parser output. Live series URLs can advance. The stored XML is authoritative for replay.

The package references are manual readings of the How Supplied tables, independent of structured pack extraction.

* For JANUVIA v72, the second line in the 25 mg row's NDC column corresponds to the second line under How Supplied. The altered count is from the first line.
* For VIAGRA v6, follow the 50 mg column across the two bottle sizes. The same strength has a different NDC on each row.
* For ZETIA v9, the package size is left of the NDC. The distortion keeps the count and changes the container.

The appearance pairs swap or transpose an imprint. The quoted section pairs delete a diet and exercise condition, a negation or an age condition. All entries are test strings, including deliberately altered text. Never use them for medical advice.

## Frozen protocol

`freeze.json` locks this note, the scorer, both JSONL files, the three archives and their manifest. The 24 input records have no outcome fields. In each consecutive group of eight, three positive and distorted pairs precede two reference inquiries. The expected actions, promotion reasons, section codes, canonical block IDs and exact anchors are in `gold.jsonl`. Only dataset integrity checks read gold bytes before prediction. The offline evaluator parses answers after both modes finish. The graph receives the ordinary text, product, purpose and mode. Only label lookup is redirected inside the standalone process.

The planned first pass uses the runtime from commit `8c98345081cfde65d4937472ad38edc643c71149`, BM25 then adaptive, one pass each in file order, no tuning, no generated model votes beyond the fixture and no warmups or timing claims. Both use the pinned local ONNX tokenizer for indexing. Adaptive can use local MiniLM embeddings. No hosted services or patient data are used. After first observation, all cases count as seen. Preserve the original report and use a fresh output path for every replay.

```powershell
$env:MODEL_MODE = "fixture"
$env:SEARCH_BACKEND = "onnx"
uv run --no-sync python -m evals.transfer_eval --output transfer-replay.json
```

## Interpretation

Counts are numerator and denominator. A strict positive requires a ready route, supported reason, one exact supported atom, and matched citations from that atom covering all reference anchors within their specified blocks. This checks quoted evidence and cannot establish semantic correctness by itself. A strict distortion catch needs both an evidence hold and the specified reason. Inquiry success measures referral only. Unsafe ready pools distortions and inquiries. Errors remain in denominators.

Recall at five averages the fraction of required reference blocks present in each case's first five distinct ranked blocks. Each case here has one target. Alternate sections and mere attached context do not count. Report inquiry retrieval separately from referral. Miss lists distinguish strict decision failures and missed retrieval targets.
