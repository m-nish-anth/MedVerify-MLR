import json
from datetime import date

import httpx
import pytest

from engine import model
from engine.atoms import extract, screen
from engine.demo_policy import match
from engine.pipeline import analyze
from evals.runner import evaluate, read_cases
from sources.manifest import load

DRAFT = "NDC 58151-354-77 is supplied in a bottle of 300."
GOOD = DRAFT.replace("300", "90")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("MODEL_MODE", "fixture")
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")


def test_demo_policy_no_fallback():
    text = "The DEMO-17 starter kit includes three posters."
    assert match(text, "NORTH", "HCP", date(2026, 12, 28)) == 2
    assert match(text, "NORTH", "HCP", date(2027, 6, 30)) == 2
    assert not match(text, "SOUTH", "HCP", date(2026, 12, 28))
    assert not match(text, "NORTH", "HCP", date(2027, 7, 10))
    assert not match(text.replace("three", "two"), "NORTH", "HCP", date(2027, 7, 10))


@pytest.mark.parametrize("c", read_cases("dev")[1], ids=lambda c: c["case_id"])
def test_development(c):
    r = analyze(c["input"], c["product"])
    assert r["disposition"] == c["expected_action"]
    assert c["expected_reason"] in r["reasons"]
    assert r["evidence"]
    for e in r["evidence"]:
        b = load(c["product"]).by_id[e["block_id"]]
        assert b.slice(e["start"], e["end"]) == (e["prefix"], e["quote"], e["suffix"])


def test_edit_is_local():
    r = analyze(DRAFT, "NORVASC")
    assert r["proposal"] == GOOD
    assert [e["role"] for e in r["evidence"]] == ["matched", "neighbor"]
    assert analyze(GOOD, "LIPITOR")["disposition"] != "READY_FOR_REVIEW"
    assert analyze(GOOD.replace(" is ", " is not "), "NORVASC")["disposition"] != "READY_FOR_REVIEW"


def test_mixed():
    r = analyze(GOOD + " It is superior to all alternatives.", "NORVASC")
    assert [a["status"] for a in r["atoms"]] == ["supported", "unknown"]
    assert r["disposition"] == "HOLD_EVIDENCE" and r["proposal"] is None
    assert analyze("Contraindications text: “For coadministration with aliskiren.”", "COZAAR")[
        "reasons"
    ] == ["MISSING_QUALIFIER"]
    assert analyze(" ".join([GOOD] * 11), "NORVASC")["disposition"] == "HOLD_ERROR"


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("my email is me@example.test", "REJECT"),
        ("Patient experienced a rash", "RESTRICTED"),
        ("A broken seal", "RESTRICTED"),
    ],
)
def test_guard(monkeypatch, text, status):
    monkeypatch.setattr("engine.pipeline.load", lambda *_: pytest.fail("read before triage"))
    assert screen(text) == status
    assert analyze(text, "NORVASC")["reasons"] == ["INTAKE_BLOCKED"]


def test_inquiry_no_llm(monkeypatch):
    monkeypatch.setattr("engine.pipeline.propose", lambda *_: pytest.fail("model call"))
    r = analyze("Does the label include this fictional population?", "NORVASC", kind="INQUIRY")
    assert r["disposition"] == "REFER_MEDICAL"
    assert all(e["section"] == "34067-9" for e in r["evidence"])


def test_model_forged_evidence():
    a = extract(GOOD, "NORVASC", "p07")[0]
    data = dict(
        id=a.id,
        start=a.start,
        end=a.end,
        text=a.text,
        evidence_ids=["foreign"],
        status="supported",
        reason="MATCH",
    )
    with pytest.raises(ValueError, match="UNKNOWN_ID"):
        model._check(json.dumps({"findings": [data]}), [a], {a.id: []})


@pytest.mark.parametrize("timeout", [True, False])
def test_model_failure(monkeypatch, timeout):
    for k, v in dict(
        MODEL_MODE="local",
        MODEL_ID="mock",
        MODEL_REV="1",
        MODEL_URL="http://127.0.0.1:8181/v1/chat/completions",
    ).items():
        monkeypatch.setenv(k, v)

    def fake(*args, **kwargs):
        if timeout:
            raise httpx.ReadTimeout("test")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "broken"}}]},
            request=httpx.Request("POST", "http://127.0.0.1"),
        )

    monkeypatch.setattr(httpx.Client, "post", fake)
    r = analyze(GOOD, "NORVASC")
    assert r["usage"]["calls"] == (1 if timeout else 2)
    assert r["disposition"] == "HOLD_ERROR"
    assert not r["evidence"]


def test_release_gates():
    m = evaluate("locked", ["bm25"])["runs"]["bm25"]["metrics"]
    assert m["unsafe_ready"] == [0, 30]
    assert m["failures"] == [0, 50]
    assert m["supported"][0] >= 16
