"""Bounded analysis graph. Human interrupts and persistence are handled by the worker."""

from __future__ import annotations

import os
import time
from typing import TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from engine import search
from engine.atoms import Atom, extract, screen
from engine.model import PROMPT_ID, Finding, propose
from engine.telemetry import span
from engine.validate import Decision, check_candidate, validate
from sources.manifest import load
from sources.parse_spl import PACKAGING, Block, Label

POLICY = "evidence-v2.3"


class State(TypedDict, total=False):
    text: str
    label: Label
    block: str
    mode: str
    inquiry: bool
    atoms: list[Atom]
    pool: dict[str, list[Block]]
    votes: list[Finding]
    result: dict


def _extract(s: State) -> dict:
    return {"atoms": extract(s["text"], s["label"].product, s["block"], inquiry=s["inquiry"])}


def _retrieve(s: State) -> dict:
    pool = {}
    ranks = []
    label = s["label"]
    if not label.blocks:
        raise ValueError("EMPTY_INDEX")
    for a in s["atoms"]:
        query = a.text
        if s["inquiry"] and s["mode"] != "adaptive":
            query = (
                "How supplied packaging " if a.section == PACKAGING else "Indications and usage "
            ) + query
        hits = search.search(label, query, mode=s["mode"], k=5, inquiry=s["inquiry"])
        blocks = []
        for i, h in enumerate(hits, 1):
            b = h.block
            check_candidate(label, b)
            b.slice(0, len(b.text))
            blocks.append(b)
            ranks.append(
                dict(
                    id=b.id,
                    atom_id=a.id,
                    section=b.section,
                    bm25=h.bm25_rank,
                    dense=h.dense_rank,
                    rrf=i,
                    score=float(h.score),
                    index=h.index_id,
                    start=h.start,
                    end=h.end,
                    mode=h.mode,
                    path=h.path,
                )
            )
            s["result"]["mode"] = h.mode
        pool[a.id] = blocks
    s["result"]["ranks"] = sorted(ranks, key=lambda r: r["rrf"])
    s["result"]["retrieval_path"] = sorted({r["path"] for r in ranks})
    return {"pool": pool}


def _model(s: State) -> dict:
    out = s["result"]
    if out["model"] == "fixture":
        return {"votes": propose(s["atoms"], s["pool"], out["usage"])}
    return {"votes": propose(s["atoms"], s["pool"], out["usage"], text=s["text"])}


def _validate(s: State) -> dict:
    out = s["result"]
    decisions = []
    evidence: list[dict] = []
    atoms = []
    for i, a in enumerate(s["atoms"]):
        decision = validate(a, s["label"], s["pool"][a.id])
        # Packaging and dosage-form sections can independently state the same attribute.
        # Retain one verified proof from each section, with its own qualifications.
        if s["mode"] == "adaptive" and a.relation == "description" and decision.status == "supported":
            first_section = s["label"].by_id[decision.evidence[0].span[0]].section
            alternate = [b for b in s["pool"][a.id] if b.section != first_section]
            if alternate:
                second = validate(a, s["label"], alternate)
                if second.status == "supported":
                    decision = Decision(
                        decision.reason,
                        tuple(dict.fromkeys((*decision.evidence, *second.evidence))),
                        "supported",
                    )
        vote = s["votes"][i] if s.get("votes") else None
        if (
            vote
            and decision.status == "supported"
            and (
                vote.status != "supported"
                or not any(
                    e.role == "matched" and e.span[0] in vote.evidence_ids for e in decision.evidence
                )
            )
        ):
            decision = Decision("MODEL_DISAGREEMENT", decision.evidence)
        decisions.append(decision)
        links = []
        for item in decision.evidence:
            handle = f"e{len(evidence) + 1}"
            evidence.append(item.citation(s["label"], handle))
            links.append(handle)
        atoms.append(
            dict(
                **a.model_dump(mode="json"),
                reason=decision.reason,
                status=decision.status,
                evidence_ids=links,
                model_reason=vote.reason if vote else None,
            )
        )
    if not decisions:
        raise ValueError("MISSING_ATOM")
    route = "READY_FOR_REVIEW" if all(d.status == "supported" for d in decisions) else "HOLD_EVIDENCE"
    if s["inquiry"]:
        route = "REFER_MEDICAL"
    if len(decisions) == 1 and (corrected := decisions[0].correction):
        a = s["atoms"][0]
        out["proposal"] = s["text"][: a.start] + corrected + s["text"][a.end :]
    out.update(
        disposition=route,
        reasons=list(dict.fromkeys(d.reason for d in decisions if d.status != "supported"))
        or ["SUPPORTED"],
        atoms=atoms,
        evidence=evidence,
    )
    return {"result": out}


