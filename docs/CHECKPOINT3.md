# Checkpoint 3 · developer verification

The [checkpoint 2](CHECKPOINT2.md) release, demo and Performance view preserve first-pass comparisons. The numbers below are **seen regression results** on synthetic drafts across the same five public labels. Independent labels, a peer session and hosted CI remain pending.

| Adaptive retrieval and local Qwen 1.5B | 50 regressions | 20 reused challenges |
|---|---:|---:|
| [Inquiry](../evals/inquiries.py) reference Recall@5 before → after | 70% → 100% | 75% → 100% |
| Inquiry evidence MRR@5 before → after | 0.620 → 0.758 | 0.750 → 1.000 |
| Referred to staff | 10/10 | 4/4 |
| Overall evidence Recall@5 | [100%](evidence/rank-locked.json) | [100%](evidence/rank-challenge.json) |
| Hybrid with required citations | [20/20](evidence/ablation-locked.json) | [8/8](evidence/ablation-challenge.json) |
| Hybrid unsafe passes | 0/30 | 0/12 |
| Qwen alone, unsafe passes | 20/30 | 7/12 |

Section-specific body ranking uses within-section word frequency for indications inquiries. The 56 promotional rankings were unchanged. Routing cannot mask missing passages in the adaptive regression gate. The original strict challenge score was 17/20. The perfect retest cannot establish generalization.

The default application runs rules. Optional model review now uses v4 with compact candidate rows, assertion ID constraints and exact-copy instructions. Hybrid false holds on supported regressions fell from 4 to 0 and repair attempts from 2 to 0. The deterministic verifier remains mandatory. Model-only evaluation has no write authority. No new Ragas judgments were made.

[Chromium rules](evidence/journey.json) measured p50/p95 of 443/509 ms over 30 runs. [Local model](evidence/journey-model.json) measured 1,443/1,509 ms over 10. Both repeat the same A20 mismatch under concurrent machine load.

[111 tests](evidence/cp3-branch.txt) passed, including PostgreSQL, dense and browser checks. Statement coverage was 81%, branch coverage 69%, combined 78%. Ruff, formatting and mypy passed. Offline CI simulation passed 104 tests with seven database and dense checks excluded.

Run `uv run python -m evals.verify_evidence` to check the archived and current evaluation files. Use [model setup](MODEL.md) before reproducing live results. Run `uv run python -m evals.ablation --set challenge --retrieval adaptive --output tmp/challenge.json` and repeat with locked and a separate output path. Select v3 with REVIEW_VERSION for prompt comparison.

## Delivery

See the [recovery protocol](OPERATIONS.md), [Trivy findings](evidence/trivy.json), [peer kit](PEER_TEST.md) and [progress log](../PROGRESS.md). The original base had 70 fixable high or critical findings. The replacement pinned Python 3.12.16 base had 53 high findings without fixes and no critical findings. The Dockerfile passed 27 embedded configuration checks. No risk acceptance or deployment approval is implied.

The [local Docker drill](evidence/recovery.txt) used a fresh pgvector database on a disposable x86 Linux VM with software emulation. Both Alembic upgrades succeeded at `0001_workbench`. API and worker ran as UID 10001. After a deliberately broken API image exited with code 42, the original image recovered read-only service in 85 seconds. Writes resumed and audit replay verified the stored sequence 5 checkpoint through sequence 7. This is a synthetic failure exercise. Recovery time is specific to the emulated host.

The assembled application image had **53 high findings without available fixes and zero critical findings** in the Trivy database used here. The lockfile scan returned no high or critical findings. The [reduced report](evidence/trivy.json) retains package IDs, versions, available fixes and hashes of the locally retained scan results. Recheck against a current database before any deployment.
