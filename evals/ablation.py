"""Isolated, synthetic, loopback-only extraction and review comparison."""

import argparse
import json
import math
import os
import platform
import random
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import httpx

from engine import search
from engine.atoms import screen
from engine.model import DEADLINE, PROMPT_ID, Reviewer
from engine.pipeline import POLICY, analyze
from engine.validate import check_candidate
from evals.runner import READY, read_cases
from sources.manifest import load
from sources.parse_spl import Label
from tools.local_llm import ALIAS, ARCHIVE_SHA, BASE, BUILD, ENV, GGUF, REPO, REV, ROOT, SHA, verify


def _model_only(text: str, label: Label, mode: str = "bm25") -> dict:
    """No rule-derived slices, judgments or correction. No app persistence or review action."""
    usage: dict = {"calls": 0, "tokens": []}
    try:
        if screen(text) != "OK":
            raise ValueError("INTAKE_BLOCKED")
        reviewer = Reviewer(usage)
        parts = reviewer.extract(text)
        pool = {}
        for p in parts:
            blocks = [h.block for h in search.search(label, p.text, mode=mode, k=5)]
            for b in blocks:
                check_candidate(label, b)
            pool[p.id] = blocks
        votes = reviewer.judge(parts, pool)
        reasons = [v.reason for v in votes if v.status != "supported"]
        return dict(
            disposition="HOLD_EVIDENCE" if reasons else READY,
            reasons=reasons or ["SUPPORTED"],
            usage=usage,
            atoms=[p.model_dump() for p in parts],
            evidence=[{"block_id": bid} for v in votes for bid in v.evidence_ids],
        )
    except (TimeoutError, httpx.TimeoutException):
        reason = "MODEL_TIMEOUT"
    except httpx.HTTPError:
        reason = "MODEL_UNAVAILABLE"
    except ValueError as exc:
        reason = (
            str(exc)
            if str(exc)
            in {
                "INVALID_MODEL_OUTPUT",
                "MODEL_BUDGET",
                "INTAKE_BLOCKED",
                "UNTRUSTED_SOURCE",
                "MODEL_CONFIG",
                "INVALID_CITATION",
            }
            else "ANALYSIS_FAILED"
        )
    return dict(disposition="HOLD_ERROR", reasons=[reason], usage=usage, atoms=[], evidence=[])


def _observe(c: dict, variant: str, mode: str = "bm25") -> dict:
    label = load(c["product"])
    if c["source_id"] != label.source_id:
        raise ValueError("SOURCE_VERSION_MISMATCH")
    start = perf_counter()
    if variant == "llm" and c["purpose"] == "PROMO":
        result = _model_only(c["input"], label, mode)
    else:
        result = analyze(c["input"], c["product"], kind=c["purpose"], mode=mode)
    ms = round(1000 * (perf_counter() - start), 3)
    action = result["disposition"]
    usage = result["usage"]
    slices = (
        [c["input"][lo:hi] for lo, hi in usage["spans"]]
        if "spans" in usage
        else [a["text"] for a in result["atoms"]]
    )
    extracted = slices == c["gold_atoms"] if c["purpose"] == "PROMO" else None
    correct = action == c["expected_action"] and c["expected_reason"] in result["reasons"]
    if c["group"] == "S":
        ids = {e["block_id"] for e in result["evidence"]}
        for group in c["evidence_groups"]:
            correct = correct and any(
                b.section == group["section"]
                and all(term.casefold() in b.text.casefold() for term in group["contains"])
                for b in (label.by_id[bid] for bid in ids)
            )
        correct = correct and bool(extracted)
    return dict(
        case_id=c["case_id"],
        group=c["group"],
        disposition=action,
        reasons=result["reasons"],
        correct=correct,
        extracted=extracted,
        elapsed_ms=ms,
        calls=usage["calls"],
        repairs=usage.get("repairs", 0),
        tokens=usage["tokens"],
    )