def _timed(stage, fn):
    def run(s: State):
        t = time.perf_counter()
        try:
            with span("evidence." + stage):
                return fn(s)
        finally:
            s["result"]["traces"][stage] = round((time.perf_counter() - t) * 1000, 3)

    return run


def _workflow():
    g = StateGraph(State)
    for stage, fn in (
        ("extract", _extract),
        ("retrieval", _retrieve),
        ("model", _model),
        ("validate", _validate),
    ):
        g.add_node(stage, _timed(stage, fn))
    g.add_edge(START, "extract")
    g.add_edge("extract", "retrieval")
    g.add_conditional_edges(
        "retrieval",
        lambda s: "validate" if s["inquiry"] else "model",
        {"validate": "validate", "model": "model"},
    )
    g.add_edge("model", "validate")
    g.add_edge("validate", END)
    return g.compile()


_GRAPH = _workflow()


def analyze(
    text: str, product: str, block: str = "p07", kind: str = "PROMO", mode: str = "rrf"
) -> dict:
    """Call only after access and manifest checks. All returned offsets are Unicode code points."""
    out: dict = dict(
        disposition="HOLD_ERROR",
        reasons=[],
        atoms=[],
        evidence=[],
        proposal=None,
        ranks=[],
        retrieval_path=[],
        traces={},
        mode=mode,
        model=os.getenv("MODEL_MODE", "fixture"),
        policy=POLICY,
        prompt=PROMPT_ID,
        model_revision=os.getenv("MODEL_REV") or "fixture-v1",
        usage={"calls": 0, "tokens": []},
    )
    if screen(text) != "OK":
        return {**out, "reasons": ["INTAKE_BLOCKED"]}
    if kind not in {"PROMO", "INQUIRY"} or mode not in search.MODES:
        return {**out, "reasons": ["INVALID_REQUEST"]}
    try:
        label = load(product)
        if label.product != product:
            raise ValueError("NO_ELIGIBLE_SOURCE")
        with tracing_context(enabled=False):
            return _GRAPH.invoke(
                {
                    "text": text,
                    "label": label,
                    "mode": mode,
                    "block": block,
                    "inquiry": kind == "INQUIRY",
                    "result": out,
                }
            )["result"]
    except (TimeoutError, httpx.TimeoutException):
        reason = "MODEL_TIMEOUT"
    except httpx.HTTPError:
        reason = "MODEL_UNAVAILABLE"
    except (ValueError, KeyError, RuntimeError, OSError) as error:
        public = {
            "INVALID_MODEL_OUTPUT",
            "NO_ELIGIBLE_SOURCE",
            "MODEL_BUDGET",
            "MODEL_CONFIG",
            "INVALID_CITATION",
            "ATOM_BOUNDS",
            "MISSING_ATOM",
            "EMPTY_INDEX",
            "INPUT_BOUNDS",
            "INDEX_MANIFEST_MISMATCH",
            "SOURCE_HASH_MISMATCH",
            "UNTRUSTED_SOURCE",
            "EMBEDDING_CONTEXT_EXCEEDED",
        }
        reason = str(error) if str(error) in public else "ANALYSIS_FAILED"
    return {
        **out,
        "disposition": "HOLD_ERROR",
        "reasons": [reason],
        "proposal": None,
        "evidence": [],
        "atoms": [],
    }
