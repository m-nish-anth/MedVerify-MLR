import asyncio
import io
import uuid
from datetime import date

import httpx
import pytest
from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.api import create_app
from app.settings import QUESTIONS, Settings
from sources.event_counts import count_events


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.delenv("CHECKPOINT_DATABASE_URL", raising=False)
    monkeypatch.setenv("ALLOW_NETWORK", "false")
    monkeypatch.setenv("MODEL_MODE", "fixture")
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    settings = Settings(url=f"sqlite:///{tmp_path / 'app.db'}", data=tmp_path)
    with TestClient(create_app(settings, seed=True)) as client:
        yield client


def post(api, path, data, key=None, etag=None):
    headers = {
        "Idempotency-Key": key or uuid.uuid4().hex,
        "X-CSRF-Token": api.get("/v1/session").json()["csrf"],
    }
    if etag:
        headers["If-Match"] = etag
    return api.post("/v1/" + path, json=data, headers=headers)


def switch(api, role):
    assert post(api, "session/role", {"role": role}).status_code == 200


def draft(text, **options):
    return dict(product="NORVASC", synthetic=True, blocks=[{"id": "p01", "text": text}], **options)


def test_conflicts_and_auth(api):
    assert api.get("/v1/runs").status_code == 401
    assert api.get("/health/ready").json()["ready"]
    assert "/v1/documents" in api.get("/openapi.json").json()["paths"]
    api.get("/v1/session")
    assert (
        api.post("/v1/documents", json=draft("test"), headers={"Idempotency-Key": "one"}).status_code
        == 403
    )
    assert api.post("/v1/documents", content=b"x" * 200000).status_code == 413
    assert api.post("/v1/documents", headers={"Origin": "https://another.test"}).status_code == 403
    assert post(api, "documents", draft("MRN 12345678")).status_code == 422
    assert post(api, "documents", draft("<script>")).status_code == 422
    a = post(api, "documents", draft("A synthetic draft"), "dup")
    assert a.status_code == 201 and a.headers["etag"]
    assert post(api, "documents", draft("A synthetic draft"), "dup").json() == a.json()
    assert post(api, "documents", draft("A different draft"), "dup").status_code == 409
    r = api.get("/v1/runs").json()["items"][0]
    assert r["disposition"] == "HOLD_EVIDENCE"
    assert api.get("/v1/evidence/" + r["evidence"][0]["id"]).json()["quote"].endswith("90")
    assert post(api, f"reviews/{r['review_id']}/claim", {}).status_code == 403
    assert api.get("/v1/events?product=NORVASC&start=2024-01-01&end=2024-03-31").status_code == 403
    assert api.get("/?view=queue").status_code == 200


def test_concurrent_author_tabs_and_resume(api):
    api.get("/v1/session")
    run = api.get("/v1/runs").json()["items"][0]
    original = api.get("/v1/documents/A20").json()["blocks"]
    assert run["reasons"] == ["VALUE_BINDING_MISMATCH"]
    assert run["proposal"] == "NDC 58151-354-77 is supplied in a bottle of 90."
    body = dict(target="p07", run_id=run["id"], revision=3, new_text=run["proposal"])
    first, second = [post(api, "patches", body).json() for _ in range(2)]

    def apply(item, key):
        return post(
            api,
            "patches/" + item["id"] + "/apply",
            dict(confirm=True, old_hash=item["old_hash"]),
            key,
            item["etag"],
        )

    result = apply(first, "commit")
    assert result.json()["unchanged"] == 19
    revised = api.get("/v1/documents/A20").json()["blocks"]
    assert len(original) == len(revised) == 20
    assert [a["id"] for a, b in zip(original, revised, strict=True) if a != b] == ["p07"]
    assert revised[6]["text"] == run["proposal"]
    assert result.json()["dependents"] == ["p08", "p12"]
    run_ids = [result.json()["run_id"], *result.json()["recheck_run_ids"]]
    assert len(set(run_ids)) == 3
    rechecks = [api.get("/v1/runs/" + rid).json() for rid in run_ids]
    assert [(row["revision"], row["blocks"]) for row in rechecks] == [
        (4, ["p07"]),
        (4, ["p08"]),
        (4, ["p12"]),
    ]
    assert result.json() == apply(first, "commit").json()
    assert apply(second, "other").status_code == 412
    switch(api, "reviewer")
    checked = api.get("/v1/runs/" + result.json()["run_id"]).json()
    assert checked["disposition"] == "READY_FOR_REVIEW"
    path = "reviews/" + checked["review_id"]
    receipt = post(api, path + "/claim", {})
    d = post(
        api,
        path + "/decision",
        dict(decision="CHECKED", reason="Verified tuple against section 16"),
        etag=receipt.headers["etag"],
    )
    assert d.json()["event_id"]
    assert api.app.state.store.pending_resumes() == []
    switch(api, "curator")
    assert (
        post(api, "sources/refresh", dict(product="NORVASC", reason="Simulated successor")).json()[
            "stale_count"
        ]
        >= 1
    )
    assert api.get("/v1/runs/" + checked["id"]).json()["stale"]
    switch(api, "auditor")
    assert api.get("/v1/history/A20").json()["verified"]
    assert "Verified tuple against section 16" not in api.get("/v1/runs/" + checked["id"]).text


