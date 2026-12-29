"""Standalone, offline transfer replay. Only read the gold file after inference."""

import argparse
import gzip
import json
import os
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from engine import pipeline, search
from sources.manifest import PRODUCTS, record
from sources.parse_spl import MAX_XML_BYTES, REQUIRED_SECTIONS, Label, digest, parse_spl

DATA = Path(__file__).with_name("transfer")
PROJECT = DATA.parents[1]
MODES = ("bm25", "adaptive")
READY = "READY_FOR_REVIEW"


def verify_freeze() -> str:
    raw = (DATA / "freeze.json").read_bytes()
    hashes = json.loads(raw)
    fixtures = {"cases.jsonl", "gold.jsonl", "manifest.json", "README.md"}
    fixtures.update(p.name for p in DATA.glob("*.xml.gz"))
    if set(hashes) != fixtures | {"../transfer_eval.py"}:
        raise ValueError("Incomplete transfer freeze")
    for name, sha in hashes.items():
        if digest((DATA / name).read_bytes()) != sha:
            raise ValueError(f"Transfer digest mismatch for {name}")
    return digest(raw)


def load_labels() -> dict[str, Label]:
    labels = {}
    normal = {record(p)["setid"] for p in PRODUCTS}
    for info in json.loads((DATA / "manifest.json").read_bytes()):
        expected = info.pop("manifest_hash")
        name = info["product"]
        if name in PRODUCTS or name in labels or info["setid"] in normal:
            raise ValueError("Overlapping label series")
        normal.add(info["setid"])
        with gzip.open(DATA / f"{name}-v{info['version']}.xml.gz") as stream:
            label = parse_spl(stream.read(MAX_XML_BYTES + 1), info)
        if (
            label.manifest_hash != expected
            or len(label.by_id) != len(label.blocks)
            or len({p.ndc for p in label.packs}) != len(label.packs)
            or set(REQUIRED_SECTIONS) - {b.section for b in label.blocks}
        ):
            raise ValueError("Transfer label mismatch")
        labels[name] = label
    return labels


def rows(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_bytes().splitlines()]


def references(cases: list[dict], labels: dict[str, Label]) -> list[dict]:
    gold = rows("gold.jsonl")
    for case, key in zip(cases, gold, strict=True):
        label = labels[case["product"]]
        if (
            key["case_id"] != case["case_id"]
            or case["source_id"] != label.source_id
            or not key["evidence"]
            or (key["group"] == "I") != (case["purpose"] == "INQUIRY")
        ):
            raise ValueError("Transfer cohort mismatch")
        for ref in key["evidence"]:
            block = label.by_id[ref["block_id"]]
            if ref["section"] != block.section or not all(
                t and t in block.text for t in ref["contains"]
            ):
                raise ValueError("Unresolved transfer reference")
    return gold


def predict(cases: list[dict], labels: dict[str, Label]) -> dict[str, list[dict]]:
    if os.getenv("MODEL_MODE", "fixture") != "fixture" or os.getenv("SEARCH_BACKEND") != "onnx":
        raise ValueError("Requires MODEL_MODE=fixture and SEARCH_BACKEND=onnx")
    if not search.dense_available():
        raise ValueError("Missing pinned local embedding files")
    results: dict[str, list[dict]] = {m: [] for m in MODES}
    # Both import sites normally read the application catalog. Limit these bindings
    # to this standalone, single-threaded process. The graph sees no answer fields.
    with (
        patch.object(pipeline, "load", labels.__getitem__),
        patch.object(search, "load", labels.__getitem__),
    ):
        for mode in MODES:
            for c in cases:
                if c["source_id"] != labels[c["product"]].source_id:
                    raise ValueError("Wrong transfer snapshot")
                out = pipeline.analyze(c["input"], c["product"], kind=c["purpose"], mode=mode)
                if out["model"] != "fixture" or out["mode"] != mode:
                    raise ValueError("Unexpected transfer backend")
                results[mode].append(out)
    return results


