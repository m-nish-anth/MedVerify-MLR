"""Offline evidence checks should detect drift even when totals look plausible."""

import json
from pathlib import Path
from shutil import copyfile

import pytest

from evals.verify_evidence import ROOT, verify, verify_checkpoint4, verify_current

DOCS = ROOT / "docs"


def test_new_label_first_use_and_retest():
    result = verify_checkpoint4()
    assert result["first"]["adaptive"]["supported_strict"] == [5, 9]
    assert result["retest"]["adaptive"]["supported_strict"] == [9, 9]
    assert result["retest"]["adaptive"]["unsafe_ready"] == [0, 15]
    assert result["hybrid"]["n"] == 60


def test_checkpoint_three_evidence():
    summary = verify_current()
    for cohort in ("locked", "challenge"):
        assert summary[f"rank-{cohort}"]["adaptive"]["recall_at_5"] == 1
        assert summary[f"ablation-{cohort}"]["hybrid"]["unsafe_ready"][0] == 0


def test_archived_evidence():
    summary = verify()
    assert set(summary) == {path.stem for path in DOCS.glob("*.json")} | {"performance.png"}
    assert "adaptive" in summary["challenge-v2"] and "adaptive" in summary["challenge-retest"]


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    for path in [*DOCS.glob("*.json"), DOCS / "performance.png"]:
        copyfile(path, tmp_path / path.name)
    return tmp_path


@pytest.mark.parametrize(
    "name,field,replacement,expected",
    [
        ("locked", "sha256", "wrong", "sha256"),
        ("challenge-retest", "policy", "evidence-v2", "policy"),
        ("challenge-v2", "runs.adaptive.rows.0.group_ranks", [99], "group_ranks"),
        ("locked-v2", "runs.dense.metrics.recall_at_5", -1, "recall_at_5"),
        ("dev-v2", "runs.bm25.rows.0.top5", ["unknown"], "top5"),
        ("ablation-adaptive", "runs.llm.usage.repairs", -1, "repairs"),
        ("journey", "queue_ms.p95", -1, "p95"),
        ("journey-model", "rows.0.attempt", 2, "attempt"),
        ("adaptive-summaries", "samples.ZOCOR-S4.context_ids", [], "context_ids"),
        ("ragas", "scores.Faithfulness.failed", ["ZOCOR-S4"], "score coverage"),
        ("challenge-precision", "modes.adaptive.mean", 0.123456, "mean"),
        ("stress", "body_manifest", "", "body_manifest"),
    ],
)
def test_drift(archive, name, field, replacement, expected):
    path = archive / f"{name}.json"
    data = target = json.loads(path.read_bytes())
    *parents, key = field.split(".")
    for part in parents:
        target = target[int(part) if part.isdecimal() else part]
    target[key] = replacement
    path.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match=expected):
        verify(archive)


def test_repeated_case_with_same_denominator(archive):
    path = archive / "locked-v2.json"
    data = json.loads(path.read_bytes())
    rows = data["runs"]["dense"]["rows"]
    rows[1] = rows[0]
    path.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="case IDs"):
        verify(archive)
