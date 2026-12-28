"""Bounded, optional chat-completions adapter. Candidate judgments cannot authorize anything."""

import json
import os
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field

from engine.atoms import Atom
from sources.parse_spl import Block, digest

PROMPT = (Path(__file__).resolve().parents[1] / "prompts/review-v1.txt").read_text("utf8")
PROMPT_ID = "review-v1-" + digest(PROMPT)[:12]


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    start: int
    end: int
    text: str = Field(max_length=500)
    evidence_ids: list[str] = Field(max_length=5)
    status: Literal["supported", "contradicted", "unknown"]
    reason: Literal["MATCH", "CONFLICT", "MISSING_PROOF"]


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    findings: list[Finding] = Field(min_length=1, max_length=10)


def _check(data: str, atoms: list[Atom], pool: dict[str, list[Block]]) -> list[Finding]:
    parsed = Batch.model_validate_json(data).findings
    for a, f in zip(atoms, parsed, strict=True):
        if (a.id, a.start, a.end, a.text) != (f.id, f.start, f.end, f.text):
            raise ValueError("ATOM_COVERAGE")
        if not set(f.evidence_ids) <= {b.id for b in pool[a.id]}:
            raise ValueError("UNKNOWN_ID")
        if f.status != "unknown" and not f.evidence_ids:
            raise ValueError("MISSING_EVIDENCE")
        if {"supported": "MATCH", "contradicted": "CONFLICT", "unknown": "MISSING_PROOF"}[
            f.status
        ] != f.reason:
            raise ValueError("INCONSISTENT_REASON")
    return parsed


def propose(atoms: list[Atom], pool: dict[str, list[Block]], usage: dict) -> list[Finding]:
    mode = os.getenv("MODEL_MODE", "fixture")
    if mode == "fixture":
        return []
    url = os.getenv("MODEL_URL", "")
    endpoint = urlsplit(url)
    if endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
        raise ValueError("MODEL_CONFIG")
    local = (
        mode == "local"
        and endpoint.hostname in {"127.0.0.1", "localhost", "::1"}
        and endpoint.scheme in {"http", "https"}
    )
    remote = (
        mode == "remote"
        and os.getenv("ALLOW_NETWORK", "false").lower() == "true"
        and endpoint.scheme == "https"
    )
    model = os.getenv("MODEL_ID")
    if not (local or remote) or not model or not os.getenv("MODEL_REV"):
        raise ValueError("MODEL_CONFIG")
    records = []
    for atom in atoms:
        context = [
            dict(id=b.id, text=b.text, section=b.section, heading=b.heading) for b in pool[atom.id][:5]
        ]
        records.append(dict(atom=atom.model_dump(), candidates=context))
    prompt = json.dumps(records, ensure_ascii=False)
    if len(prompt) > 18000:
        raise ValueError("MODEL_BUDGET")
    messages = [
        dict(role="system", content=PROMPT + json.dumps(Batch.model_json_schema())),
        dict(role="user", content=prompt),
    ]
    headers = {}
    if key := os.getenv("MODEL_API_KEY"):
        headers["Authorization"] = "Bearer " + key
    budget = 2048
    until = time.monotonic() + 12
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        for attempt in range(2):
            remaining = until - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            if attempt:
                messages.append(
                    dict(
                        role="user",
                        content="Repair the schema, exact offsets and IDs. Return JSON only.",
                    )
                )
            usage["calls"] += 1
            body = {
                "model": model,
                "messages": messages,
                "max_tokens": budget // 2,
                "temperature": 0,
                "response_format": {"type": "json_object"},
            }
            response = client.post(url, headers=headers, json=body, timeout=remaining)
            if time.monotonic() >= until:
                raise TimeoutError
            response.raise_for_status()
            try:
                payload = response.json()
                u = payload.get("usage", {})
                usage["tokens"].append(
                    dict(
                        input=u.get("prompt_tokens"),
                        output=u.get("completion_tokens"),
                        cached=u.get("prompt_tokens_details", {}).get("cached_tokens"),
                    )
                )
                return _check(payload["choices"][0]["message"]["content"], atoms, pool)
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                if attempt:
                    raise ValueError("INVALID_MODEL_OUTPUT") from None
    raise ValueError("INVALID_MODEL_OUTPUT")
