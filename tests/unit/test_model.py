"""Fault injection for the optional two-pass model. No sockets or weights needed."""

import json
import time
from threading import Event

import httpx
import pytest

from engine import model
from engine.pipeline import analyze
from evals.ablation import _summarize
from tools.local_llm import ENV, verify

BAD = "NDC 58151-354-77 is supplied in a bottle of 300."
GOOD = BAD.replace("300", "90")


@pytest.fixture(autouse=True)
def _local(monkeypatch):
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")


def _vote(candidate="e1", reason="MATCH", atom="a1"):
    return {"findings": [{"id": atom, "reason": reason, "candidate": candidate}]}


def _fake(monkeypatch, *answers):
    calls = []

    def respond(self, url, **kwargs):
        calls.append(kwargs)
        value = answers[len(calls) - 1]
        if isinstance(value, Exception):
            raise value
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [{"message": {"content": json.dumps(value)}}],
                "usage": {"prompt_tokens": 110, "completion_tokens": 15},
            },
        )

    monkeypatch.setattr(httpx.Client, "post", respond)
    return calls


def _analyze(text=GOOD):
    return analyze(text, "NORVASC", mode="bm25")


def test_fixture_safe_and_intake_first(monkeypatch):
    calls = _fake(monkeypatch)
    assert _analyze("My name is Sam")["reasons"] == ["INTAKE_BLOCKED"]
    monkeypatch.setenv("MODEL_MODE", "fixture")
    assert _analyze()["disposition"] == "READY_FOR_REVIEW"
    assert calls == []


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1@somewhere.invalid", "https://somewhere.invalid", "http://localhost:18081?a=b"],
)
def test_local_never_sends_away(monkeypatch, url):
    monkeypatch.setenv("MODEL_URL", url)
    calls = _fake(monkeypatch)
    assert _analyze()["reasons"] == ["MODEL_CONFIG"]
    assert calls == []


def test_unicode_spans_and_omissions():
    text = "  🍎 2 mg.  It is red."
    atoms = model._align(text, json.dumps({"atoms": ["🍎 2 mg.", "It is red."]}))
    assert [a.start for a in atoms] == [2, 11]
    for bad in [["🍎 2 mg."], ["It is red."], ["2 mg.", "It is red."]]:
        with pytest.raises(ValueError):
            model._align(text, json.dumps({"atoms": bad}))


def test_repair_then_success_and_unknown_cache(monkeypatch):
    with monkeypatch.context() as cfg:
        cfg.setenv("MODEL_MODE", "fixture")
        reference = _analyze()
    first = reference["evidence"][0]["block_id"]
    handle = next(f"e{r['rrf']}" for r in reference["ranks"] if r["id"] == first)
    calls = _fake(monkeypatch, {"atoms": [GOOD]}, _vote("NONE"), _vote(handle))
    result = _analyze()
    usage = result["usage"]
    assert result["disposition"] == "READY_FOR_REVIEW"
    assert usage["repairs"] == 1 and usage["calls"] == 3
    assert [r["stage"] for r in usage["tokens"]] == ["extract", "review", "review"]
    assert all(r["cached"] is None and r["input"] == 110 for r in usage["tokens"])
    assert sum(call["json"]["max_tokens"] for call in calls) <= 2048
    assert calls[0]["timeout"] > calls[-1]["timeout"]


def test_only_one_repair_for_both_stages(monkeypatch):
    _fake(monkeypatch, {"atoms": ["missing"]}, {"atoms": [GOOD]}, _vote(atom="a2"))
    result = _analyze()
    assert result["disposition"] == "HOLD_ERROR"
    assert result["reasons"] == ["INVALID_MODEL_OUTPUT"]
    assert result["usage"]["calls"] == 3 and result["usage"]["repairs"] == 1
    assert result["atoms"] == [] and not result["evidence"] and result["proposal"] is None


def test_advisory_only(monkeypatch):
    _fake(monkeypatch, {"atoms": [BAD]}, _vote(), {"atoms": [GOOD]}, _vote("NONE", "MISSING_PROOF"))
    assert _analyze(BAD)["reasons"] == ["VALUE_BINDING_MISMATCH"]
    assert _analyze()["reasons"] == ["MODEL_DISAGREEMENT"]


def test_no_upgrade_on_outage(monkeypatch):
    _fake(monkeypatch, {"atoms": [GOOD]}, httpx.ConnectError("offline"))
    result = _analyze()
    assert result["disposition"] == "HOLD_ERROR"
    assert result["reasons"] == ["MODEL_UNAVAILABLE"]
    assert result["usage"]["tokens"][-1]["output"] is None


def test_hard_cutoff_without_waiting_for_slow_response(monkeypatch):
    release = Event()
    started = Event()

    def stalled(*args, **kwargs):
        started.set()
        release.wait(3)
        raise httpx.ReadTimeout("stalled")

    monkeypatch.setattr(httpx.Client, "post", stalled)
    monkeypatch.setattr(model, "DEADLINE", 0.35)
    start = time.monotonic()
    try:
        result = _analyze()
        assert started.is_set()
        assert result["reasons"] == ["MODEL_TIMEOUT"]
        assert time.monotonic() - start < 2
        assert result["usage"]["calls"] == 1
    finally:
        release.set()


def test_summary_includes_errors_and_preserves_missing_usage():
    row = dict(
        case_id="X",
        group="D",
        disposition="HOLD_ERROR",
        extracted=False,
        correct=False,
        elapsed_ms=12000,
        calls=1,
        repairs=0,
        tokens=[dict(input=None, output=None, cached=None)],
    )
    summary = _summarize([row])
    assert summary["metrics"]["caught"] == [0, 1]
    assert summary["metrics"]["failures"] == [1, 1]
    assert summary["usage"]["input"] is None and summary["usage"]["unknown_calls"] == 1


def test_hash_mismatch(tmp_path):
    path = tmp_path / "test.gguf"
    path.write_text("untrusted")
    with pytest.raises(ValueError, match="SHA-256"):
        verify(path, "0" * 64)
