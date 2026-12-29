import json
from collections import Counter

import pytest

from evals import transfer_eval as transfer
from sources.manifest import load


def test_frozen_inputs_and_anchors():
    transfer.verify_freeze()
    labels = transfer.load_labels()
    cases = transfer.rows("cases.jsonl")
    keys = transfer.references(cases, labels)
    assert len({c["case_id"] for c in cases}) == len({c["input"] for c in cases}) == 24
    assert Counter(c["product"] for c in cases) == {p: 8 for p in labels}
    assert all(set(c) == {"case_id", "source_id", "input", "purpose", "product"} for c in cases)
    assert Counter(k["group"] for k in keys) == {"S": 9, "D": 9, "I": 6}
    for p in labels:
        with pytest.raises(ValueError, match="NO_ELIGIBLE_SOURCE"):
            load(p)
    for i, key in enumerate(keys):
        if key["group"] == "D":
            assert keys[i - 1]["group"] == "S"
            assert keys[i - 1]["evidence"] == key["evidence"]
            assert cases[i - 1]["product"] == cases[i]["product"]


def test_digest_rejects_tampering(monkeypatch):
    original = transfer.digest
    monkeypatch.setattr(transfer, "digest", lambda value: original(value + b"!"))
    with pytest.raises(ValueError, match="digest mismatch"):
        transfer.verify_freeze()


def test_no_external_backend(monkeypatch):
    monkeypatch.setenv("MODEL_MODE", "remote")
    monkeypatch.setenv("SEARCH_BACKEND", "onnx")
    with pytest.raises(ValueError, match="fixture"):
        transfer.predict([], {})


def test_gold_does_not_enter_application_catalog():
    from sources.manifest import DATA

    catalog = json.loads((DATA / "manifest.json").read_bytes())
    assert {r["setid"] for r in catalog}.isdisjoint(
        label.setid for label in transfer.load_labels().values()
    )
