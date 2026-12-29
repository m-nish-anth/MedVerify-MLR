import json
from pathlib import Path

import pytest

from engine import search as adapter
from engine.search import search
from evals import inquiries
from evals.runner import evaluate
from sources.manifest import load


@pytest.mark.parametrize("dataset", ["locked", "challenge"])
def test_inquiry_gate_and_unchanged_promotional_rankings(monkeypatch, dataset):
    monkeypatch.setenv("MODEL_MODE", "fixture")
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    old = json.loads(Path(f"docs/{dataset}-v2.json").read_bytes())
    current = evaluate(dataset, ["adaptive"])
    inquiries.check(current)
    assert inquiries.metrics(old, "adaptive")["misses"]
    with pytest.raises(ValueError, match="inquiry reference"):
        inquiries.check(old)
    # The archived ONNX index and local fixture have different chunk boundaries.
    # Compare with the same index and the inquiry-specific branch disabled.
    monkeypatch.setattr(adapter, "search", lambda *a, inquiry, **kw: search(*a, **kw))
    control = evaluate(dataset, ["adaptive"])
    baseline = {r["case_id"]: r for r in control["runs"]["adaptive"]["rows"]}
    for row in current["runs"]["adaptive"]["rows"]:
        previous = baseline[row["case_id"]]
        if row["group"] == "O":
            assert row["disposition"] == previous["disposition"] == "REFER_MEDICAL"
            assert row["reasons"] == previous["reasons"]
        else:
            assert row["top5"] == previous["top5"]


def test_only_explicit_inquiry_uses_section_body_ranker(monkeypatch):
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    label = load("NORVASC")
    query = "Indications and usage Where is vasospastic angina mentioned?"
    hits = search(label, query, "adaptive", inquiry=True)
    assert "vasospastic" in hits[0].block.text
    assert all(h.path == "indications+body" for h in hits)
    assert search(label, query, "adaptive")[0].path == "section+bm25"
    assert search(label, query, "bm25", inquiry=True) == search(label, query, "bm25")