def _usage(rows: list[dict]) -> dict:
    records = [call for row in rows for call in row["tokens"]]
    usage = dict(
        calls=sum(r["calls"] for r in rows),
        repairs=sum(r["repairs"] for r in rows),
        unknown_calls=sum(any(t[k] is None for k in ("input", "output", "cached")) for t in records),
    )
    for field in ("input", "output", "cached"):
        values = [t[field] for t in records]
        usage[field] = None if None in values else sum(values)
    return usage


def _summarize(rows: list[dict]) -> dict:
    def score(groups, key="correct"):
        cohort = [r for r in rows if r["group"] in groups]
        return [sum(bool(r[key]) for r in cohort), len(cohort)]

    def outcomes(groups, disposition):
        cohort = [r for r in rows if r["group"] in groups]
        return [sum(r["disposition"] == disposition for r in cohort), len(cohort)]

    times = sorted(r["elapsed_ms"] for r in rows)
    n = len(rows)
    return dict(
        metrics=dict(
            supported=score("S"),
            distortions=score("D"),
            scope=score("O"),
            caught=score("DO"),
            unsafe_ready=outcomes("DO", READY),
            failures=outcomes("SDO", "HOLD_ERROR"),
            extracted=score("SD", "extracted"),
            holds=outcomes("D", "HOLD_EVIDENCE"),
            erroneous_holds=outcomes("S", "HOLD_EVIDENCE"),
        ),
        timing=dict(n=n, p50_ms=times[math.ceil(n * 0.5) - 1], p95_ms=times[math.ceil(n * 0.95) - 1]),
        usage=_usage(rows),
        rows=rows,
    )


def evaluate(dataset: str, mode: str = "bm25") -> dict:
    if dataset not in {"dev", "locked", "challenge"}:
        raise ValueError("unknown dataset")
    sha, cases = read_cases(dataset)
    verify(ROOT / GGUF, SHA)
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        models = client.get(BASE + "/models").raise_for_status().json()["data"]
    if [m["id"] for m in models] != [ALIAS]:
        raise ValueError("EXPECTED_LOCAL_SERVER")
    report: dict = dict(
        dataset=dataset,
        sha256=sha,
        utc=datetime.now(UTC).isoformat(),
        review="Seen synthetic cases. Developer labels, independent review pending.",
        manifests={c["product"]: load(c["product"]).manifest_hash for c in cases},
        os=platform.system(),
        machine=platform.machine(),
        python=platform.python_version(),
        model=REPO,
        file=GGUF,
        revision=REV,
        model_sha256=SHA,
        runtime=BUILD,
        runtime_archive_sha256=ARCHIVE_SHA,
        policy=POLICY,
        prompt=PROMPT_ID,
        seed=17,
        repeats=1,
        retrieval=mode,
        k=5,
        concurrency=1,
        deadline_s=DEADLINE,
        cost_per_1000_inference_usd=0,
        runs={},
    )
    order = random.Random(17).sample(cases, len(cases))
    promo = [c for c in cases if c["purpose"] == "PROMO"]
    warm = [next(c for c in promo if c["product"] == name) for name in report["manifests"]]
    for variant in ("rule", "llm", "hybrid"):
        env = ENV if variant != "rule" else {**ENV, "MODEL_MODE": "fixture", "MODEL_REV": ""}
        with patch.dict(os.environ, env):
            search._index.cache_clear()
            cold = _observe(promo[0], variant, mode)
            warmups = [_observe(c, variant, mode) for c in warm]
            rows = [_observe(c, variant, mode) for c in order]
        run = _summarize(rows)
        run["cold_index"] = cold
        run["warmups"] = warmups
        report["runs"][variant] = run
        print(variant, run["metrics"], run["timing"], run["usage"], flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", default="dev", choices=["dev", "locked", "challenge"])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--retrieval", choices=["bm25", "adaptive"], default="bm25")
    args = parser.parse_args()
    result = evaluate(args.set, args.retrieval)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
