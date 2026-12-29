"""Developer metamorphic test of count and container phrasing on seen catalogue entries."""

import argparse
import json
import os
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import httpx

from engine.model import PROMPT_ID
from engine.pipeline import POLICY, analyze
from sources.manifest import load
from tools import local_llm

# Manually listed from the pinned packaging tables. Freeze the expected count and
# presentation independently of the atom parser, decision rules and search rank.
CATALOG = {
    "NORVASC": {
        "58151-353-77": 90,
        "58151-354-77": 90,
        "58151-354-88": 100,
        "58151-354-30": 300,
        "58151-355-77": 90,
        "58151-355-88": 100,
    },
    "LIPITOR": {"58151-155-77": 90, "58151-156-77": 90, "58151-157-77": 90, "58151-158-77": 90},
    "COZAAR": {
        "78206-121-01": 90,
        "78206-122-01": 30,
        "78206-122-02": 90,
        "78206-123-01": 30,
        "78206-123-02": 90,
    },
    "ZOCOR": {
        "78206-180-01": 30,
        "78206-180-02": 90,
        "78206-181-01": 30,
        "78206-181-02": 90,
        "78206-182-01": 30,
        "78206-182-02": 90,
    },
    "PLAVIX": {"0024-1171-90": 90, "0024-1332-30": 30},
}
UNIT_DOSE = {"58151-354-88", "58151-355-88", "0024-1332-30"}
READY = "READY_FOR_REVIEW"


def cases():
    for product, packs in CATALOG.items():
        label = load(product)
        for code, count in packs.items():
            container = "unit-dose package" if code in UNIT_DOSE else "bottle"
            swapped = "bottle" if code in UNIT_DOSE else "unit-dose package"
            (source,) = [p for p in label.packs if p.ndc == code]
            if (source.container, source.count) != (container, count):
                raise ValueError("Pinned package reference changed")
            for j, pattern in enumerate(
                (
                    f"NDC {code}: {{}} tablets per {{}}.",
                    f"Each {{}} of NDC {code} contains {{}} tablets.",
                )
            ):
                original = (
                    pattern.format(count, container) if j == 0 else pattern.format(container, count)
                )
                for i, (n, pack, reason) in enumerate(
                    (
                        (count, container, "SUPPORTED"),
                        (30 if count == 90 else 90, container, "VALUE_BINDING_MISMATCH"),
                        (count, swapped, "CONTAINER_MISMATCH"),
                    )
                ):
                    yield dict(
                        id=f"{code}-{j}-{i}",
                        product=product,
                        manifest=label.manifest_hash,
                        text=pattern.format(n, pack) if j == 0 else pattern.format(pack, n),
                        reason=reason,
                        proposal=original if i == 1 else None,
                        spans=[list(s) for s in source.spans],
                    )


def reference():
    return {case["id"]: case for case in cases()}


def fingerprint(ref):
    return sha256(json.dumps(ref, sort_keys=True).encode()).hexdigest()


def summarize(ref, rows):
    if list(ref) != [r["id"] for r in rows]:
        raise ValueError("Package coverage or order changed")
    totals = {
        reason: [0, 0] for reason in ("SUPPORTED", "VALUE_BINDING_MISMATCH", "CONTAINER_MISMATCH")
    }
    unsafe = errors = calls = repairs = 0
    for row in rows:
        case = ref[row["id"]]
        reason = case["reason"]
        valid = reason == "SUPPORTED"
        expected = READY if valid else "HOLD_EVIDENCE"
        unsafe += not valid and row["action"] == READY
        errors += row["action"] == "HOLD_ERROR"
        calls += row["calls"]
        repairs += row["repairs"]
        spans = row["spans"]
        for bid, start, end in spans:
            load(case["product"]).by_id[bid].slice(start, end)
        ok = (
            row["action"] == expected
            and row["reasons"] == [reason]
            and row["atoms"] == [case["text"]]
            and row["proposal"] == case["proposal"]
            and all(s in spans for s in case["spans"])
        )
        totals[reason][0] += int(ok)
        totals[reason][1] += 1
    return dict(by_reason=totals, unsafe_ready=unsafe, errors=errors, calls=calls, repairs=repairs)


def evaluate(hybrid: bool):
    ref = reference()
    env = {**local_llm.ENV, "SEARCH_BACKEND": "fixture"}
    if hybrid:
        local_llm.verify(local_llm.ROOT / local_llm.GGUF, local_llm.SHA)
        with httpx.Client(trust_env=False, follow_redirects=False) as client:
            models = client.get(local_llm.BASE + "/models").raise_for_status().json()["data"]
        if [m["id"] for m in models] != [local_llm.ALIAS]:
            raise ValueError("Expected pinned local model")
    else:
        env.update(MODEL_MODE="fixture", MODEL_REV="")
    rows = []
    with patch.dict(os.environ, env):
        for case in ref.values():
            result = analyze(case["text"], case["product"], kind="PROMO", mode="adaptive")
            usage = result.get("usage", {})
            rows.append(
                dict(
                    id=case["id"],
                    action=result["disposition"],
                    reasons=result["reasons"],
                    proposal=result["proposal"],
                    atoms=[a["text"] for a in result["atoms"]],
                    spans=[[e["block_id"], e["start"], e["end"]] for e in result["evidence"]],
                    calls=usage.get("calls", 0),
                    repairs=usage.get("repairs", 0),
                )
            )
    return dict(
        protocol="pack-forms-1",
        sha256=fingerprint(ref),
        policy=POLICY,
        prompt=PROMPT_ID,
        model=local_llm.SHA if hybrid else "fixture",
        backend="fixture",
        retrieval="adaptive",
        metrics=summarize(ref, rows),
        rows=rows,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hybrid", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = evaluate(args.hybrid)
    print(report["policy"], report["metrics"])
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8", newline="\n")
