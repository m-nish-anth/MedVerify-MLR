# Workflow and design decisions

## Evidence contract

1. An opaque server-side session supplies tenant, actor and role. Mutations require an Idempotency-Key and X-CSRF-Token. The first request to GET /v1/session establishes a loopback demo session. The JSON body includes the CSRF value. A reused mutation key with different command content fails. Review decisions and patch confirmations also require the quoted If-Match returned on claim or preview.
2. A synthetic declaration and bounded input checks precede storage. Personal data is rejected heuristically. A detected safety or quality concern routes only a case reference to the separate queue. Do not enter real records. This detector cannot reliably discover every possible disclosure.
3. A job pins one document revision and active source generation. A source mismatch holds before search. The worker leases jobs, checks the immutable source manifest and submits the selected paragraphs to the graph. The analysis thread has a result deadline. Late results cannot reach the ledger. An adapter that ignores cancellation can occupy one of four bounded slots until it exits.
4. Closed grammars split checkable claims. The optional structured model may dispute candidates. The server owns exact quotation slicing, qualification, identifier binding and final policy. A completed job can still have insufficient evidence. A failed job has no positive verification. Source instructions have no access to mutation tools.
5. A reviewer claims a short lease and gives a reason. SQL commits receipt, event, head and outbox together. A separate resumable LangGraph interrupt stores only identifiers. A replay loads the durable receipt. The database remains authoritative if the process dies between commit and checkpoint.
6. An accepted preview compares the source generation, old body hash, author, expiry and revision. The server verifies exactly one changed body, preserves order and styles, invalidates obsolete checks and queues referenced paragraphs. Undo writes a new revision. A simulated source successor advances a generation of the same archived bytes.

## Decisions to revisit

| Decision | Basis | Revisit when |
|---|---|---|
| Default to BM25 | Highest measured coverage and Recall@5 | An independently reviewed paraphrase set favors fusion |
| Hold unknown wording | A correct quotation can still belong to another code | A new relation has an explicit proof rule and negative tests |
| Restrict MCP to reads | Findings must survive replay with actor authority | Never delegate a review command to a model |
| Separate event counts | Aggregate reports cannot validate a label claim | Keep the boundary even if the adapter changes |
| Keep the draft structured | Exact body equality is testable | Rich import has a tested preservation contract |

The reusable editing primitive lives in `review/patch.py`. It accepts plain text and structural dependencies, so the same checks can control a contract paragraph. A contract-specific validator would need a lawyer's rule for definitions and cross-references. Never apply the product-code validator to another domain.

## Proxy test and feedback

An observed human baseline is pending. The automated walkthrough verifies both the identifier and count are visible in a single row and the selected draft number is marked. It also verifies the clipboard and stale badge. This is a developer self-test only. Use the [peer protocol](PEER_TEST.md) to capture real feedback before claiming improved reviewer time.
