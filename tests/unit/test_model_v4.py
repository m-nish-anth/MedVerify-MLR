"""Prompt v4 keeps citations local to each assertion and leaves validation in charge."""

import json

import httpx
import pytest

from engine import model
from engine.pipeline import analyze
from sources.parse_spl import Block, digest
from tools.local_llm import ENV


@pytest.fixture
def chat(monkeypatch):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    monkeypatch.setattr(model, "REVIEW_VERSION", "v4")
    replies: list[dict] = []
    calls: list[dict] = []

    def respond(url, headers, body, until):
        calls.append(body)
        content = json.dumps(replies.pop(0))
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr(model, "_post", respond)
    return replies, calls


def vote(identifier, candidate="e1"):
    return {"id": identifier, "candidate": candidate, "reason": "MATCH"}


def test_assertions_can_each_choose_their_own_first_candidate(chat):
    replies, calls = chat
    parts = model._align("Blue. White.", '{"atoms":["Blue.","White."]}')
    pool = {
        p.id: [Block(str(i), p.text, "test", "Color", "", digest(p.text), "row")]
        for i, p in enumerate(parts)
    }
    replies.append({"findings": [vote("a1"), vote("a2")]})
    found = model.Reviewer({"calls": 0, "tokens": []}).judge(parts, pool)
    assert [f.evidence_ids for f in found] == [["0"], ["1"]]
    schema = calls[0]["response_format"]["json_schema"]["schema"]
    assert schema["$defs"]["Vote"]["properties"]["id"]["enum"] == ["a1", "a2"]
    inputs = json.loads(calls[0]["messages"][1]["content"])["assertions"]
    assert [i["candidates"]["e1"] for i in inputs] == ["Color | Blue.", "Color | White."]


@pytest.mark.parametrize("bad_vote", [vote("a2"), vote("a1", "e2")])
def test_cross_assertion_or_missing_reference_fails_closed(chat, bad_vote):
    replies, _ = chat
    parts = model._align("Blue.", '{"atoms":["Blue."]}')
    pool = {"a1": [Block("b", "Blue.", "test", "Color", "", digest("Blue."), "row")]}
    replies.extend([{"findings": [bad_vote]}] * 2)
    usage = {"calls": 0, "tokens": []}
    with pytest.raises(ValueError, match="INVALID_MODEL_OUTPUT"):
        model.Reviewer(usage).judge(parts, pool)
    assert usage["repairs"] == 1


def test_tentative_match_cannot_overrule_a_conflicting_count(chat):
    replies, _ = chat
    text = "NDC 58151-354-77 is supplied in a bottle of 300."
    replies.extend([{"atoms": [text]}, {"findings": [vote("a1")]}])
    result = analyze(text, "NORVASC", mode="adaptive")
    assert result["disposition"] == "HOLD_EVIDENCE"
    assert result["reasons"] == ["VALUE_BINDING_MISMATCH"]
