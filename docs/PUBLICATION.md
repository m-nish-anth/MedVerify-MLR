# Verification after Build 5

The [five checkpoint releases](https://github.com/m-nish-anth/MedVerify-MLR/releases) use synthetic drafts and public label snapshots. Developers wrote the labels, inspected the failures and ran the tests. There have been no independent peer sessions. Nothing here establishes clinical performance, regulatory approval or production readiness.

## Which version produced a number?

Use [the build history](../CHANGELOG.md) to identify the experiment and [the commit map](COMMIT_MAP.md) to translate a recorded source ID into a GitHub commit. Build 5 measured application revision `0921b53` with additional checks at `d8d5ffc`. The tag includes the subsequent restore fix and handoff at `b742826`. The date on the original form's footer belongs to the guide template. The run date is in the form's build field. The original PDF stays with its measured build. The release page carries the updated record separately.

The local source archive retains four versions of a demonstration. They were excluded before the public Git database was created. Links to them were removed and the affected checksums were recalculated. The public [Build 5 manifest](check5/SHA256SUMS) covers 34 files, compared with 35 in the local archive. To check it, use a fresh checkout of `v0.5.0-checkpoint5` and run `sha256sum -c docs/check5/SHA256SUMS` from the root. Later maintenance may change files on the default branch.

## Checks added after the tag

| Check | Result |
| --- | --- |
| Full local suite after worker fixes | 218 passed, 85.8% statement and 75.8% branch coverage |
| Separate publishing checkout with sockets restricted | 210 passed, eight environment-dependent tests deselected |
| PostgreSQL with the graph database connected | Six passed. Five are in [test_postgres.py](../tests/integration/test_postgres.py) and the pool and session leak check is in [test_ledger.py](../tests/integration/test_ledger.py). |
| Static checks and saved evidence | Ruff, format check, mypy, evidence reconciliation and the offline evaluation gate passed. |
| Hosted verification | [All three jobs passed at 4b85cb5](https://github.com/m-nish-anth/MedVerify-MLR/actions/runs/52648211289). The hosted results apply to this maintenance commit. |

- [API boundaries](../tests/integration/test_security.py) cover the private documentation, schema and OAuth redirect routes. They return 404. Early 403 and 413 responses now receive the same security and request tracking headers. Only the successful local Swagger page needs an exception to the content security policy.
- [A20](../tests/integration/test_http.py) verifies the exact paragraph change, 19 preserved neighbors, the three recheck IDs and rejection of a stale edit with HTTP 412.
- [Release evidence](../tests/test_release_record.py) links the PDF to the dataset, prompt, rankings, decisions and browser observations. For COZAAR-D3 the standalone model accepted a unit mismatch. The hybrid held the claim with reason `UNIT_MISMATCH`. A human still decides what happens next.

## What the first hosted run found

The [first run](https://github.com/m-nish-anth/MedVerify-MLR/actions/runs/52647435613) passed the offline job and failed the integration and container jobs. The [correction](https://github.com/m-nish-anth/MedVerify-MLR/commit/4b85cb5d2c6ac35e3e8addcacfcbd2f72f27e84e) preserved the original test assertions, lock timeout and scan gates. Use this revision or a later verified revision for Compose.

1. **Concurrent startup.** On an empty checkpoint database, one worker built indexes while the other waited on an advisory lock. The waiting query retained a snapshot that blocked index creation. A fresh schema reproduced the timeout locally. Each unsuccessful attempt now ends its transaction before waiting. The winning worker retains its transaction through replay. The [integration job](https://github.com/m-nish-anth/MedVerify-MLR/actions/runs/52648211289/job/162926705668) passed two MiniLM tests, the transfer comparison, the retrieval gate and six PostgreSQL tests.
2. **Worker readiness.** Compose waited for a worker with its health check disabled. The worker now updates a file on its own temporary filesystem after a completed poll, including an idle or read-only cycle. The probe rejects a missing file and one older than 90 seconds. It measures progress through the loop. The smoke test separately checks the result and audit trail.
3. **Recovery.** In the [container job](https://github.com/m-nish-anth/MedVerify-MLR/actions/runs/52648211289/job/162926705587), the candidate exited with code 42 as intended. The read-only API recovered in eight seconds. Both database dumps passed their checksums. Three restored review threads, row digests and the A20 audit head matched. Trivy found 53 high findings across 16 vulnerability IDs, zero critical findings and zero listed fixes in the image. The Python lockfile had no high or critical findings.
4. **Offline startup.** The [hosted offline job](https://github.com/m-nish-anth/MedVerify-MLR/actions/runs/52648211289/job/162926705303) passed 210 tests. A fresh clone also started the fixture demo from cached dependencies with outbound connections restricted to loopback. The smoke test verified authorization, a retried request, the expected A20 hold and the ledger.

The [updated form](https://github.com/m-nish-anth/MedVerify-MLR/releases/download/v0.5.0-checkpoint5/MedVerify-MLR-Build-5-verified.pdf) keeps the historical measurements and identifies the later CI revision. All 21 fields were read back against the form widgets and checked for visual fit. The original tagged PDF reflects the earlier state of verification.

## Denominators and limits

**Two values round to 0.883.** Build 2 measured Ragas faithfulness of 0.883 on 15 baseline summaries and 0.850 on 15 with adaptive search. Build 5 measured the mean reciprocal rank of inquiry evidence on ten questions. Eight hits at rank one, one at rank two and one at rank three yield 0.88333. These metrics measure different things.

**The reference lists are sparse.** In the 50-case regression set the top five results contained 62 annotated IDs in 250 slots. At most 63 such IDs could fit across these cases. In the 20-case challenge the result was 20 of a possible 20 in 100 slots. Missing annotations do not establish that other passages are irrelevant. Preserve the [first use on three additional series](../evals/transfer/first-pass.json) separately from the [retest after fixes](check4/transfer-retest.json).

**Security findings have dates.** The Build 5 [image report](check5/trivy.json) counted 53 high findings across 16 Debian vulnerability IDs, zero critical findings and no fixes listed at scan time. Recheck the image and lockfile against a current database before any deployment. The [restore drill](check5/recovery.txt) stopped writes and reused cluster roles. It provides no evidence of live failover.

## Before a push

Start in a full clone of the public repository. Follow the [scanner setup](PREPUSH.md) for Gitleaks. The updated gate reads PDF metadata, widgets and Git headers, reports address counts without printing addresses and rejects recordings even if allowed in the local archive. The archive's separate media audit uses ffprobe. Review identity changes independently.

```sh
uv sync --frozen
uv run --offline python -m evals.verify_evidence
uv run --offline python -m tools.prepush --no-video
git diff --check
git status --short
```

Repeat the gate after committing and tagging. Keep model weights, credentials, private drafts, databases, recordings and recovery backups outside Git and release assets.
