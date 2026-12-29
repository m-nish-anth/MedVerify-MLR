import json
import os
from collections import Counter
from unittest.mock import MagicMock

import pytest

from app.settings import PRODUCTS, QUESTIONS
from evals import latency
from evals.latency import check, cohort, summarize


def test_latency_cohort_spans_all_products_and_subtypes():
    _, cases = cohort()
    assert len({c["case_id"] for c in cases}) == len(cases) == 25
    for product in PRODUCTS:
        actions = Counter(c["expected_action"] for c in cases if c["product"] == product)
        assert actions == {"READY_FOR_REVIEW": 2, "HOLD_EVIDENCE": 2, "REFER_MEDICAL": 1}
    assert {c["input"] for c in cases if c["purpose"] == "INQUIRY"} == set(QUESTIONS)
    assert {c["case_id"].split("-")[1] for c in cases if c["purpose"] == "PROMO"} == {
        f"{group}{i}" for group in "SD" for i in range(1, 5)
    }


def test_latency_checks_decision_reason_and_actual_model_path():
    row = dict(
        expected="HOLD_EVIDENCE",
        outcome="HOLD_EVIDENCE",
        reasons=["UNIT_MISMATCH"],
        expected_reason="UNIT_MISMATCH",
        purpose="PROMO",
        model="local",
        calls=2,
    )
    assert check(row, "local") is None
    assert check(dict(row, outcome="HOLD_ERROR"), "local") == "decision_mismatch"
    assert check(dict(row, reasons=["MODEL_DISAGREEMENT"]), "local") == "decision_mismatch"
    assert check(row, "fixture") == "model_path_mismatch"
    assert check(dict(row, calls=0), "local") == "model_path_mismatch"
    assert check(dict(row, calls=0, purpose="INQUIRY"), "local") is None


def test_latency_retains_timed_errors_and_counts_missing_observations():
    rows: list[dict] = [dict(error=None, index_misses=0, client_ms=i) for i in range(1, 20)]
    rows.extend(
        [
            dict(
                error="decision_mismatch",
                index_misses=1,
                client_ms=999,
                stages_ms={"model": 720},
                polls_ms=[275, 558, 840],
                poll_trigger="every 250ms",
            ),
            dict(error="timeout", index_misses=0),
        ]
    )
    report = summarize(rows)
    assert report["attempts"] == 21
    assert report["failures"] == 2
    assert report["index_misses"] == 1
    assert report["client_ms"] == {"n": 20, "p50": 10, "p95": 19}
    assert report["stages_ms"]["model"] == {"n": 1, "p50": 720, "p95": 720}
    assert report["queue_ms"] == {"n": 0, "p50": None, "p95": None}
    assert report["poll_triggers"] == {"every 250ms": 1}
    assert report["poll_gaps_ms"] == {"n": 2, "p50": 282, "p95": 283}


def test_latency_writes_failed_attempts_before_raising(monkeypatch, tmp_path):
    def failing_run(browser, directory, cases, mode):
        assert mode == "fixture"
        assert os.environ["ALLOW_NETWORK"] == "false"
        assert not os.environ["CHECKPOINT_DATABASE_URL"]
        return {"rows": [{"error": "decision_mismatch"}, {"error": None}]}

    pw = MagicMock()
    pw.return_value.__enter__.return_value.chromium.launch.return_value.version = "test"
    monkeypatch.setattr(latency, "sync_playwright", pw)
    monkeypatch.setattr(latency, "benchmark", failing_run)
    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", "unused")
    output = tmp_path / "report.json"
    with pytest.raises(RuntimeError, match="Failed attempts = 1"):
        latency.run(output, False)
    report = json.loads(output.read_text())
    assert report["failures"] == 1
    assert len(report["variants"]["rules"]["rows"]) == 2
    assert os.environ["CHECKPOINT_DATABASE_URL"] == "unused"
