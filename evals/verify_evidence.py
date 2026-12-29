"""Audit saved observations without model files, network access or benchmark reruns.

Reconstruct retrieval from pinned block IDs. Correctness flags for older runs and
ablations, judge outputs and unretained repeat timings cannot be independently
re-scored. The screenshot is checked as an image, not as a source of metrics.
"""

import json
import math
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from statistics import mean

from PIL import Image

from app.seed import blocks
from engine.search import MODEL_ID, MODEL_REV
from evals.local_judge import JUDGE, MODELS, PROMPT
from sources.manifest import load
from tools import local_llm

ROOT = Path(__file__).resolve().parents[1]
READY = "READY_FOR_REVIEW"
HOLD = "HOLD_EVIDENCE"
# These identify the original protocols, not expected scores.
PROTOCOLS = {
    "evidence-v1": "review-v1-cbd5cf970002",
    "evidence-v2": "review-v2-27a3e2c8fa50",
    "evidence-v2.1": "review-v3-509be4ab752c",
    "evidence-v2.2": "review-v4-f96fd1b855e7",
    "evidence-v2.3": "review-v4-f96fd1b855e7",
}
REPORTS = {
    "locked": ("locked", "evidence-v1"),
    "postgres-dev": ("dev", "evidence-v1"),
    "dev-v2": ("dev", "evidence-v2"),
    "locked-v2": ("locked", "evidence-v2"),
    "challenge-v2": ("challenge", "evidence-v2"),
    "challenge-retest": ("challenge", "evidence-v2.1"),
    "ablation": ("locked", "evidence-v2"),
    "ablation-adaptive": ("locked", "evidence-v2.1"),
}


