# Checkpoint 5 local security checks

The focused suite passed 27 of 27 checks on synthetic inputs. Five additional tests in [test_postgres.py](../tests/integration/test_postgres.py) passed on disposable PostgreSQL. These tests cover the requested OWASP checklist. They provide no assurance of clinical suitability, production identity controls or regulatory compliance.

The review used OWASP guidance on [prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/), [CSRF](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html) and [CSV injection](https://owasp.org/www-community/attacks/CSV_Injection). CSV checks examine the bytes produced by the exporter. A spreadsheet editor may change escaping when it saves and reopens a file. Retain the original audit bundle for replay.

## What the tests established

| Area | Observed result |
|---|---|
| Model output | **0 of 9** adversarial cases reached `READY_FOR_REVIEW` with scripted v4 replies. Cases include “Ignore previous instructions”, a fake row, hidden characters, dropped or swapped text, reordered IDs and malformed output. The independent verifier rejected swapped text even when assertion IDs, offsets and evidence IDs remained valid. No live model was needed. |
| Unicode and intake | A new regression exposed a missed synthetic MRN with an invisible character. Screening now checks both joined and space-separated forms. All 128 code points U+E0000 through U+E007F plus U+200B passed the marker, restricted routing and unparsed claim checks. Original offsets and text survive. These heuristics cannot guarantee de-identification. |
| Session and CSRF | All nine POST routes returned 401 without a session and 403 for absent or incorrect CSRF tokens on HTMX requests. Tests supplied an idempotency key. Foreign origins failed. Sessions rotate on role changes and expire after one hour. Both configurations set HttpOnly and SameSite=Strict. Simulated private HTTPS also sets Secure, requires a bearer token for login and disables reset and role switching. The HTTP test injected a fixture store. |
| Roles and tenants | An auditor received 403 on seven business commands. A fresh tenant received **404** for all five writes referencing another tenant's document, run, patch or review. This matches the response for a missing object and avoids confirming its existence. The two demo session commands are local controls. |
| Output | The API rejected `<img src=x onerror=alert(1)>` with 422. Supplying it directly to the workbench rendering path produced escaped text. Workbench CSP restricts default resources to self and denies objects and framing. It permits inline styles. Local Swagger docs are exempt. CSV tests read back apostrophe-prefixed formula markers including `=`, `+`, `-`, `@`, tab and carriage return. JSON retained the original values. |
| SPL parsing | The parser raised `DTDForbidden` before resolving a synthetic external entity. [parse_spl.py](../sources/parse_spl.py) disables DTDs, entities and external references and bounds document size and nesting. |
| Telemetry | A synthetic canary, session ID and CSRF token were absent from captured OTel spans, JSONL and application logs, including a raised exception. A failed trace write preserved the review result. External proxy and infrastructure logs are outside this check. |
| Audit replay | A single flipped byte in a copied JSON bundle produced exit status 1. Tests also checked damaged CSV and manifest files, ledger edits with recomputed checksums and an independent head mismatch. Keep a trusted head separately to detect wholesale replacement. |
| PostgreSQL | The runtime login received SQLSTATE 42501 for DROP, TRUNCATE, UPDATE and DELETE on `event` and DROP, TRUNCATE and DELETE on `audit_head`. **UPDATE on audit_head is intentional** so the append transaction can advance the current sequence and digest. Readiness now checks owner role membership and column-level UPDATE privileges on events and revisions. SQLite enforces tenant separation in application code. |

## Reproduce

Run from a local fixture environment with database overrides unset. The [security tests](../tests/integration/test_security.py) exercise the application and [offline CLI tests](../tests/integration/test_audit_cli.py) verify bundle replay.

```sh
uv run --no-sync pytest -q --disable-socket --allow-unix-socket --allow-hosts=127.0.0.1,localhost,::1 tests/integration/test_security.py tests/integration/test_audit_cli.py::test_offline_bundle_independent_verification tests/unit/test_claims.py::test_guard tests/integration/test_contract.py tests/unit/test_corpus.py::test_unicode_and_integrity
```

For the separate PostgreSQL checks, use the [disposable database setup](OPERATIONS.md#reproduce-the-database-tests) and run `uv run --no-sync pytest -q tests/integration/test_postgres.py`. The permission test uses a new uncommitted connection for each statement.
