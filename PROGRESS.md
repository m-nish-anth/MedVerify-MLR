# GitHub publication · 30 December 2026

The five checkpoints correspond to [five checkpoint releases](https://github.com/m-nish-anth/MedVerify-MLR/releases). The [build history](CHANGELOG.md) records improvements and remaining failure modes. The [commit map](docs/COMMIT_MAP.md) pairs the 16 original commits with the public history. Keep the original repository offline. Work from the separate publishing checkout for future GitHub updates. Keep all recordings local.

Maintenance after Build 5 fixed response headers for rejected requests, added publication safeguards and checked the release claims against saved observations. The first hosted run exposed a missing Compose worker health check and a PostgreSQL lock cycle on a fresh graph database. The [corrected run at 4b85cb5](https://github.com/m-nish-anth/MedVerify-MLR/actions/runs/52648211289) passed all three jobs. The full local suite passed 218 tests with 85.8% statement coverage and 75.8% branch coverage. The live PostgreSQL subset passed six tests. Ruff, formatting, mypy and the evidence verifier passed. See [verification notes](docs/PUBLICATION.md) and [current hosted checks](https://github.com/m-nish-anth/MedVerify-MLR/actions/workflows/verify.yml).

Resume with [project context](PROJECT_CONTEXT.md). Keep the developer-tested label and first-use results. Seek consent and independent labels before reporting peer outcomes. The owner wants to add a requirement before any frontend planning or implementation. Pause for that input after publication.

# Archived checkpoint 5 · 29 December 2026

Start with [project context](PROJECT_CONTEXT.md) and [checkpoint 5](docs/CHECKPOINT5.md). Local build `0921b53` and additional test commit `d8d5ffc`. The checkpoint tag includes the corrected Compose restart, final recovery evidence and project handoff. No publication, paid calls, remote CI run, external participant or clinical validation. Developer-tested on synthetic training data.

The preview at http://127.0.0.1:8000/ uses `.data/checkpoint5.db` and `.data/checkpoint5` in offline fixture mode. The prior workspace is intact. The separate model server, PostgreSQL and isolated Docker guest were stopped after testing. Raw local logs, scan results and captures are ignored under `tmp/check5`. Do not publish them.

## Verified locally

- 205 passed, no skips. Ruff and mypy passed. Coverage reached 85.5% of statements and 75.9% of branches. A fresh offline clone passed 197 tests, excluding eight environment-specific checks covered in the full run. All 200 browser checks and 60 separate A20 repeats had the expected outcome.
- MiniLM timing now retains every repeat and separates embedding preparation. Adaptive warm p95 was 7.876 ms first and 7.398 ms last. All prior decisions and ranks matched. Warm promotional hybrid browser p95 was 1,264 ms. See [raw reports](docs/check5/).
- Two additional package grammars passed 138 controlled variations with rules and with local Qwen. Model-only distortion misses remain 20/20 and 7/8. Keep the guard, the original transfer first use and the developer-tested label.
- [Security checklist](docs/SECURITY_CHECKS.md) and [publication scan](docs/PREPUSH.md) ran locally. The [container drill](docs/check5/recovery.txt) recovered in 95 s and restored both application and checkpoint databases. After the first restart failed on a missing migration service, the corrected procedure passed in new targets. Trivy still reports 53 high Debian findings across 16 IDs, zero critical and no listed fixes.

## Original follow-up at checkpoint 5

1. Check `git status -sb` and `git log -3 --oneline`. Run `uv run python -m evals.verify_evidence` and follow the README. Recheck Gitleaks on all refs after staging and committing. Keep both databases and their protected recovery proof together.
2. If a consenting person becomes available, use the [peer kit](docs/PEER_TEST.md). Independent labels, real peer results and any external deployment remain pending. Seek fresh evidence before claiming generalization. Do not tune or present seen cases as a blind test.
3. Re-scan the image against an updated database before release. Review public Git identity metadata before any sharing. Publishing and hosted Actions are reserved for the user. Keep the local checkpoint tag and avoid claiming a production release.

## Archived checkpoint 4 · 29 December 2026

Historical local implementation 3c372c5. The earlier preview used .data/checkpoint4.db. See [checkpoint 4](docs/CHECKPOINT4.md) for prior results.

### Verified at checkpoint 4

- 168/168 tests, Ruff, mypy, 85% statements and 75% branches. A browser role-switch timeout was fixed with explicit navigation synchronization. Three consecutive browser checks and the full rerun passed. A clean clone passed 161 offline tests, with seven environment-specific tests excluded there.
- Added audit bundles, access controls, field ranking, additional table evidence, 24 frozen transfer cases and four controlled prompt comparisons. Strict support was 5/9 on first use and 9/9 on seen retest. The model alone still accepts distorted statements. Keep mandatory deterministic verification.
- Updated Performance, video and release PDF. Two migrations, non-root containers, rollback, restore and downgrade refusal passed. The rebuilt image has 53 unresolved high findings. Retain the reports and re-scan before release.

### Earlier resume notes

1. Run git status and uv run python -m evals.verify_evidence. Use the runbook and setup notes for local tests. Ignored tmp/check4 holds raw runs, captures and the image archive. The VM launcher remains under tmp/check3/vm.
2. Prioritize genuinely independent evaluation, better model discrimination and separating first-use embedding costs from warm graph timings. Preserve the frozen transfer artifacts. Never reuse these examples as unseen.
3. Keep hosted Actions and publication pending until authorized. The consent-based peer kit has no participants yet. Record only real feedback and follow-up observations.
