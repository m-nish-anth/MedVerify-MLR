"""Two bounded chat passes. Votes are untrusted candidates, never permissions."""

import json
import os
import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from pathlib import Path
from threading import BoundedSemaphore, Thread
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field

from engine.atoms import MAX_ATOMS, MAX_SLICE, Atom
from sources.parse_spl import Block, digest

ROOT = Path(__file__).resolve().parents[1] / "prompts"
REVIEW_VERSION = os.getenv("REVIEW_VERSION", "v4")
if REVIEW_VERSION not in {"v2", "v3", "v4"}:
    raise ValueError("Unknown review prompt version")
EXTRACT = (ROOT / ("extract-v4.txt" if REVIEW_VERSION == "v4" else "extract-v2.txt")).read_text("utf8")
PROMPT = (ROOT / f"review-{REVIEW_VERSION}.txt").read_text("utf8")
DEADLINE = 12.0
# A stalled or trickling endpoint must not block the worker or queue unbounded background calls.
_SLOTS = BoundedSemaphore(4)
Reason = Literal[
    "MATCH",
    "CONFLICT",
    "MISSING_PROOF",
    "VALUE_BINDING_MISMATCH",
    "UNIT_MISMATCH",
    "MISSING_QUALIFIER",
    "UNSUPPORTED_COMPARISON",
]
Status = Literal["supported", "contradicted", "unknown"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Slices(Strict):
    atoms: list[str] = Field(min_length=1, max_length=MAX_ATOMS)


class Slice(Strict):
    id: str
    start: int
    end: int
    text: str = Field(min_length=1, max_length=MAX_SLICE)


class Vote(Strict):
    id: str
    candidate: Literal["e1", "e2", "e3", "e4", "e5", "NONE"]
    reason: Reason


class Votes(Strict):
    findings: list[Vote] = Field(min_length=1, max_length=MAX_ATOMS)


PROMPT_ID = (
    f"review-{REVIEW_VERSION}-"
    + digest(
        EXTRACT + PROMPT + json.dumps([m.model_json_schema() for m in (Slices, Votes)], sort_keys=True)
    )[:12]
)


class Finding(Slice):
    evidence_ids: list[str] = Field(max_length=5)
    status: Status
    reason: Reason


class Batch(Strict):
    findings: list[Finding] = Field(min_length=1, max_length=MAX_ATOMS)


def _status(reason: Reason) -> Status:
    if reason == "MATCH":
        return "supported"
    if reason in {"CONFLICT", "VALUE_BINDING_MISMATCH", "UNIT_MISMATCH"}:
        return "contradicted"
    return "unknown"


def _check(data: str, atoms: Sequence[Atom | Slice], pool: dict[str, list[Block]]) -> list[Finding]:
    parsed = Batch.model_validate_json(data).findings
    for a, f in zip(atoms, parsed, strict=True):
        if (a.id, a.start, a.end, a.text) != (f.id, f.start, f.end, f.text):
            raise ValueError("ATOM_COVERAGE")
        if not set(f.evidence_ids) <= {b.id for b in pool[a.id][:5]}:
            raise ValueError("UNKNOWN_ID")
        if f.status != "unknown" and not f.evidence_ids:
            raise ValueError("MISSING_EVIDENCE")
        if _status(f.reason) != f.status:
            raise ValueError("INCONSISTENT_REASON")
    return parsed


def _align(text: str, data: str) -> list[Slice]:
    # Derive Unicode offsets here. A model never guesses indices or supplies links.
    result = []
    cursor = 0
    for i, part in enumerate(Slices.model_validate_json(data).atoms, start=1):
        start = text.find(part, cursor)
        gap = text[cursor:start]
        if start < 0 or not part or part.strip() != part:
            raise ValueError("ATOM_SLICE")
        if gap.strip() and (
            i == 1 or not re.fullmatch(r"\s*(?:;|,?\s*\b(?:and|but|yet|while|plus)\b)\s*", gap, re.I)
        ):
            raise ValueError("ATOM_COVERAGE")
        cursor = start + len(part)
        result.append(Slice(id=f"a{i}", start=start, end=cursor, text=part))
    if text[cursor:].strip():
        raise ValueError("ATOM_COVERAGE")
    return result


def _config() -> tuple[str, str, dict[str, str]]:
    mode = os.getenv("MODEL_MODE", "fixture")
    url = os.getenv("MODEL_URL", "")
    try:
        endpoint = urlsplit(url)
        parsed = httpx.URL(url)
        _ = endpoint.port
    except (ValueError, httpx.InvalidURL):
        raise ValueError("MODEL_CONFIG") from None
    if (
        endpoint.username is not None
        or endpoint.password is not None
        or endpoint.query
        or endpoint.fragment
        or endpoint.hostname != parsed.host
    ):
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
    headers = {}
    if remote and (key := os.getenv("MODEL_API_KEY")):
        headers["Authorization"] = "Bearer " + key
    return url, model, headers


def _remaining(until: float) -> float:
    remaining = until - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def _post(url: str, headers: dict, body: dict, until: float) -> httpx.Response:
    # httpx read timeouts are per chunk. Wait on the result only until the absolute deadline.
    result: Future[httpx.Response] = Future()

    def send() -> None:
        try:
            with httpx.Client(trust_env=False, follow_redirects=False) as client:
                response = client.post(url, headers=headers, json=body, timeout=_remaining(until))
                response.raise_for_status()
                result.set_result(response)
        except Exception as error:
            result.set_exception(error)
        finally:
            _SLOTS.release()

    if not _SLOTS.acquire(blocking=False):
        raise httpx.PoolTimeout("MODEL_BUSY")
    Thread(target=send, daemon=True).start()
    response = result.result(timeout=_remaining(until))
    _remaining(until)
    return response


def _tokens(data: dict) -> dict:
    def count(v):
        return v if type(v) is int and v >= 0 else None

    details = data.get("prompt_tokens_details") or {}
    return {
        "input": count(data.get("prompt_tokens")),
        "output": count(data.get("completion_tokens")),
        "cached": count(details.get("cached_tokens")) if isinstance(details, dict) else None,
    }


class Reviewer:
    """One draft. One deadline, one shared repair and at most 2,048 generated tokens."""

    def __init__(self, usage: dict):
        self.until = time.monotonic() + DEADLINE
        self.url, self.model, self.headers = _config()
        self.usage = usage
        self.usage.update(repairs=0)
        self.budget = 2048

    def _ask[T](
        self,
        stage: str,
        instruction: str,
        data: dict,
        schema: type[BaseModel],
        decode: Callable[[str], T],
    ) -> T:
        prompt = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if len(prompt) > 18000:
            raise ValueError("MODEL_BUDGET")
        contract = schema.model_json_schema()
        if stage == "review":
            n = len(data["assertions"])
            contract["properties"]["findings"].update(minItems=n, maxItems=n)
            if REVIEW_VERSION == "v4":
                contract["$defs"]["Vote"]["properties"]["id"]["enum"] = [
                    item["id"] for item in data["assertions"]
                ]
        messages = [dict(role="system", content=instruction), dict(role="user", content=prompt)]
        while True:
            _remaining(self.until)
            limit = 768 if stage == "extract" else 512
            self.budget -= limit
            if self.budget < 0:
                raise ValueError("MODEL_BUDGET")
            body = dict(
                model=self.model,
                messages=messages,
                max_tokens=limit,
                temperature=0,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": stage, "schema": contract},
                },
            )
            self.usage["calls"] += 1
            record: dict = dict(stage=stage, input=None, output=None, cached=None)
            self.usage["tokens"].append(record)
            start = time.perf_counter()
            try:
                response = _post(self.url, self.headers, body, self.until)
                payload = response.json()
                if isinstance(payload.get("usage"), dict):
                    record.update(_tokens(payload["usage"]))
                choice = payload["choices"][0]
                if choice.get("finish_reason", "stop") != "stop":
                    raise ValueError("TRUNCATED")
                content = choice["message"]["content"]
                if not isinstance(content, str) or len(content) > 18000:
                    raise ValueError("INVALID_MODEL_OUTPUT")
                result = decode(content)
                _remaining(self.until)
                return result
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                if self.usage["repairs"]:
                    raise ValueError("INVALID_MODEL_OUTPUT") from None
                self.usage["repairs"] += 1
                messages.append(
                    dict(
                        role="user",
                        content=(
                            "Try again. Repair the JSON. Copy every exact slice including punctuation, "
                            "use the supplied IDs in order, and return only the required fields."
                        ),
                    )
                )
            finally:
                record["ms"] = round((time.perf_counter() - start) * 1000, 3)

    def extract(self, text: str, expected: list[Atom] | None = None) -> list[Slice]:
        def decode(data: str) -> list[Slice]:
            parts = _align(text, data)
            if expected is not None and [(a.start, a.end) for a in expected] != [
                (p.start, p.end) for p in parts
            ]:
                raise ValueError("ATOM_COVERAGE")
            return parts

        parts = self._ask("extract", EXTRACT, {"draft": text}, Slices, decode)
        self.usage["spans"] = [[p.start, p.end] for p in parts]
        return parts

    def judge(self, parts: list[Slice], pool: dict[str, list[Block]]) -> list[Finding]:
        records: list[dict] = []
        for p in parts:
            if REVIEW_VERSION == "v4":
                records.append(
                    {
                        "id": p.id,
                        "candidates": {
                            f"e{i}": f"{b.heading} | {b.text}"
                            for i, b in enumerate(pool[p.id][:5], start=1)
                        },
                        "text": p.text,
                    }
                )
                continue
            candidates = [
                dict(id=f"e{i}", text=b.text, section=b.section, heading=b.heading)
                for i, b in enumerate(pool[p.id][:5], start=1)
            ]
            records.append(dict(**p.model_dump(), candidates=candidates))

        def decode(data: str) -> list[Finding]:
            findings = []
            for p, vote in zip(parts, Votes.model_validate_json(data).findings, strict=True):
                if p.id != vote.id:
                    raise ValueError("ATOM_COVERAGE")
                ids = [] if vote.candidate == "NONE" else [pool[p.id][int(vote.candidate[1]) - 1].id]
                findings.append(
                    dict(
                        **p.model_dump(),
                        evidence_ids=ids,
                        reason=vote.reason,
                        status=_status(vote.reason),
                    )
                )
            return _check(json.dumps({"findings": findings}), parts, pool)

        return self._ask("review", PROMPT, {"assertions": records}, Votes, decode)


def propose(
    atoms: list[Atom], pool: dict[str, list[Block]], usage: dict, *, text: str | None = None
) -> list[Finding]:
    if os.getenv("MODEL_MODE", "fixture") == "fixture":
        return []
    if text is None:
        raise ValueError("MODEL_CONFIG")
    reviewer = Reviewer(usage)
    parts = reviewer.extract(text, expected=atoms)
    return reviewer.judge(parts, pool)
