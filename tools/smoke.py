"""Loopback release smoke test with no irreversible actions."""

import sys
from time import sleep
from urllib.parse import urlparse

import httpx


def smoke(url):
    if urlparse(url).hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("This check is limited to a loopback training instance")
    with httpx.Client(base_url=url, timeout=5, trust_env=False) as client:
        for _ in range(60):
            try:
                if client.get("/health/ready").status_code == 200:
                    break
            except httpx.TransportError:
                pass
            sleep(1)
        else:
            raise RuntimeError("No ready API")
        client.get("/health/live").raise_for_status()
        csrf = client.get("/v1/session").raise_for_status().json()["csrf"]
        assert client.get("/v1/safety").status_code == 403
        head = client.get("/v1/documents/A20").raise_for_status().json()
        headers = {"X-CSRF-Token": csrf, "Idempotency-Key": "release-smoke-" + str(head["revision"])}
        payload = {
            "document_id": "A20",
            "revision": head["revision"],
            "blocks": ["p07"],
            "kind": "PROMO",
        }
        receipts = [
            client.post("/v1/runs", headers=headers, json=payload).raise_for_status().json()
            for _ in range(2)
        ]
        assert receipts[0] == receipts[1]
        for _ in range(50):
            run = client.get("/v1/runs/" + receipts[0]["run_id"]).raise_for_status().json()
            if run["execution"] == "COMPLETED":
                break
            sleep(1)
        assert run["reasons"] == ["VALUE_BINDING_MISMATCH"], "Use a fresh fixture for the known hold"
        assert client.get("/v1/history/A20").json()["verified"]
        print("OK: ready, forbidden, retry, known hold and ledger")


if __name__ == "__main__":
    smoke(sys.argv[1])