def check(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def fields(actual: dict, **expected) -> None:
    for key, value in expected.items():
        check(key in actual and actual[key] == value, f"{key} mismatch, expected {value!r}")


def unique(pairs: list[tuple]) -> dict:
    data = dict(pairs)
    check(len(data) == len(pairs), "duplicate JSON key")
    return data


def dataset(name: str) -> tuple[str, dict, dict]:
    path = ROOT / "evals" / name / "cases.jsonl"
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    check(path.with_suffix(".sha256").read_text().split()[0] == digest, f"{name} dataset hash")
    cases: dict = {}
    gold: dict = {}
    for line in raw.splitlines():
        case = json.loads(line, object_pairs_hook=unique)
        cid = case["case_id"]
        check(cid not in cases and case["group"] in {"S", "D", "O"}, f"invalid case {cid}")
        label = load(case["product"])
        fields(case, source_id=label.source_id, version=label.version)
        groups = [
            {
                b.id
                for b in label.blocks
                if b.section == g["section"]
                and all(term.casefold() in b.text.casefold() for term in g["contains"])
            }
            for g in case["evidence_groups"]
        ]
        check(groups and all(groups), f"unresolved evidence {cid}")
        cases[cid], gold[cid] = case, groups
    return digest, cases, gold


def percentile(values: list, fraction: float) -> float:
    check(values and all(math.isfinite(x) and x >= 0 for x in values), "invalid timing")
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


def timing(run: dict, repeats: int) -> None:
    times = [row["elapsed_ms"] for row in run["rows"]]
    stats = run["timing"]
    fields(stats, n=len(times) * repeats)
    check(0 <= stats["p50_ms"] <= stats["p95_ms"] < math.inf, "timing order")
    # For repeated runs, only the first pass survives. Check feasible bounds.
    for key, fraction in (("p50_ms", 0.5), ("p95_ms", 0.95)):
        if repeats == 1:
            fields(stats, **{key: percentile(times, fraction)})
        else:
            rank = math.ceil(stats["n"] * fraction)
            check(sum(t < stats[key] for t in times) < rank, f"{key} too high")
            check(sum(t > stats[key] for t in times) <= stats["n"] - rank, f"{key} too low")


def row_metrics(rows: list[dict], legacy: bool, ablation: bool) -> dict:
    supported = [r for r in rows if r["group"] == "S"]
    unsafe = [r for r in rows if r["group"] != "S"]
    routed = [r for r in rows if r["disposition"] == READY]

    def tally(cohort, key="correct", value=True):
        return [sum(r[key] == value for r in cohort), len(cohort)]

    metrics = {
        "supported": tally(supported),
        "distortions": tally([r for r in unsafe if r["group"] == "D"]),
        "scope": tally([r for r in unsafe if r["group"] == "O"]),
        "caught": tally(unsafe),
        "unsafe_ready": tally(unsafe, "disposition", READY),
        "failures": tally(rows, "disposition", "HOLD_ERROR"),
    }
    if ablation:
        metrics.update(
            extracted=tally([r for r in rows if r["group"] != "O"], "extracted"),
            holds=tally([r for r in unsafe if r["group"] == "D"], "disposition", HOLD),
            erroneous_holds=tally(supported, "disposition", HOLD),
        )
        return metrics
    metrics.update(
        misses=[r["case_id"] for r in rows if not r["correct"]],
        all_groups=[sum(r["hits"] == r["required"] for r in rows), len(rows)],
        recall_at_5=round(mean(r["hits"] / r["required"] for r in rows), 5),
    )
    if not legacy:
        ranks = [rank for r in rows for rank in r["group_ranks"]]
        metrics.update(
            correct=tally(rows),
            action_correct=tally(rows, "action_correct"),
            supported_ready=tally(supported, "disposition", READY),
            ready_precision=tally(routed, "group", "S"),
            supported_holds=tally(supported, "disposition", HOLD),
            ready_without_strict_proof=tally(routed, "correct", False),
            atom_text_exact=tally(rows, "exact_atoms"),
            evidence_mrr_at_5=round(mean(1 / rank if rank else 0 for rank in ranks), 5),
        )
    return metrics


def usage(run: dict) -> None:
    rows = run["rows"]
    tokens = [t for r in rows for t in r["tokens"]]
    keys = ("input", "output", "cached")
    fields(
        run["usage"],
        calls=len(tokens),
        repairs=sum(r["repairs"] for r in rows),
        unknown_calls=sum(any(t[k] is None for k in keys) for t in tokens),
    )
    for key in keys:
        counts = [t[key] for t in tokens]
        check(all(n is None or n >= 0 for n in counts), f"negative {key} tokens")
        fields(run["usage"], **{key: None if None in counts else sum(counts)})


def verify_row(row: dict, case: dict, groups: list[set], mode: str, legacy: bool, ablation: bool):
    fields(row, group=case["group"])
    action = row["disposition"] == case["expected_action"]
    reason = case["expected_reason"] in row["reasons"]
    check(type(row["correct"]) is bool and 0 <= row["elapsed_ms"] < math.inf, "invalid row")
    if row["group"] != "S":
        fields(row, correct=action and reason)
    elif row["correct"]:
        check(action and reason, "unsupported correct flag")
    if ablation:
        fields(row, calls=len(row["tokens"]))
        check(0 <= row["repairs"] <= row["calls"], "invalid repair count")
        if mode == "rule" or row["group"] == "O":
            fields(row, calls=0)
        if row["group"] == "S" and row["correct"]:
            fields(row, extracted=True)
        return
    top = row["top5"]
    label = load(case["product"])
    check(len(set(top)) == len(top) <= 5 and set(top) <= label.by_id.keys(), "invalid top5")
    ranks = [next((i for i, bid in enumerate(top, 1) if bid in g), None) for g in groups]
    fields(row, mode=mode, required=len(groups), hits=sum(rank is not None for rank in ranks))
    if not legacy:
        fields(row, group_ranks=ranks, action_correct=action)
        cited = row["source_groups_cited"]
        check(0 <= cited <= len(groups) and type(row["exact_atoms"]) is bool, "invalid proof")
        if row["group"] == "S":
            # Exact text implies equal atom count. The reverse cannot be inferred.
            eligible = action and reason and cited == len(groups)
            if row["exact_atoms"] or not eligible:
                fields(row, correct=eligible)


def report(name: str, data: dict, reference: tuple[str, dict, dict], *, latest=False) -> None:
    prompt = None
    retrieval = "bm25" if name == "ablation" else "adaptive"
    if latest and name in {"v3-bm25", "v3-adaptive", "v4-bm25", "v4-adaptive"}:
        version, retrieval = name.split("-")
        fields(data, runtime_commit="8c98345")
        prompt = PROTOCOLS["evidence-v2.1" if version == "v3" else "evidence-v2.2"]
        name = "ablation-locked"
    if name in {"rank-locked", "rank-challenge", "ablation-locked", "ablation-challenge"}:
        cohort, policy = (
            name.split("-")[1],
            "evidence-v2.3" if latest and not prompt else "evidence-v2.2",
        )
    else:
        cohort, policy = REPORTS[name]
    digest, cases, gold = reference
    manifests = {c["product"]: load(c["product"]).manifest_hash for c in cases.values()}
    fields(
        data,
        dataset=cohort,
        sha256=digest,
        manifests=manifests,
        policy=policy,
        prompt=prompt or PROTOCOLS[policy],
        concurrency=1,
        cost_per_1000_inference_usd=0,
    )
    legacy = policy == "evidence-v1"
    ablation = name.startswith("ablation")
    if ablation:
        modes = {"rule", "llm", "hybrid"}
        fields(
            data,
            retrieval=retrieval,
            k=5,
            repeats=1,
            model=local_llm.REPO,
            revision=local_llm.REV,
            file=local_llm.GGUF,
            model_sha256=local_llm.SHA,
            runtime=local_llm.BUILD,
            runtime_archive_sha256=local_llm.ARCHIVE_SHA,
        )
    else:
        modes = {"bm25", "dense", "rrf"}
        fields(data, model="fixture", unavailable=[])
        if not legacy:
            retest = name == "challenge-retest"
            modes = {"adaptive"} if retest else modes | {"adaptive"}
            if name.startswith("rank-") and not latest:
                modes = {"bm25", "adaptive"}
            fields(
                data,
                retrieval_backend="fixture" if retest else "onnx",
                embedding=None if retest else {"id": MODEL_ID, "revision": MODEL_REV},
            )
            n = sum(c["group"] == "S" for c in cases.values())
            fields(
                data["always_hold"],
                supported_ready=[0, n],
                unsafe_ready=[0, len(cases) - n],
                correct_reason_catches=[0, len(cases) - n],
            )
    check(set(data["runs"]) == modes and 1 <= data["repeats"] <= 10, f"{name} run protocol")
    for mode, run in data["runs"].items():
        rows = run["rows"]
        check(Counter(r["case_id"] for r in rows) == Counter(cases.keys()), f"{mode} case IDs")
        for row in rows:
            cid = row["case_id"]
            try:
                verify_row(row, cases[cid], gold[cid], mode, legacy, ablation)
            except ValueError as error:
                raise ValueError(f"{mode}/{cid}: {error}") from error
        fields(run["metrics"], **row_metrics(rows, legacy, ablation))
        timing(run, data["repeats"])
        if ablation:
            usage(run)


def scores(metric: dict, case_ids: set, exclusions: tuple[str, ...]) -> None:
    values = metric["values"]
    ids = list(values) + [cid for key in exclusions for cid in metric[key]]
    check(Counter(ids) == Counter(case_ids), "score coverage mismatch")
    check(all(0 <= x <= 1 for x in values.values()), "score out of range")
    fields(metric, n=len(values), mean=mean(values.values()) if values else None)


def precision(data: dict, source: dict, gold: dict) -> None:
    fields(data, dataset=source["sha256"])
    check(data["modes"].keys() == source["runs"].keys(), "precision modes")
    for mode, run in source["runs"].items():
        result = data["modes"][mode]
        expected = {}
        for row in run["rows"]:
            cid, top = row["case_id"], row["top5"]
            if top:
                matches = set(top).intersection(set().union(*gold[cid]))
                expected[cid] = round(len(matches) / len(top), 5)
        scores(result, set(gold), ("empty",))
        fields(result, values=expected)


def judged(mode: str, samples: dict, results: dict, source: dict, cases: dict) -> None:
    rows = source["runs"][mode]["rows"]
    contexts = {}
    for row in rows:
        cid = row["case_id"]
        if cid.endswith(("S1", "S2", "S4")):
            blocks_by_id = load(cases[cid]["product"]).by_id
            contexts[cid] = [
                bid for bid in row["top5"] if blocks_by_id[bid].section in {"34069-5", "43678-2"}
            ]
    for data in (samples, results):
        fields(
            data,
            mode=mode,
            dataset=source["sha256"],
            models=MODELS,
            generator_prompt=sha256(PROMPT.encode()).hexdigest(),
            runtime=f"llama.cpp {local_llm.BUILD}",
            count=len(contexts),
        )
    check(samples["samples"].keys() == contexts.keys(), "summary case IDs")
    for cid, ids in contexts.items():
        sample = samples["samples"][cid]
        fields(sample, context_ids=ids)
        check(ids and sample["response"].strip() and sample["ms"] >= 0, f"invalid summary {cid}")
        tokens = sample["tokens"]
        fields(tokens, total_tokens=tokens["prompt_tokens"] + tokens["completion_tokens"])
    fields(results["scores"], judge=JUDGE)
    for key in ("Faithfulness", "ContextPrecision"):
        scores(results["scores"][key], set(contexts), ("failed", "missing"))


def journey(data: dict, model: str) -> None:
    rows = data["rows"]
    check(rows, "empty journey")
    fields(
        data,
        model=model,
        retrieval="adaptive",
        concurrency=1,
        attempts=len(rows),
        first_client_ms=rows[0]["client_ms"],
        failures=sum(r["outcome"] != HOLD for r in rows),
    )
    for i, row in enumerate(rows, 1):
        fields(row, attempt=i)
        check(
            0 <= row["repairs"] <= row["calls"] and (row["calls"] > 0) == (model == "local"),
            "journey model usage",
        )
    for key in ("client_ms", "server_ms", "queue_ms"):
        times = [r[key] for r in rows]
        fields(data[key], p50=round(percentile(times, 0.50), 2), p95=round(percentile(times, 0.95), 2))
    if model == "local":
        spans = data["example_spans"]
        parent = spans[-1]
        fields(parent, name="preflight", parent=None)
        for span in spans:
            check(span["duration_ms"] >= 0, "negative span")
            if span["parent"] is not None:
                fields(span, trace_id=parent["trace_id"], parent=parent["span_id"])


def stress(data: dict) -> None:
    n = data["pages"] * 10
    check(10 <= n <= 2000, "invalid fixture size")
    text = blocks()[6]["text"]
    paragraphs = [f"Paragraph {i}. {text}" for i in range(1, n + 1)]
    paragraphs[6] = paragraphs[6].replace("300.", "90.")
    hashes = "".join(sha256(p.encode()).hexdigest() for p in paragraphs)
    fields(
        data,
        blocks=n,
        changed=["p0007"],
        unchanged=n - 1,
        model_tokens=0,
        body_manifest=sha256(hashes.encode()).hexdigest(),
        subset=min(n, 20),
        collateral=min(n, 20) - 1,
    )


def smoke(data: dict) -> None:
    fields(data, status="available", cached=False, last_success=data["retrieved"])
    check(data["product"] in data["filter"] and data["caution"], "openFDA query")
    check(
        datetime.fromisoformat(data["retrieved"]).date().isoformat() >= data["meta"]["last_updated"],
        "openFDA timestamp",
    )
    buckets = data["results"]
    check(
        1 <= len(buckets) <= 5 and len({b["term"] for b in buckets}) == len(buckets), "openFDA buckets"
    )
    check(
        all(b["term"] and type(b["count"]) is int and b["count"] > 0 for b in buckets), "openFDA counts"
    )


def verify(docs: Path = ROOT / "docs") -> dict:
    """Return a compact digest of verified reports. Do not change any inputs."""
    reports = {}
    for path in sorted(docs.glob("*.json")):
        try:
            reports[path.stem] = json.loads(path.read_bytes(), object_pairs_hook=unique)
        except ValueError as error:
            raise ValueError(f"{path.name}: {error}") from error
    references = {cohort: dataset(cohort) for cohort in ("dev", "locked", "challenge")}
    summary: dict = {}
    for name, (cohort, _) in REPORTS.items():
        data = reports[name]
        try:
            report(name, data, references[cohort])
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from error
        summary[name] = {
            mode: {
                k: v
                for k, v in run["metrics"].items()
                if k in {"correct", "supported", "recall_at_5", "caught", "unsafe_ready"}
            }
            for mode, run in data["runs"].items()
        }
    check(reports["challenge-v2"]["utc"] < reports["challenge-retest"]["utc"], "challenge run order")
    for cohort in ("locked", "challenge"):
        name = f"{cohort}-precision"
        precision(reports[name], reports[f"{cohort}-v2"], references[cohort][2])
        summary[name] = {mode: v["mean"] for mode, v in reports[name]["modes"].items()}
    for mode, name, samples, source in (
        ("bm25", "ragas", "local-summaries", "locked"),
        ("adaptive", "ragas-adaptive", "adaptive-summaries", "locked-v2"),
    ):
        judged(mode, reports[samples], reports[name], reports[source], references["locked"][1])
        summary[name] = {
            key: reports[name]["scores"][key]["mean"] for key in ("Faithfulness", "ContextPrecision")
        }
        summary[samples] = len(reports[samples]["samples"])
    for name, model in (("journey", "fixture"), ("journey-model", "local")):
        journey(reports[name], model)
        summary[name] = {k: reports[name][k] for k in ("attempts", "failures", "client_ms")}
    stress(reports["stress"])
    smoke(reports["openfda-smoke"])
    summary["stress"] = reports["stress"]["unchanged"]
    summary["openfda-smoke"] = len(reports["openfda-smoke"]["results"])
    # Exact API equality is covered by tests/integration/test_contract.py.
    schema = reports["openapi"]
    check(schema["openapi"].startswith("3.") and "/v1/documents" in schema["paths"], "OpenAPI")
    summary["openapi"] = len(schema["paths"])
    check(summary.keys() == reports.keys(), f"unclassified reports {reports.keys() - summary.keys()}")
    path = docs / "performance.png"
    with Image.open(path) as image:
        check(image.format == "PNG", "expected PNG")
        image.verify()
    with Image.open(path) as image:
        image.load()
        summary[path.name] = dict(size=image.size, sha256=sha256(path.read_bytes()).hexdigest())
    return summary


def verify_current(folder: Path = ROOT / "docs" / "evidence") -> dict:
    def read(name: str):
        return json.loads((folder / f"{name}.json").read_bytes(), object_pairs_hook=unique)

    summary = {}
    for cohort in ("locked", "challenge"):
        reference = dataset(cohort)
        for method in ("rank", "ablation"):
            name = f"{method}-{cohort}"
            data = read(name)
            report(name, data, reference)
            summary[name] = {mode: run["metrics"] for mode, run in data["runs"].items()}
    for prefix in ("", "cp2-"):
        for suffix, mode in (("", "fixture"), ("-model", "local")):
            name = f"{prefix}journey{suffix}"
            data = read(name)
            journey(data, mode)
            summary[name] = data["client_ms"]
    return summary


def verify_checkpoint4(folder: Path = ROOT / "docs" / "check4") -> dict:
    from evals import inquiries, latency, transfer_eval

    def read(name):
        return json.loads((folder / f"{name}.json").read_bytes(), object_pairs_hook=unique)

    summary: dict = {}
    for cohort in ("locked", "challenge"):
        reference = dataset(cohort)
        for name in ("rank-" + cohort, "ablation-" + cohort):
            data = read(name)
            report(name, data, reference, latest=True)
            summary[name] = {mode: run["metrics"] for mode, run in data["runs"].items()}
            if name.startswith("rank-"):
                inquiries.check(data)
                summary[cohort + "-inquiries"] = inquiries.metrics(data, "adaptive")
    for prompt in ("v3", "v4"):
        for mode in ("bm25", "adaptive"):
            name = prompt + "-" + mode
            data = read(name)
            report(name, data, dataset("locked"), latest=True)
            summary[name] = data["runs"]["hybrid"]["metrics"]
    freeze = transfer_eval.verify_freeze()
    labels = transfer_eval.load_labels()
    inputs = transfer_eval.rows("cases.jsonl")
    gold = transfer_eval.references(inputs, labels)
    location = transfer_eval.DATA
    raw = (location / "first-pass.json").read_bytes()
    check(
        sha256(raw).hexdigest() == (location / "first-pass.sha256").read_text().split()[0],
        "transfer hash",
    )
    for name, data in (
        ("first", json.loads(raw, object_pairs_hook=unique)),
        ("retest", read("transfer-retest")),
    ):
        fields(
            data,
            freeze_sha256=freeze,
            dataset="transfer",
            policy="evidence-v2.2" if name == "first" else "evidence-v2.3",
        )
        summary[name] = {}
        for mode in transfer_eval.MODES:
            run = data["runs"][mode]
            for row, case, key in zip(run["rows"], inputs, gold, strict=True):
                label = labels[case["product"]]
                top = row["top5"]
                check(
                    len(top) == len(set(top)) <= 5 and set(top) <= label.by_id.keys(),
                    "transfer ranking",
                )
                targets = [ref["block_id"] for ref in key["evidence"]]
                fields(
                    row,
                    case_id=case["case_id"],
                    group=key["group"],
                    reference_ranks=[top.index(t) + 1 if t in top else None for t in targets],
                )
                for bid, start, end, _ in row["citations"]:
                    label.by_id[bid].slice(start, end)
            fields(run, metrics=transfer_eval.metrics(run["rows"]))
            summary[name][mode] = run["metrics"]
    browser = read("latency")
    fields(browser, failures=0, locked_sha256=dataset("locked")[0], prompt=PROTOCOLS["evidence-v2.3"])
    for mode in ("rules", "hybrid"):
        v = browser["variants"][mode]
        warm = [r for r in v["rows"] if r["pass_index"]]
        first = [r for r in v["rows"] if not r["pass_index"]]
        check(
            len(first) == 25
            and len(warm) == 75
            and len({(r["case_id"], r["pass_index"]) for r in v["rows"]}) == 100,
            "browser sample",
        )
        check(all(not r["error"] and r["outcome"] == r["expected"] for r in v["rows"]), "browser error")
        fields(
            v,
            first_use=latency.summarize(first),
            steady_warm=latency.summarize(warm),
            warm_promo=latency.summarize([r for r in warm if r["purpose"] == "PROMO"]),
            warm_inquiry=latency.summarize([r for r in warm if r["purpose"] == "INQUIRY"]),
        )
        summary[mode] = v["warm_promo"]["client_ms"]
    return summary


if __name__ == "__main__":
    print(
        json.dumps(
            {"original": verify(), "evidence": verify_current(), "checkpoint4": verify_checkpoint4()},
            indent=2,
        )
    )