def test_intake_isolation_and_scope(api):
    bad = "Synthetic product complaint involving a cracked bottle."
    restricted = post(api, "documents", draft(bad)).json()
    assert restricted["restricted"]
    assert api.get("/v1/safety").status_code == 403
    doc = post(
        api, "documents", draft("NDC 58151-354-77 is supplied in a bottle of 90.", market="GB")
    ).json()
    run = post(
        api, "runs", dict(document_id=doc["id"], revision=1, blocks=["p01"], kind="PROMO")
    ).json()
    assert api.get("/v1/runs/" + run["run_id"]).json()["reasons"] == ["NO_ELIGIBLE_SOURCE"]
    doc = post(api, "documents", draft(QUESTIONS[0], purpose="INQUIRY")).json()
    run = post(
        api, "runs", dict(document_id=doc["id"], revision=1, blocks=["p01"], kind="INQUIRY")
    ).json()
    switch(api, "medical")
    assert api.get("/v1/runs/" + run["run_id"]).json()["disposition"] == "REFER_MEDICAL"
    assert api.get("/v1/documents/A20").status_code == 404
    assert api.get("/?view=events").status_code == 200
    assert (
        api.get("/v1/events?product=NORVASC&start=2024-01-01&end=2024-03-31").json()["status"]
        == "unavailable"
    )
    switch(api, "safety")
    assert api.get("/v1/runs").status_code == 403
    queue = api.get("/v1/safety")
    assert restricted["reference"] in queue.text and bad not in queue.text


def test_export(api):
    api.get("/v1/session")
    doc = Document(io.BytesIO(api.get("/v1/export/A20?revision=3&format=docx").content))
    assert doc.paragraphs[7].text.endswith("300.") and len(doc.paragraphs) == 21
    reader = PdfReader(io.BytesIO(api.get("/v1/export/A20?revision=3&format=pdf").content))
    assert "SYNTHETIC TRAINING" in reader.pages[0].extract_text()
    assert "58151-354-77" in reader.pages[0].extract_text()
    assert api.get("/v1/export/A20?revision=3&format=html").status_code == 422


@pytest.mark.parametrize(
    "code,payload,status",
    [
        (429, {}, "unavailable"),
        (200, {"results": []}, "unavailable"),
        (404, {"error": {"code": "NOT_FOUND", "message": "No matches found!"}}, "empty"),
        (
            200,
            {"meta": {"last_updated": "2024-02-01"}, "results": [{"term": "SIMULATED", "count": 8}]},
            "available",
        ),
    ],
)
def test_aggregates(monkeypatch, code, payload, status):
    monkeypatch.setenv("ALLOW_NETWORK", "true")

    def server(request):
        assert request.url.host == "api.fda.gov" and " AND receivedate:" in request.url.params["search"]
        return httpx.Response(code, json=payload)

    data = count_events(
        "LIPITOR",
        date(2024, 1, 1),
        date(2024, 3, 31),
        refresh=True,
        transport=httpx.MockTransport(server),
    )
    assert data["status"] == status
    if status == "unavailable":
        assert "results" not in data


@pytest.mark.integration
def test_real_mcp(api):
    from tools.client import proof

    result = asyncio.run(proof(str(api.app.state.store.engine.url)))
    assert "58151-354-77" in result["quote"] and result["out_of_scope_denied"]
