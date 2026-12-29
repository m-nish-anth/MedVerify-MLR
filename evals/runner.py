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

from engine import search
from engine.model import PROMPT_ID
from engine.pipeline import POLICY, analyze
from engine.search import MODEL_ID, MODEL_REV, dense_available
from sources.manifest import load

ROOT = Path(__file__).parent
READY = "READY_FOR_REVIEW"
DATASETS = ("dev", "locked", "challenge")
MODES = ("dense", "bm25", "rrf", "fixture", "adaptive")
PROBE_QUERY = "indications dosage contraindications warnings"


def read_cases(dataset: str) -> tuple[str, list[dict]]:
    if dataset not in DATASETS:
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
    first = [next((i for i, b in enumerate(top, 1) if b in g), None) for g in groups]
    hits = sum(rank is not None for rank in first)
    cited = {e["block_id"] for e in result["evidence"]}
    verified = (
        result["disposition"] == c["expected_action"] and c["expected_reason"] in result["reasons"]
    )
    exact_atoms = [a["text"] for a in result["atoms"]] == c["gold_atoms"]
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
        action_correct=result["disposition"] == c["expected_action"],
        exact_atoms=exact_atoms,
        group_ranks=first,
        source_groups_cited=sum(bool(g & cited) for g in groups),
        path=result.get("retrieval_path", []),
        stages_ms=result.get("traces", {}),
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
    supported = [r for r in rows if r["group"] == "S"]
    routed = [r for r in rows if r["disposition"] == READY]
    rank_den = [rank for row in rows for rank in row["group_ranks"]]
    ready = sum(r["disposition"] == READY for r in supported)
    return dict(
        correct=[sum(r["correct"] for r in rows), len(rows)],
        action_correct=[sum(r["action_correct"] for r in rows), len(rows)],
        supported_ready=[ready, len(supported)],
        ready_precision=[ready, len(routed)],
        supported_holds=[sum(r["disposition"] == "HOLD_EVIDENCE" for r in supported), len(supported)],
        ready_without_strict_proof=[sum(not r["correct"] for r in routed), len(routed)],
        atom_text_exact=[sum(r["exact_atoms"] for r in rows), len(rows)],
        evidence_mrr_at_5=round(mean(1 / r if r else 0 for r in rank_den), 5),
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


def _warmup(cases: list[dict], mode: str, dense: bool) -> dict:
    """Prime each product index, then exercise every graph path in the workload."""
    start = perf_counter()
    products = sorted({c["product"] for c in cases})
    probes = []
    for product in products:
        # NDC/strength pins and inquiries bypass adaptive semantic search. A short
        # unpinned search also exercises the actual vector store (ONNX or pgvector).
        before = perf_counter()
        hits = search.search(load(product), PROBE_QUERY, mode=mode, inquiry=False)
        elapsed = round(1000 * (perf_counter() - before), 3)
        if not hits or hits[0].mode != mode:
            raise RuntimeError(f"Search warmup failed for {product} in {mode}")
        hit = hits[0]
        if (
            dense
            and mode in {"adaptive", "dense", "rrf"}
            and not hit.path.endswith(("+onnx", "+pgvector"))
        ):
            raise RuntimeError(f"Semantic warmup failed for {product} in {mode}")
        probes.append(dict(product=product, index=hit.index_id, path=hit.path, elapsed_ms=elapsed))

    observations = []
    paths = {probe["path"] for probe in probes}
    for case in cases:
        row = _observe(case, mode)
        if row["mode"] != mode:
            raise RuntimeError("Requested retrieval backend unavailable")
        paths.update(row["path"])
        observations.append(
            dict(
                case_id=row["case_id"],
                product=case["product"],
                path=row["path"],
                disposition=row["disposition"],
                elapsed_ms=row["elapsed_ms"],
            )
        )
    return dict(
        elapsed_ms=round(1000 * (perf_counter() - start), 3),
        n=len(probes) + len(observations),
        probe_n=len(probes),
        case_n=len(observations),
        products=products,
        paths=sorted(paths),
        probe_query=PROBE_QUERY,
        probes=probes,
        cases=observations,
    )


def evaluate(dataset: str, modes: list[str], *, repeats: int = 1, output: str | None = None) -> dict:
    if os.getenv("MODEL_MODE", "fixture") != "fixture":
        raise ValueError("This benchmark uses only the no-spend fixture model.")
    if not modes or not 1 <= repeats <= 10 or set(modes) - set(MODES):
        raise ValueError("Invalid modes or repeats")
    sha, cases = read_cases(dataset)
    report: dict = dict(
        dataset=dataset,
        sha256=sha,
        review="engineering challenge set, independent review pending"
        if dataset == "challenge"
        else "seen developer set, second review pending",
        utc=datetime.now(UTC).isoformat(),
        policy=POLICY,
        prompt=PROMPT_ID,
        manifests={c["product"]: load(c["product"]).manifest_hash for c in cases},
        machine=platform.machine(),
        os=platform.system(),
        python=platform.python_version(),
        model="fixture",
        retrieval_backend=os.getenv("SEARCH_BACKEND", "fixture"),
        embedding={"id": MODEL_ID, "revision": MODEL_REV} if dense_available() else None,
        always_hold={
            "supported_ready": [0, sum(c["group"] == "S" for c in cases)],
            "unsafe_ready": [0, sum(c["group"] != "S" for c in cases)],
            "correct_reason_catches": [0, sum(c["group"] != "S" for c in cases)],
            "description": "Reject all with a generic hold. No per-case reason or evidence.",
        },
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
        warmup = _warmup(cases, mode, report["embedding"] is not None)
        samples = []
        rows: list[dict] = []
        rng = random.Random(17)
        for i in range(repeats):
            for c in rng.sample(cases, len(cases)):
                row = _observe(c, mode)
                if row["mode"] != mode:
                    raise RuntimeError("Requested retrieval backend unavailable")
                samples.append(dict(case_id=row["case_id"], repeat=i + 1, elapsed_ms=row["elapsed_ms"]))
                if i == 0:
                    rows.append(row)
                else:
                    base = next(b for b in rows if b["case_id"] == row["case_id"])
                    if any(
                        base[k] != row[k] for k in ("disposition", "reasons", "top5", "group_ranks")
                    ):
                        raise ValueError("Non-reproducible fixture results")
        timings = sorted(sample["elapsed_ms"] for sample in samples)

        def percentile(p: float, values: list[float] = timings):
            return values[math.ceil(len(values) * p) - 1]

        report["runs"][mode] = dict(
            metrics=counts(rows),
            rows=rows,
            timing=dict(
                warmup_ms=[row["elapsed_ms"] for row in warmup["cases"]],
                warmup=warmup,
                samples=samples,
                n=len(timings),
                p50_ms=percentile(0.5),
                p95_ms=percentile(0.95),
            ),
        )
    if output:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8", newline="\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", default="dev", choices=DATASETS)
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
