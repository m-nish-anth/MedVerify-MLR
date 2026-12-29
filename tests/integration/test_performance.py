import csv
import io
import json
import re

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.audit_export import cell, export_chain
from app.insights import benchmarks
from app.settings import Settings
from evals.dashboard import build
from evals.runner import evaluate, read_cases
from review.patch import impact, normalize, replace
from review.service import Fault


def test_public_snapshot():
    assert benchmarks() == build()
    data = benchmarks()
    assert data["locked"]["rows"]["adaptive"]["correct"] == [50, 50]
    assert data["challenge"]["rows"]["adaptive"]["supported"] == [5, 8]
    assert data["retest"]["supported"] == [8, 8]
    assert data["ablations"]["adaptive"]["llm"]["metrics"]["unsafe_ready"] == [20, 30]


def test_challenge_freeze():
    sha, cases = read_cases("challenge")
    assert sha == "92c9c6fc1b1962139847ac5d51fd3fb9759853aaee9b7473bb9286339c0b59c0"
    prior = [r["input"] for s in ("locked", "dev") for r in read_cases(s)[1]]

    def tokens(t):
        return set(re.findall(r"\d{4,5}-\d{3,4}-\d{1,2}|[\w-]+", t.casefold()))

    for case in cases:
        a = tokens(case["input"])
        assert max(len(a & tokens(t)) / len(a | tokens(t)) for t in prior) < 0.70
        assert all(
            code not in " ".join(prior)
            for code in re.findall(r"\d{4,5}-\d{3,4}-\d{1,2}", case["input"])
        )
    result = evaluate("challenge", ["adaptive"])
    assert result["runs"]["adaptive"]["metrics"]["correct"] == [20, 20]
    assert result["always_hold"]["supported_ready"] == [0, 8]


def test_telemetry_exports_and_scope(tmp_path, monkeypatch):
    path = tmp_path / "trace.jsonl"
    monkeypatch.setenv("TRACE_FILE", str(path))
    demo = Settings(data=tmp_path, url=f"sqlite:///{tmp_path / 'demo.db'}")
    with TestClient(create_app(demo, seed=True)) as c:
        assert c.get("/v1/metrics").status_code == 401
        assert c.get("/v1/history/A20/export").status_code == 401
        csrf = c.get("/v1/session").json()["csrf"]
        metrics = c.get("/v1/metrics").json()
        assert metrics["terminal"] == 1 and metrics["errors"] == 0
        assert "58151" not in json.dumps(metrics)
        assert c.get("/?view=performance&cohort=challenge").status_code == 200
        assert c.get("/?view=performance&cohort=../").status_code == 422
        chain = c.get("/v1/history/A20/export").json()
        table = c.get("/v1/history/A20/export?format=csv")
        assert chain["verified"] and len(chain["items"]) == len(
            list(csv.DictReader(io.StringIO(table.text)))
        )
        assert "58151" not in table.text and "attachment" in table.headers["content-disposition"]
        assert (
            c.post(
                "/v1/session/role",
                json={"role": "safety"},
                headers={"Idempotency-Key": "change", "X-CSRF-Token": csrf},
            ).status_code
            == 200
        )
        assert c.get("/v1/history/A20/export").status_code == 403
        assert c.get("/v1/metrics").status_code == 403
    trace = path.read_text()
    assert "58151" not in trace and "Bottle of" not in trace and "csrf" not in trace
    assert {"evidence.retrieval", "evidence.model", "evidence.validate", "db.commit"} <= {
        json.loads(line)["name"] for line in trace.splitlines()
    }


def test_audit_integrity():
    with pytest.raises(Fault):
        export_chain({"verified": False}, "csv")
    assert cell("  =SUM(A1)") == "'  =SUM(A1)"
    assert cell("-34") == "'-34"


def test_nonmedical_contract_edit():
    rows = normalize(
        [
            {"id": "fee", "text": "  USD 25 per month "},
            {"id": "term", "text": "12 months"},
            {"id": "total", "text": "USD 300", "depends_on": ["fee"]},
        ]
    )
    copy = replace(rows, "fee", rows[0]["hash"], "  USD 30 per month ")
    assert copy[1:] == rows[1:]
    assert rows[0]["text"] == "  USD 25 per month "
    assert impact(copy, "fee") == (["total"], False)
