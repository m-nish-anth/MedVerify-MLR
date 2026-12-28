# Evidence and retrieval

The [frozen manifest](../sources/data/manifest.json) identifies five public SPL snapshots, fetched on 28 December 2026 UTC. Each entry separates publication, XML effective date and retrieval. Local scope activation is a distinct database event. The [DailyMed API](https://dailymed.nlm.nih.gov/dailymed/webservices-help/v2/spls_setid_api.cfm) may now serve a newer file. Treat the bundled XML as dated test material. No claim of current approval, medical advice or authorization follows from a match.

|Series|Version|Verified package tuples|
|---|---:|---:|
|[NORVASC](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=7367289c-b0b0-466a-83e2-558e2985c29f)|10|6|
|[LIPITOR](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=a60cc18b-0631-4cf0-b021-9f52224ece65)|8|4|
|[COZAAR](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=9949448f-c3b9-44ee-94ed-c1aca8c90f39)|9|5|
|[ZOCOR](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=8f55d5de-5a4f-4a39-8c84-c53976dd6af9)|11|6|
|[PLAVIX](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=de8b0b67-eb25-4684-83b5-7ad785314227)|5|2|

Run `uv run python -m sources.dailymed` to explicitly recheck discovery, history and current XML over HTTPS. Differences stop verification. Review the diff, identity, dates and parser tests before pinning any successor separately. Never overwrite a historical snapshot to clear a pending review. Raw files and trademarks retain their original attribution.

The parser accepts only SPL XML, rejects DTDs and limits expanded bytes. Citations use NFC Unicode code points with half-open offsets. Whitespace collapses horizontally. Explicit line breaks delimit rows. Resolved table cells use a pipe separator. COZAAR joins a prefix, suffix and quantity by column. Its derived full ID is searchable but only the original cells can be cited. Unresolved layouts are quarantined. Packaging rules cover the observed schemas only. Images are outside the text index.

## Optional real embeddings

Run `uv run python -m engine.search cache` once with network access. It verifies both files from the [pinned MiniLM revision](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41). Set `SEARCH_BACKEND=onnx` for local mean-pooled, normalized 384-dimensional vectors. A first query builds that product's index in process. Keep cached files under `.cache/medverify/minilm` or set `MEDVERIFY_MODEL_DIR`. Missing weights leave a visibly labeled lexical fixture. Never score that fallback as dense retrieval.

After database migration, run `uv run python -m engine.search index` with a PostgreSQL migration URL in `MIGRATION_DATABASE_URL`. Use the restricted `DATABASE_URL` and set `SEARCH_BACKEND=pgvector` for exact cosine queries. The reader checks scoped chunk membership and text digests before ranking. A failed check requires curator intervention. Fusion uses unique branch ranks up to 20, a denominator offset of 60, and one result per parent block. Search only suggests candidates. Structural and scope checks still control disposition.
