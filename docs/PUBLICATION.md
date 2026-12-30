# Verification after Build 5

The [five releases](https://github.com/m-nish-anth/MedVerify-MLR/releases) use synthetic drafts and public label snapshots. Developers wrote the labels, inspected the failures and ran the tests. There have been no independent peer sessions. Nothing here establishes clinical performance, regulatory approval or production readiness.

## Which version produced a number?

Use [the build history](../CHANGELOG.md) to identify the experiment and [the commit map](COMMIT_MAP.md) to translate a recorded source ID into a GitHub commit. Build 5 measured application revision `0921b53` with additional checks at `d8d5ffc`. The tag includes the subsequent restore fix and handoff at `b742826`. The date on the original form's footer belongs to the guide template. The run date is in the form's build field. The original PDF stays with its measured build. The release page carries the updated record separately.

The local source archive retains four versions of a demonstration. They were excluded before the public Git database was created. Links to them were removed and the affected checksums were recalculated. The public [Build 5 manifest](check5/SHA256SUMS) covers 34 files, compared with 35 in the local archive. To check it, use a fresh checkout of `v0.5.0-checkpoint5` and run `sha256sum -c docs/check5/SHA256SUMS` from the root. Later maintenance may change files on the default branch.

## Checks added after the tag

| Check | Result |
| --- | --- |
| Full local suite | 213 passed, 85.4% statement and 75.7% branch coverage |
| Separate publishing checkout with sockets restricted | 205 passed, eight environment-dependent tests deselected |
| PostgreSQL with the graph database connected | Six passed. Five are in [test_postgres.py](../tests/integration/test_postgres.py) and the pool and session leak check is in [test_ledger.py](../tests/integration/test_ledger.py). |
| Static checks and saved evidence | Ruff, format check, mypy, evidence reconciliation and the offline evaluation gate passed. |
| Hosted verification | [See the jobs for the exact commit](https://github.com/m-nish-anth/MedVerify-MLR/actions/workflows/verify.yml). Historical offline results exclude hosted CI. |

- [API boundaries](../tests/integration/test_security.py) cover the private documentation, schema and OAuth redirect routes. They return 404. Early 403 and 413 responses now receive the same security and request tracking headers. Only the successful local Swagger page needs an exception to the content security policy.
- [A20](../tests/integration/test_http.py) verifies the exact paragraph change, 19 preserved neighbors, the three recheck IDs and rejection of a stale edit with HTTP 412.
- [Release evidence](../tests/test_release_record.py) links the PDF to the dataset, prompt, rankings, decisions and browser observations. For COZAAR-D3 the standalone model accepted a unit mismatch. The hybrid held the claim with reason `UNIT_MISMATCH`. A human still decides what happens next.

## Denominators and limits

**Two values round to 0.883.** Build 2 measured Ragas faithfulness on 15 summaries with the baseline and obtained 0.850 with adaptive search. Build 5 measured the mean reciprocal rank of inquiry evidence on ten questions. Eight hits at rank one, one at rank two and one at rank three yield 0.88333. These metrics measure different things.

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
