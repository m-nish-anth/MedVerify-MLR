"""Compile a compact, offline public snapshot for the Performance view."""

import json
from pathlib import Path
from statistics import mean

from app.insights import FILE
from evals.inquiries import metrics
from evals.verify_evidence import dataset, verify_checkpoint4, verify_checkpoint5

DOCS = Path(__file__).resolve().parents[1] / "docs"


def load(name):
    return json.loads((DOCS / (name + ".json")).read_text("utf8"))


def build():
    current = verify_checkpoint4()
    cp5 = verify_checkpoint5()
    out: dict = {
        "ablations": {},
        "judge": {},
        "latency": {},
        "current": {},
        "transfer": {"first": current["first"]["adaptive"], "retest": cp5["transfer"]},
        "forms": cp5["forms-hybrid"],
    }
    for set_id in ("locked", "challenge"):
        data = load(set_id + "-v2")
        precision = load(set_id + "-precision")
        if precision["dataset"] != data["sha256"]:
            raise ValueError("Unexpected reference set")
        board = {"sha": data["sha256"], "date": data["utc"][:10], "rows": {}}
        for mode in ("adaptive", "bm25", "rrf", "dense"):
            run = data["runs"][mode]
            board["rows"][mode] = {
                **run["metrics"],
                "p95": run["timing"]["p95_ms"],
                "id_precision": precision["modes"][mode]["mean"],
                "missing": [row["case_id"] for row in run["rows"] if row["hits"] != row["required"]],
            }
        board["control"] = data["always_hold"]
        out[set_id] = board
        latest = load("check5/rank-" + set_id)
        live_model = load("check5/ablation-" + set_id)
        gold = dataset(set_id)[2]
        cohort: dict = {
            "date": latest["utc"][:10],
            "sha": latest["sha256"],
            "control": latest["always_hold"],
            "rows": {},
            "inquiry": metrics(latest, "adaptive"),
            "repeats": latest["repeats"],
            "inquiry_ranks": sorted(
                rank
                for row in latest["runs"]["adaptive"]["rows"]
                if row["group"] == "O"
                for rank in row["group_ranks"]
                if rank
            ),
            "model": {
                m: {k: r[k] for k in ("metrics", "timing", "usage")}
                for m, r in live_model["runs"].items()
            },
        }
        for mode in ("adaptive", "bm25", "rrf", "dense"):
            run = latest["runs"][mode]
            precisions = []
            ceilings = []
            for row in run["rows"]:
                if row["top5"]:
                    relevant = set().union(*gold[row["case_id"]])
                    precisions.append(len(relevant.intersection(row["top5"])) / len(row["top5"]))
                    ceilings.append(min(1, len(relevant) / len(row["top5"])))
            timing = run["timing"]
            warmup = timing["warmup"]
            cohort["rows"][mode] = {
                **run["metrics"],
                "p95": run["timing"]["p95_ms"],
                "id_precision": round(mean(precisions), 5),
                "id_ceiling": round(mean(ceilings), 5),
                "n": timing["n"],
                "p50": timing["p50_ms"],
                "warmup_ms": warmup["elapsed_ms"],
                "probes": {p["product"]: p["elapsed_ms"] for p in warmup["probes"]},
                "missing": [r["case_id"] for r in run["rows"] if r["hits"] != r["required"]],
            }
        out["current"][set_id] = cohort
    retest = load("challenge-retest")
    if retest["sha256"] != out["challenge"]["sha"]:
        raise ValueError("Retest drift")
    out["retest"] = retest["runs"]["adaptive"]["metrics"]
    for mode, name in (("bm25", "ragas"), ("adaptive", "ragas-adaptive")):
        judge = load(name)
        if judge["dataset"] != out["locked"]["sha"]:
            raise ValueError("Judge cohort mismatch")
        out["judge"][mode] = {
            k: {j: judge["scores"][k][j] for j in ("mean", "n")}
            for k in ("Faithfulness", "ContextPrecision")
        }
    for mode, name in (("bm25", "ablation"), ("adaptive", "ablation-adaptive")):
        data = load(name)
        if data["sha256"] != out["locked"]["sha"]:
            raise ValueError("Ablation dataset mismatch")
        out["ablations"][mode] = {
            k: {j: run[j] for j in ("metrics", "timing", "usage")} for k, run in data["runs"].items()
        }
    for name, variant in load("check5/latency")["variants"].items():
        data = variant["warm_promo"]
        out["latency"][name] = {
            k: data[k] for k in ("attempts", "client_ms", "server_ms", "queue_ms", "failures")
        }
    return out


if __name__ == "__main__":
    FILE.parent.mkdir(exist_ok=True, parents=True)
    FILE.write_text(json.dumps(build(), indent=2) + "\n", encoding="utf8", newline="\n")
