# Checkpoint 4 · 29 December 2026

Paused near the requested 98% usage limit. Read [project context](PROJECT_CONTEXT.md) and [checkpoint 4](docs/CHECKPOINT4.md) first. Local implementation 3c372c5. No publication, hosted CI, paid calls, peer or clinical validation. The preview on http://127.0.0.1:8000 uses .data/checkpoint4.db. The local model server, PostgreSQL and disposable Docker VM were stopped after verification.

## Verified

- 168/168 tests, Ruff, mypy, 85% statements and 75% branches. A browser role-switch timeout was fixed with explicit navigation synchronization. Three consecutive browser checks and the full rerun passed. A clean clone passed 161 offline tests, with seven environment-specific tests excluded there.
- Added audit bundles, access controls, field ranking, additional table evidence, 24 frozen transfer cases and four controlled prompt comparisons. Strict support was 5/9 on first use and 9/9 on seen retest. The model alone still accepts distorted statements. Keep mandatory deterministic verification.
- Updated Performance, video and release PDF. Two migrations, non-root containers, rollback, restore and downgrade refusal passed. The rebuilt image has 53 unresolved high findings. Retain the reports and re-scan before release.

## Resume

1. Run git status and uv run python -m evals.verify_evidence. Use the runbook and setup notes for local tests. Ignored tmp/check4 holds raw runs, captures and the image archive. The VM launcher remains under tmp/check3/vm.
2. Prioritize genuinely independent evaluation, better model discrimination and separating first-use embedding costs from warm graph timings. Preserve the frozen transfer artifacts. Never reuse these examples as unseen.
3. Keep hosted Actions and publication pending until authorized. The consent-based peer kit has no participants yet. Record only real feedback and follow-up observations.
