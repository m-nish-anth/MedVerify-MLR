# MedVerify MLR · checkpoint 3 · 29 December 2026

Paused near the requested 98% usage threshold. Local commits only. No publication, paid inference or cloud provisioning. The preview at http://127.0.0.1:8000 uses SQLite in .data/checkpoint3.db. Use `uv run --frozen python -m app.cli demo` for a standalone training session.

## Verified locally

- Clean checkpoint 2 commit bb6226f passed 87 tests, Ruff, mypy and both Chromium journeys after the typing fix. Reconciled 19 original JSON files and the chart. The local tag v0.2.0-checkpoint2 contains the refreshed PDF and 90-second recording. Older progress notes remain in Git history.
- [Checkpoint 3 results](docs/CHECKPOINT3.md) include 111 tests, 104 offline checks, the Docker Compose build, two migrations, a broken-image rollback, the Trivy report and new local Qwen and retrieval measurements. The 53 high findings have no reported fixes. Re-scan before deployment.
- Adaptive staff inquiries now retrieve all 14 requested references across two seen sets. V4 hybrid review passed both sets without repairs. The model alone remains unsuitable for making decisions. Evaluation is developer-tested only.

## Resume here

1. Run `uv run python -m evals.verify_evidence`, inspect the [recovery log](docs/evidence/recovery.txt) and [scan](docs/evidence/trivy.json), and rerun the full local suite. Ignored tmp/check3 holds local VM tooling, container archive and detailed raw scans.
2. Hosted Actions remains pending by request. Keep all work local unless the user authorizes publication. The [peer session](docs/PEER_TEST.md) is prepared with zero participants. Only record actual anonymous observations and feedback-driven changes with consent.
3. Prioritize independently adjudicated unseen examples, model-only error analysis, adversarial input and role isolation checks, and broader cold and warm timings. Keep historical reports intact. The Performance screen and video show checkpoint 2. No clinical, regulatory or production validation has occurred.
