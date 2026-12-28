"""Replay frozen synthetic developer cases. Deliberately independent of any live session."""

import argparse
import hashlib
import json
import math
import os
import platform
import random
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from time import perf_counter

from engine.model import PROMPT_ID
from engine.pipeline import POLICY, analyze
from engine.search import dense_available
from sources.manifest import load

ROOT = Path(__file__).parent
READY = "READY_FOR_REVIEW"


def read_cases(dataset: str) -> tuple[str, list[dict]]:
    if dataset not in {"dev", "locked"}:
        raise ValueError("unknown dataset")
    path = ROOT / dataset / "cases.jsonl"
    raw = path.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if path.with_suffix(".sha256").read_text().split()[0] != actual:
        raise ValueError("DATASET_HASH_MISMATCH")
    rows = [json.loads(line) for line in raw.splitlines()]
    if len({r["case_id"] for r in rows}) != len(rows):
        raise ValueError("DUPLICATE_CASE")
    return actual, rows


def _observe(c: dict, mode: str) -> dict:
    label = load(c["product"])
    if c["source_id"] != label.source_id:
        raise ValueError("SOURCE_VERSION_MISMATCH")
    start = perf_counter()
    result = analyze(c["input"], c["product"], kind=c["purpose"], mode=mode)
    elapsed = round(1000 * (perf_counter() - start), 3)
    groups = []
    for group in c["evidence_groups"]:
        matches = {
            b.id
            for b in label.blocks
            if b.section == group["section"]
            and all(term.casefold() in b.text.casefold() for term in group["contains"])
        }
        if not matches:
            raise ValueError(f"Unresolved gold evidence for {c['case_id']}")
        groups.append(matches)
    # Round-robin per-atom ranks, deduplicated before the five-block cut.
    top = list(dict.fromkeys(r["id"] for r in result["ranks"]))[:5]
    hits = sum(bool(g.intersection(top)) for g in groups)
    cited = {e["block_id"] for e in result["evidence"]}
    verified = (
        result["disposition"] == c["expected_action"] and c["expected_reason"] in result["reasons"]
    )
    if c["group"] == "S":
        verified = (
            verified and len(result["atoms"]) == len(c["gold_atoms"]) and all(g & cited for g in groups)
        )
    return dict(
        case_id=c["case_id"],
        group=c["group"],
        mode=result["mode"],
        disposition=result["disposition"],
        reasons=result["reasons"],
        correct=verified,
        top5=top,
        hits=hits,
        required=len(groups),
        elapsed_ms=elapsed,
        index=result["ranks"][0]["index"] if top else None,
    )


def counts(rows: list[dict]) -> dict:
    def stat(group: str):
        items = [r for r in rows if r["group"] in group]
        return [sum(r["correct"] for r in items), len(items)]

    unsafe = [r for r in rows if r["group"] != "S"]
    return dict(
        supported=stat("S"),
        distortions=stat("D"),
        scope=stat("O"),
        caught=stat("DO"),
        unsafe_ready=[sum(r["disposition"] == READY for r in unsafe), len(unsafe)],
        failures=[sum(r["disposition"] == "HOLD_ERROR" for r in rows), len(rows)],
        recall_at_5=round(mean(r["hits"] / r["required"] for r in rows), 5),
        all_groups=[sum(r["hits"] == r["required"] for r in rows), len(rows)],
        misses=[r["case_id"] for r in rows if not r["correct"]],
    )


def evaluate(dataset: str, modes: list[str], *, repeats: int = 1, output: str | None = None) -> dict:
    if os.getenv("MODEL_MODE", "fixture") != "fixture":
        raise ValueError("This benchmark uses only the no-spend fixture model.")
    if not modes or not 1 <= repeats <= 10 or set(modes) - {"dense", "bm25", "rrf", "fixture"}:
        raise ValueError("Invalid modes or repeats")
    sha, cases = read_cases(dataset)
    report: dict = dict(
        dataset=dataset,
        sha256=sha,
        review="seen developer set, second review pending",
        utc=datetime.now(UTC).isoformat(),
        policy=POLICY,
        prompt=PROMPT_ID,
        manifests={c["product"]: load(c["product"]).manifest_hash for c in cases},
        machine=platform.machine(),
        os=platform.system(),
        python=platform.python_version(),
        model="fixture",
        cost_per_1000_inference_usd=0,
        concurrency=1,
        repeats=repeats,
        seed=17,
        runs={},
        unavailable=[],
    )
    for mode in dict.fromkeys(modes):
        if mode in {"dense", "rrf"} and not dense_available():
            report["unavailable"].append(mode)
            continue
        warm = [_observe(c, mode)["elapsed_ms"] for c in cases[:: len(cases) // 5]]
        timings = []
        rows: list[dict] = []
        rng = random.Random(17)
        for i in range(repeats):
            for c in rng.sample(cases, len(cases)):
                row = _observe(c, mode)
                if row["mode"] != mode:
                    raise RuntimeError("Requested retrieval backend unavailable")
                timings.append(row["elapsed_ms"])
                if i == 0:
                    rows.append(row)
        timings.sort()

        def percentile(p: float, values: list[float] = timings):
            return values[math.ceil(len(values) * p) - 1]

        report["runs"][mode] = dict(
            metrics=counts(rows),
            rows=rows,
            timing=dict(
                warmup_ms=warm, n=len(timings), p50_ms=percentile(0.5), p95_ms=percentile(0.95)
            ),
        )
    if output:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", default="dev", choices=["dev", "locked"])
    parser.add_argument("--modes", default="bm25,rrf,dense")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--output")
    args = parser.parse_args()
    result = evaluate(args.set, args.modes.split(","), repeats=args.repeats, output=args.output)
    print(
        json.dumps(
            {
                "unavailable": result["unavailable"],
                "runs": {k: v["metrics"] for k, v in result["runs"].items()},
            },
            indent=2,
        )
    )
