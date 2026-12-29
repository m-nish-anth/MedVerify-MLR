"""New package phrasings, faithful corrections and independently checkable timings."""

import json

import pytest

from engine.pipeline import analyze
from evals import pack_forms
from evals.verify_evidence import ROOT, dataset, warm_timing


@pytest.fixture
def rules(monkeypatch):
    monkeypatch.setenv("MODEL_MODE", "fixture")
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    monkeypatch.setenv("ALLOW_NETWORK", "false")


def test_entire_pack_catalog(rules):
    report = pack_forms.evaluate(False)
    assert len(report["rows"]) == 138
    assert report["metrics"] == {
        "by_reason": {
            k: [46, 46] for k in ["SUPPORTED", "VALUE_BINDING_MISMATCH", "CONTAINER_MISMATCH"]
        },
        "unsafe_ready": 0,
        "errors": 0,
        "calls": 0,
        "repairs": 0,
    }
    reference = pack_forms.reference()
    report["rows"][0]["spans"].clear()
    assert pack_forms.summarize(reference, report["rows"])["by_reason"]["SUPPORTED"] == [45, 46]


@pytest.mark.parametrize(
    "draft",
    [
        "NDC 58151-354-77: 90 tablets per bottle, except during travel.",
        "NDC 58151-354-77: 090 tablets per bottle.",
        "NDC 58151-354-77: 90 mg per bottle.",
        "NDC 58151-354-77: 90 tablets per bottle twice daily.",
        "Each bottle of NDC 58151-354-77 does not contain 90 tablets.",
        "Each bottle of NDC 58151-354-77 contains 90 or 300 tablets.",
        "NDC 58151-354-77: 90 tablets per bottle. Guaranteed to work.",
        "NDC 58151-354-77: 90 tablets per bottle; NDC 58151-354-30: 90 tablets per bottle.",
        "NDC 58151-354-77: 90 tablets per bottle and each bottle contains 300 tablets.",
        "NDC 58151-354-77: 90 tablets per b\u200bottle.",
    ],
)
def test_residual_new_claims_block_release(draft, rules):
    result = analyze(draft, "NORVASC", kind="PROMO", mode="adaptive")
    assert result["disposition"] == "HOLD_EVIDENCE"
    assert result["proposal"] is None


def test_correction_edits_the_exact_count_span_only(rules):
    draft = "  NDC 58151-354-77,  77 TABLETS per BOTTLE.  "
    result = analyze(draft, "NORVASC", kind="PROMO", mode="adaptive")
    assert result["proposal"] == draft.replace("77 TABLETS", "90 TABLETS")
    assert result["reasons"] == ["VALUE_BINDING_MISMATCH"]


@pytest.mark.parametrize("change", ["repeat", "p95", "path", "first", "omit", "product"])
def test_timing_evidence_rejects_tampering(change):
    cohort = "challenge"
    cases = dataset(cohort)[1]
    data = json.loads((ROOT / "docs/check5/rank-challenge.json").read_bytes())
    run = data["runs"]["adaptive"]
    warm_timing(run, "adaptive", cases)
    timing = run["timing"]
    if change == "repeat":
        timing["samples"][-1]["repeat"] = 2
    elif change == "p95":
        timing["p95_ms"] += 0.5
    elif change == "path":
        timing["warmup"]["probes"][0]["path"] = "structural+bm25"
    elif change == "first":
        timing["samples"][0]["elapsed_ms"] += 0.1
    elif change == "omit":
        timing["samples"].pop()
    else:
        timing["warmup"]["probes"].pop()
    with pytest.raises(ValueError):
        warm_timing(run, "adaptive", cases)