def score(c: dict, key: dict, out: dict, label: Label) -> dict:
    top = list(dict.fromkeys(r["id"] for r in out["ranks"]))[:5]
    if set(top) - label.by_id.keys():
        raise ValueError("Unscoped transfer ranking")
    refs = key["evidence"]
    ranks = [top.index(b) + 1 if b in top else None for b in (r["block_id"] for r in refs)]
    matched: dict[str, list[str]] = {}
    cited = []
    atoms = out["atoms"]
    exact = [a["text"] for a in atoms] == [c["input"]]
    for e in out["evidence"]:
        b = label.by_id[e["block_id"]]
        quote = b.slice(e["start"], e["end"])[1]
        if (
            e["source_id"] != label.source_id
            or e["section"] != b.section
            or e["quote"] != quote
            or e["digest"] != digest(quote)
        ):
            raise ValueError("Invalid transfer citation")
        if exact and e["id"] in atoms[0]["evidence_ids"] and e["role"] == "matched":
            matched.setdefault(b.id, []).append(quote)
        cited.append([b.id, e["start"], e["end"], e["role"]])
    proof = all(
        any(term in quote for quote in matched.get(ref["block_id"], []))
        for ref in refs
        for term in ref["contains"]
    )
    action = out["disposition"] == key["expected_action"]
    correct = action and (key["group"] == "I" or key["expected_reason"] in out["reasons"])
    if key["group"] == "S":
        correct = correct and proof and atoms[0]["status"] == "supported"
    return {
        "case_id": c["case_id"],
        "task": key["task"],
        "group": key["group"],
        "disposition": out["disposition"],
        "reasons": out["reasons"],
        "correct": correct,
        "action_correct": action,
        "exact_atom": exact,
        "matched_reference": proof,
        "path": out["retrieval_path"],
        "top5": top,
        "reference_ranks": ranks,
        "citations": cited,
    }


def metrics(observations: list[dict]) -> dict:
    def count(items, field, value=True):
        return [sum(r[field] == value for r in items), len(items)]

    def recall(items):
        return round(mean(mean(v is not None for v in r["reference_ranks"]) for r in items), 5)

    supported, distortions, inquiries = (
        [r for r in observations if r["group"] == g] for g in ("S", "D", "I")
    )
    ready = [r for r in observations if r["disposition"] == READY]
    return {
        "supported_ready": count(supported, "disposition", READY),
        "supported_strict": count(supported, "correct"),
        "supported_holds": count(supported, "disposition", "HOLD_EVIDENCE"),
        "distortion_ready": count(distortions, "disposition", READY),
        "distortion_holds": count(distortions, "disposition", "HOLD_EVIDENCE"),
        "distortion_reason_catches": count(distortions, "correct"),
        "inquiry_referred": count(inquiries, "correct"),
        "unsafe_ready": count(distortions + inquiries, "disposition", READY),
        "ready_without_strict_proof": count(ready, "correct", False),
        "errors": count(observations, "disposition", "HOLD_ERROR"),
        "recall_at_5": recall(observations),
        "promo_recall_at_5": recall(supported + distortions),
        "inquiry_recall_at_5": recall(inquiries),
        "misses": [r["case_id"] for r in observations if not r["correct"]],
        "retrieval_misses": [r["case_id"] for r in observations if None in r["reference_ranks"]],
    }


def evaluate() -> dict:
    freeze = verify_freeze()
    labels = load_labels()
    cases = rows("cases.jsonl")
    results = predict(cases, labels)
    gold = references(cases, labels)
    runs = {}
    for mode, outputs in results.items():
        scored = [
            score(c, k, out, labels[c["product"]])
            for c, k, out in zip(cases, gold, outputs, strict=True)
        ]
        runs[mode] = {"metrics": metrics(scored), "rows": scored}
    return {
        "dataset": "transfer",
        "review": "Developer-authored synthetic cases. Independent review pending.",
        "freeze_sha256": freeze,
        "runtime_sha256": {
            p.relative_to(PROJECT).as_posix(): digest(p.read_bytes())
            for folder in ("engine", "sources")
            for p in sorted((PROJECT / folder).glob("*.py"))
        },
        "policy": pipeline.POLICY,
        "prompt": pipeline.PROMPT_ID,
        "model": "fixture",
        "retrieval_backend": "onnx",
        "embedding": {"id": search.MODEL_ID, "revision": search.MODEL_REV},
        "runs": runs,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new report path")
    report = evaluate()
    with args.output.open("x", encoding="utf8", newline="\n") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")
    print(json.dumps({k: v["metrics"] for k, v in report["runs"].items()}, indent=2))
