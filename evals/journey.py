"""A local Chromium timing cohort against a fresh synthetic A20 SQLite tenant."""

import argparse
import json
import os
import socket
import threading
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from unittest.mock import patch

import uvicorn
from playwright.sync_api import expect, sync_playwright

from app.api import create_app
from app.insights import percentile
from app.seed import bootstrap
from app.settings import Settings
from review.service import Store


def cohort(directory: Path, n: int, live: bool):
    config = Settings(
        url=f"sqlite:///{directory / 'demo.db'}",
        data=directory,
        local=True,
        embedded=True,
        readonly=False,
    )
    store = Store(config.url)
    bootstrap(store, config)
    server = uvicorn.Server(
        uvicorn.Config(create_app(config, store), log_level="warning", access_log=False, ws="none")
    )
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    records = []
    try:
        for _ in range(100):
            if server.started:
                break
            sleep(0.1)
        if not server.started:
            raise RuntimeError("API startup failed")
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 950})
            page.goto(url)
            page.wait_for_selector("#propose")
            env = {"TRACE_FILE": str(directory / "otel.jsonl")}
            if live:
                import httpx

                from tools.local_llm import BASE, ENV, GGUF, ROOT, SHA, verify

                verify(ROOT / GGUF, SHA)
                with httpx.Client(trust_env=False) as client:
                    client.get(BASE + "/models").raise_for_status()
                env.update(ENV)
            with patch.dict(os.environ, env):
                for i in range(n):
                    button = page.locator("#run")
                    button.wait_for()
                    previous = page.url
                    start = perf_counter()
                    button.click()

                    def navigated(url: str, old: str = previous) -> bool:
                        return url != old and "/?run=" in url

                    page.wait_for_url(navigated)
                    rid = page.url.split("?run=")[1]
                    expect(page.locator("#workspace")).to_have_attribute("data-run", rid)
                    page.wait_for_selector("#workspace .finding", timeout=35000)
                    page.evaluate(
                        "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
                    )
                    elapsed = (perf_counter() - start) * 1000
                    run = page.request.get(url + "/v1/runs/" + rid).json()
                    if (
                        run["disposition"] != "HOLD_EVIDENCE"
                        or "VALUE_BINDING_MISMATCH" not in run["reasons"]
                    ):
                        raise RuntimeError("Unexpected A20 decision " + str(run["reasons"]))
                    records.append(
                        dict(
                            attempt=i + 1,
                            outcome=run["disposition"],
                            client_ms=round(elapsed, 2),
                            queue_ms=run["queue_ms"],
                            server_ms=run["server_ms"],
                            stages_ms=run["traces"],
                            calls=run["usage"]["calls"],
                            repairs=run["usage"].get("repairs", 0),
                        )
                    )
            browser.close()
    finally:
        server.should_exit = True
        thread.join(10)
        listener.close()
    return records


def run(output: Path, n: int, live=False):
    if not 1 <= n <= 200:
        raise ValueError("Use 1–200 checks")
    with (
        TemporaryDirectory() as d,
        patch.dict(
            os.environ,
            {
                "ALLOW_NETWORK": "false",
                "MODEL_MODE": "fixture",
                "SEARCH_BACKEND": "fixture",
                "RETRIEVAL_MODE": "adaptive",
                "TRACE_FILE": "",
            },
        ),
    ):
        directory = Path(d)
        rows = cohort(directory, n, live)
        trace = [
            json.loads(s) for s in (directory / "otel.jsonl").read_text(encoding="utf8").splitlines()
        ]
    report = dict(
        utc=datetime.now(UTC).isoformat(),
        model="local" if live else "fixture",
        retrieval="adaptive",
        description="Chromium click through two animation frames after the finding appears. One seeded A20, loopback SQLite, one browser. Includes Playwright scheduling.",
        attempts=n,
        failures=0,
        concurrency=1,
        first_client_ms=rows[0]["client_ms"],
        rows=rows,
    )
    for field in ("client_ms", "queue_ms", "server_ms"):
        values = [r[field] for r in rows]
        report[field] = {"p50": percentile(values, 0.50), "p95": percentile(values, 0.95)}
    if live:
        report["example_spans"] = trace[
            : next(i + 1 for i, s in enumerate(trace) if s["name"] == "preflight")
        ]
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8", newline="\n")
    print(report["client_ms"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--attempts", type=int, default=30)
    parser.add_argument("--local-model", action="store_true")
    options = parser.parse_args()
    run(options.output, options.attempts, options.local_model)
