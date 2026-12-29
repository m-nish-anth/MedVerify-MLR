"""Offline checks for the boundary between retrieval setup and measured graph calls."""

import json
from functools import cache
from types import SimpleNamespace

import numpy as np
import pytest

from engine import search
from evals import runner
from sources.manifest import load


@pytest.mark.parametrize("adaptive_first", [True, False])
def test_pinned_only_workload_primes_every_vector_index(monkeypatch, adaptive_first):
    monkeypatch.setenv("MODEL_MODE", "fixture")
    monkeypatch.setenv("SEARCH_BACKEND", "onnx")
    monkeypatch.setattr(search, "_files", lambda: True)
    cases = [c for c in runner.read_cases("challenge")[1] if c["case_id"].endswith("-S1")][:2]
    assert len({c["product"] for c in cases}) == 2 and all("NDC" in c["input"] for c in cases)
    modes = ["adaptive", "dense"]
    if not adaptive_first:
        modes.reverse()
        cases.reverse()
    monkeypatch.setattr(runner, "read_cases", lambda _: ("test", cases))

    # Keep the real search, batching and lazy document embedding code. Use
    # isolated indexes and stand-ins for the tokenizer and ONNX session.
    indexes = {}

    @cache
    def index(product, manifest, dense):
        assert dense and load(product).manifest_hash == manifest
        indexes[product] = search.Index(load(product), False)
        return indexes[product]

    def infer(_, inputs):
        return [np.ones((*inputs["input_ids"].shape, 384), dtype=np.float32)]

    tokenizer = SimpleNamespace(encode=lambda _: SimpleNamespace(ids=[1, 2]))
    monkeypatch.setattr(search, "_index", index)
    monkeypatch.setattr(search, "_tokenizer", lambda: tokenizer)
    monkeypatch.setattr(search, "_model", lambda: SimpleNamespace(run=infer))
    observe = runner._observe

    def require_warm(case, mode):
        assert set(indexes) == {c["product"] for c in cases}
        assert all(idx.vectors is not None for idx in indexes.values())
        return observe(case, mode)

    monkeypatch.setattr(runner, "_observe", require_warm)
    runs = runner.evaluate("challenge", modes)["runs"]
    for mode, branch in [("adaptive", "weighted+onnx"), ("dense", "dense+onnx")]:
        warm = runs[mode]["timing"]["warmup"]
        assert warm["n"] == 4 and warm["probe_n"] == warm["case_n"] == 2
        assert warm["products"] == sorted(indexes)
        assert {p["product"]: p["index"] for p in warm["probes"]} == {
            name: idx.id for name, idx in indexes.items()
        }
        assert {p["path"] for p in warm["probes"]} == {branch}
    assert runs["adaptive"]["timing"]["warmup"]["paths"] == ["structural+bm25", "weighted+onnx"]


def test_missing_semantic_probe_stops_before_measurement(monkeypatch):
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    case = runner.read_cases("challenge")[1][0]
    with pytest.raises(RuntimeError, match="Semantic warmup failed"):
        runner._warmup([case], "adaptive", dense=True)


def test_full_graph_warmup_and_untrimmed_samples(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_MODE", "fixture")
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    data = runner.read_cases("challenge")[1]
    cases = [data[0], data[3]]  # NDC and inquiry paths for one product
    monkeypatch.setattr(runner, "read_cases", lambda _: ("test", cases))
    observe = runner._observe
    elapsed = iter([10000, 9000, 6, 2, 3, 4, 1, 8000])

    def timed(case, mode):
        return {**observe(case, mode), "elapsed_ms": next(elapsed)}

    monkeypatch.setattr(runner, "_observe", timed)
    output = tmp_path / "report.json"
    report = runner.evaluate("challenge", ["adaptive", "rrf", "dense"], repeats=3, output=str(output))
    assert json.loads(output.read_bytes()) == report
    assert report["unavailable"] == ["rrf", "dense"]
    run = report["runs"]["adaptive"]
    timing = run["timing"]
    warm = timing["warmup"]
    assert timing["warmup_ms"] == [10000, 9000]
    assert [r["case_id"] for r in warm["cases"]] == [c["case_id"] for c in cases]
    assert warm["paths"] == ["bm25", "section+fields", "structural+bm25"]
    assert warm["elapsed_ms"] >= warm["probes"][0]["elapsed_ms"] >= 0
    samples = timing["samples"]
    assert len(run["rows"]) == 2 and timing["n"] == len(samples) == 6
    assert [s["elapsed_ms"] for s in samples] == [6, 2, 3, 4, 1, 8000]
    assert timing["p50_ms"] == 3 and timing["p95_ms"] == 8000
    assert [(s["case_id"], s["elapsed_ms"]) for s in samples[:2]] == [
        (r["case_id"], r["elapsed_ms"]) for r in run["rows"]
    ]
    assert {(s["case_id"], s["repeat"]) for s in samples} == {
        (c["case_id"], i) for c in cases for i in range(1, 4)
    }
