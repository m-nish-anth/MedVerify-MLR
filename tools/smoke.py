"""Submit a synthetic hold and replay its audit history on a disposable loopback stack."""

import argparse
from time import sleep
from urllib.parse import urlparse
from uuid import uuid4

import httpx


def smoke(url, *, readonly=False):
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
        headers = {"X-CSRF-Token": csrf, "Idempotency-Key": f"release-smoke-{uuid4().hex}"}
        payload = {
            "document_id": "A20",
            "revision": head["revision"],
            "blocks": ["p07"],
            "kind": "PROMO",
        }
        if readonly:
            assert client.post("/v1/runs", headers=headers, json=payload).status_code == 503
            assert client.get("/v1/history/A20").raise_for_status().json()["verified"]
            print("OK: read-only writes denied, ledger verified")
            return
        receipts = [
            client.post("/v1/runs", headers=headers, json=payload).raise_for_status().json()
            for _ in range(2)
        ]
        assert receipts[0] == receipts[1]
        for _ in range(50):
            run = client.get("/v1/runs/" + receipts[0]["run_id"]).raise_for_status().json()
            if run["execution"] in {"COMPLETED", "FAILED"}:
                break
            sleep(1)
        assert run["execution"] == "COMPLETED" and run["disposition"] == "HOLD_EVIDENCE"
        assert run["reasons"] == ["VALUE_BINDING_MISMATCH"], "Use a fresh fixture for the known hold"
        history = client.get("/v1/history/A20").raise_for_status().json()
        assert history["verified"]
        assert [e["action"] for e in history["items"] if e["run_id"] == run["run_id"]] == [
            "RUN_QUEUED",
            "RUN_FINISHED",
        ]
        print("OK: ready, forbidden, retry, known hold and ledger")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--read-only", action="store_true")
    args = parser.parse_args()
    smoke(args.url, readonly=args.read_only)
