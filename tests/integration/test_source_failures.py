"""Offline service-contract tests. No requests leave the mock transports."""

from datetime import date

import httpx
import pytest

from sources import dailymed, event_counts, manifest


@pytest.mark.parametrize("issue", ["success", "drift", "changed", "oversize", "redirect"])
def test_no_implicit_daily_med_updates(issue):
    product = "NORVASC"
    info = manifest.record(product)
    live = manifest.load(product)
    identity = {"title": info["title"], "setid": info["setid"]}
    current = {
        "spl_version": info["version"],
        "published_date": date.fromisoformat(info["published_date"]).strftime("%b %d, %Y"),
    }

    def fetch(request):
        assert request.url.host == "dailymed.nlm.nih.gov"
        if issue == "redirect":
            return httpx.Response(302, headers={"Location": "https://invalid.example/"})
        if request.url.path.endswith("history.json"):
            return httpx.Response(
                200, json={"data": {"spl": identity, "history": [] if issue == "drift" else [current]}}
            )
        if request.url.path.endswith(".xml"):
            raw = manifest.raw_xml(product)
            if issue == "changed":
                raw += b" "
            elif issue == "oversize":
                raw = b"x" * (dailymed.MAX_XML_BYTES + 1)
            return httpx.Response(200, content=raw)
        return httpx.Response(200, json={"data": [identity | current]})

    with httpx.Client(transport=httpx.MockTransport(fetch), follow_redirects=True) as client:
        if issue == "success":
            assert dailymed.verify_remote(client, product) == live.manifest_hash
        elif issue == "redirect":
            with pytest.raises(httpx.HTTPStatusError):
                dailymed.verify_remote(client, product)
        else:
            expected = {
                "drift": "CATALOG_MISMATCH",
                "changed": "QUARANTINED_SOURCE_CHANGE",
                "oversize": "SOURCE_TOO_LARGE",
            }
            with pytest.raises(ValueError, match=expected[issue]):
                dailymed.verify_remote(client, product)
    assert manifest.load(product) is live


@pytest.mark.parametrize(
    ("codes", "status"),
    [
        ([429, 200], "available"),
        ([503, 200], "available"),
        ([500, 500], "unavailable"),
        ([400], "unavailable"),
        ([404], "empty"),
        ([302], "unavailable"),
        ([0, 0], "unavailable"),
        ([200], "available"),
    ],
)
def test_aggregate_bounded_retry(monkeypatch, codes, status):
    monkeypatch.setenv("ALLOW_NETWORK", "true")
    monkeypatch.delenv("OPENFDA_KEY", raising=False)
    monkeypatch.setattr(event_counts, "_cache", {})
    pauses = []
    monkeypatch.setattr(event_counts, "sleep", pauses.append)
    queue = codes.copy()

    def responder(request):
        code = queue.pop(0)
        if not code:
            raise httpx.ConnectError("offline")
        if code == 404:
            return httpx.Response(
                code, json={"error": {"code": "NOT_FOUND", "message": "No matches found"}}
            )
        return httpx.Response(
            code,
            json={"results": [{"term": "EXAMPLE", "count": 2}], "meta": {"last_updated": "2026-01-01"}},
        )

    def counts():
        return event_counts.count_events(
            "COZAAR", date(2025, 1, 1), date(2025, 1, 31), transport=httpx.MockTransport(responder)
        )

    result = counts()
    assert result["status"] == status and not queue and len(pauses) == len(codes) - 1
    if status != "unavailable":
        assert counts()["cached"]
    else:
        assert "results" not in result
    monkeypatch.setenv("ALLOW_NETWORK", "false")
    assert counts()["status"] == "unavailable"


@pytest.mark.parametrize(
    "body", [b"not-json", b"[]", b"x" * 65537, b'{"results":[]}', b'{"results":[{"count":-1}]}']
)
def test_malformed_aggregate(monkeypatch, body):
    monkeypatch.setenv("ALLOW_NETWORK", "true")
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=body))
    data = event_counts.count_events(
        "NORVASC", date(2025, 2, 1), date(2025, 2, 2), refresh=True, transport=transport
    )
    assert data["status"] == "unavailable" and "results" not in data
