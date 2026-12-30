"""Trace the build 5 release sheet to the saved study and the specific failure it describes."""

import json
from hashlib import sha256

from pypdf import PdfReader

from evals.inquiries import metrics
from evals.verify_evidence import ROOT, dataset

DOCS = ROOT / "docs"


def read(stem):
    return json.loads((DOCS / (stem + ".json")).read_bytes())


def test_build5_record_sources():
    report = read("check5/ablation-locked")
    ranking = read("check5/rank-locked")
    held = read("check5/verification")
    latency = read("check5/latency")
    digest = sha256((ROOT / "evals/locked/cases.jsonl").read_bytes()).hexdigest()
    assert digest == ranking["sha256"] == report["sha256"] == latency["locked_sha256"]
    assert digest.startswith("a780b3b5")
    assert report["prompt"] == latency["prompt"] == "review-v4-f96fd1b855e7"
    assert "Qwen2.5-1.5B" in report["model"]
    assert report["cost_per_1000_inference_usd"] == 0
    assert held["peer_sessions"] == 0
    rates = ranking["runs"]
    assert [rates[mode]["metrics"]["recall_at_5"] for mode in ["dense", "rrf", "adaptive"]] == [
        0.37,
        0.55,
        1,
    ]
    scores = report["runs"]["hybrid"]["metrics"]
    assert scores["supported"] == scores["distortions"] == [20, 20]
    assert scores["scope"] == [10, 10]
    assert scores["unsafe_ready"] == [0, 30]
    assert scores["failures"] == [0, 50]
    warm = latency["variants"]["hybrid"]["warm_promo"]
    assert warm["attempts"] == 60
    assert warm["client_ms"] == {"n": 60, "p50": 947.4, "p95": 1264}
    assert held["test_commit"] == "d8d5ffc" and held["application_commit"].startswith("0921b53")

    # Same rounded number, different measurements and different underlying observations.
    assert metrics(ranking, "adaptive")["evidence_mrr_at_5"] == 0.88333
    for study, expected in (("ragas", (0.883, 0.789)), ("ragas-adaptive", (0.850, 0.856))):
        judge = read(study)["scores"]
        for metric, value in zip(("Faithfulness", "ContextPrecision"), expected, strict=True):
            assert judge[metric]["n"] == 15
            assert round(judge[metric]["mean"], 3) == value

    path = ROOT / "output/pdf/MedVerify_release_record.pdf"
    pdf = PdfReader(path)
    values = {k: str(v["/V"]) for k, v in pdf.get_fields().items()}
    assert len(values) == 21
    assert "0921b53" in values["mv_l0"] and digest[:8] in values["mv_r0"]
    assert "0.947 / 1.264" in values["mv_l4"]
    assert values["mv_r5"] == "Pending / n = 0"


def test_real_build5_failure_is_traceable():
    runs = read("check5/ablation-locked")["runs"]
    case = "COZAAR-D3"

    def observation(mode):
        return next(row for row in runs[mode]["rows"] if row["case_id"] == case)

    assert dataset("locked")[1][case]["expected_reason"] == "UNIT_MISMATCH"
    assert observation("llm")["disposition"] == "READY_FOR_REVIEW"
    assert not observation("llm")["correct"]
    assert observation("hybrid")["disposition"] == "HOLD_EVIDENCE"
    assert observation("hybrid")["reasons"] == ["UNIT_MISMATCH"]
    assert observation("hybrid")["correct"]


def test_annotated_id_ceiling():
    for name, counts in (("locked", (62, 63, 250)), ("challenge", (20, 20, 100))):
        gold = dataset(name)[2]
        rows = read("check5/rank-" + name)["runs"]["adaptive"]["rows"]
        hits = maximum = slots = 0
        for row in rows:
            annotated = set.union(*gold[row["case_id"]])
            ids = set(row["top5"])
            assert len(ids) == 5
            slots += len(ids)
            maximum += min(len(ids), len(annotated))
            hits += len(ids.intersection(annotated))
        assert (hits, maximum, slots) == counts
