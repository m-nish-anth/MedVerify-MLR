"""Measure real Chromium preflight clicks on synthetic SQLite tenants, offline.

Run with uv run --no-sync python -m evals.latency --output report.json --local-model
after starting tools.local_llm serve. Omit --local-model for rules only.
"""

import argparse
import json
import os
import platform
import random
import socket
import threading
from collections import Counter
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from time import get_clock_info, perf_counter, sleep
from unittest.mock import patch
from uuid import uuid4

import httpx
import uvicorn
from playwright.sync_api import sync_playwright

from app.api import create_app
from app.insights import percentile
from app.seed import blocks, sources
from app.settings import PRODUCTS, QUESTIONS, Settings
from engine import search
from engine.model import PROMPT_ID
from evals.runner import read_cases
from review.service import Store
from sources.manifest import load
from tools.local_llm import ALIAS, BASE, ENV, GGUF, ROOT, SHA, verify

SEED = 420
# Capture the click in the source document. performance.timeOrigin translates
# both monotonic clocks to the same timeline across the full page navigation.
MEASURE = """
const now = () => performance.timeOrigin + performance.now();
document.addEventListener("click", e => {
  if (e.target.closest("#run")) sessionStorage.start = now();
}, true);
if (location.search.startsWith("?run=")) {
  const polls = [];
  let trigger = null;
  document.addEventListener("htmx:beforeRequest", e => {
    trigger = e.detail.elt.getAttribute("hx-trigger");
    polls.push(now());
  });
  const watch = new MutationObserver(() => {
    const finding = document.querySelector("#workspace .finding");
    if (!finding || !finding.getClientRects().length) return;
    watch.disconnect();
    const visible = now();
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const end = now(), start = Number(sessionStorage.start);
      const ms = n => Math.round(n * 100) / 100;
      window.measurement = {
        client_ms: ms(end - start), frames_ms: ms(end - visible),
        poll_trigger: trigger, polls_ms: polls.map(t => ms(t - start)),
        run_id: document.querySelector("#workspace").dataset.run
      };
    }));
  });
  watch.observe(document, {childList:true, subtree:true});
}
"""


def cohort():
    digest, locked = read_cases("locked")
    cases = []
    for i, product in enumerate(PRODUCTS):
        # Rotate two adjacent subtypes of each group independently of scores.
        ids = {f"{product}-{group}{(i + j) % 4 + 1}" for group in "SD" for j in range(2)}
        selected = [c for c in locked if c["case_id"] in ids]
        source = load(product).source_id
        if len(selected) != 4 or any(c["source_id"] != source for c in selected):
            raise ValueError("Locked cohort or source changed")
        cases.extend(selected)
        # Only preset staff questions are valid API inputs.
        q = i % len(QUESTIONS)
        cases.append(
            dict(
                case_id=f"{product}-preset{q + 1}",
                purpose="INQUIRY",
                product=product,
                input=QUESTIONS[q],
                source_id=source,
                expected_action="REFER_MEDICAL",
                expected_reason="REFERENCE_PACKET" if q == 2 else "POSSIBLE_SCOPE_MISMATCH",
            )
        )
    return digest, cases


class TimedStore(Store):
    """Time the real transaction including audit append and commit."""

    def __init__(self, url):
        super().__init__(url)
        self.commits: dict[str, float] = {}

    def finish(self, job, result):
        start = perf_counter()
        saved = super().finish(job, result)
        self.commits[job["run_id"]] = round(1000 * (perf_counter() - start), 3)
        return saved


def prepare(page, url, cases):
    page.goto(url)
    csrf = page.locator("meta[name=csrf]").get_attribute("content")
    docs = {}
    for case in cases:
        payload = dict(
            product=case["product"],
            purpose=case["purpose"],
            synthetic=True,
            snapshot=case["source_id"],
            blocks=[dict(id="p01", text=case["input"])],
        )
        response = page.request.post(
            url + "/v1/documents",
            data=payload,
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": uuid4().hex},
        )
        if response.status != 201:
            raise RuntimeError(f"Cannot prepare {case['case_id']} ({response.status})")
        docs[case["case_id"]] = response.json()["id"]
    return docs


def check(row, mode):
    if row["outcome"] != row["expected"] or row["expected_reason"] not in row["reasons"]:
        return "decision_mismatch"
    generate = row["purpose"] == "PROMO" and mode == "local"
    if row["model"] != mode or (row["calls"] > 0) != generate:
        return "model_path_mismatch"
    return None


def observe(page, store, url, doc, case, mode, index):
    row = dict(
        case_id=case["case_id"],
        purpose=case["purpose"],
        chars=len(case["input"]),
        expected=case["expected_action"],
        expected_reason=case["expected_reason"],
        pass_index=index,
        error=None,
    )
    before = search._index.cache_info().misses
    try:
        page.goto(url + "/?doc=" + doc)
        page.locator("#run").click()
        page.wait_for_url("**/?run=*")
        data = page.wait_for_function("() => window.measurement", timeout=40000).json_value()
        rid = data.pop("run_id")
        row.update(data)
        run = page.request.get(url + "/v1/runs/" + rid).json()
        if page.url != url + "/?run=" + rid or run["document_id"] != doc or run["stale"]:
            raise RuntimeError("Wrong run in workspace")
        usage = run.get("usage", {})
        row.update(
            outcome=run["disposition"],
            reasons=run["reasons"],
            model=run.get("model"),
            calls=usage.get("calls", 0),
            repairs=usage.get("repairs", 0),
            queue_ms=run.get("queue_ms"),
            server_ms=run.get("server_ms"),
            commit_ms=store.commits[rid],
            stages_ms=run["traces"],
            paths=run.get("retrieval_path", []),
        )
        row["error"] = check(row, mode)
    except Exception as exc:
        row["error"] = type(exc).__name__ + ": " + str(exc).splitlines()[0][:160]
    row["index_misses"] = search._index.cache_info().misses - before
    if row["error"]:
        print(mode, row, flush=True)
    return row


def stats(values):
    return dict(n=len(values), p50=percentile(values, 0.5), p95=percentile(values, 0.95))


def summarize(rows):
    out = dict(
        attempts=len(rows),
        failures=sum(bool(r["error"]) for r in rows),
        index_misses=sum(r["index_misses"] for r in rows),
        poll_triggers=dict(Counter(r["poll_trigger"] or "none" for r in rows if "poll_trigger" in r)),
        poll_gaps_ms=stats([b - a for r in rows for a, b in pairwise(r.get("polls_ms", []))]),
    )
    for key in ("client_ms", "frames_ms", "queue_ms", "server_ms", "commit_ms"):
        out[key] = stats([r[key] for r in rows if r.get(key) is not None])
    out["stages_ms"] = {
        k: stats([r["stages_ms"][k] for r in rows if k in r.get("stages_ms", {})])
        for k in ("extract", "retrieval", "model", "validate")
    }
    return out


def benchmark(browser, directory, cases, mode):
    start = perf_counter()
    config = Settings(
        url=f"sqlite:///{directory / 'bench.db'}",
        data=directory,
        local=True,
        embedded=True,
        readonly=False,
    )
    store = TimedStore(config.url)
    store.setup()
    store.seed(sources(), blocks())
    server = uvicorn.Server(
        uvicorn.Config(create_app(config, store), log_level="warning", access_log=False, ws="none")
    )
    rows = []
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(500):
                if server.started:
                    break
                sleep(0.01)
            if not server.started:
                raise RuntimeError("API startup failed")
            startup = round(1000 * (perf_counter() - start), 2)
            url = f"http://127.0.0.1:{sock.getsockname()[1]}"
            page = browser.new_page(viewport={"width": 1440, "height": 950})
            page.add_init_script(MEASURE)
            docs = prepare(page, url, cases)
            search._index.cache_clear()
            rng = random.Random(SEED)
            for i in range(4):
                for case in rng.sample(cases, len(cases)):
                    rows.append(observe(page, store, url, docs[case["case_id"]], case, mode, i))
                print(mode, i, summarize(rows)["client_ms"], flush=True)
            page.close()
        finally:
            server.should_exit = True
            thread.join(10)
    warm = [r for r in rows if r["pass_index"]]
    return dict(
        server_start_ms=startup,
        first_use=summarize(rows[: len(cases)]),
        steady_warm=summarize(warm),
        warm_promo=summarize([r for r in warm if r["purpose"] == "PROMO"]),
        warm_inquiry=summarize([r for r in warm if r["purpose"] == "INQUIRY"]),
        rows=rows,
    )


def timer_info():
    """Expose resolution so a zero worker interval isn't misread as free work."""
    result = {}
    for field, clock in (
        ("server_ms", get_clock_info("perf_counter")),
        ("stages_ms_and_commit_ms", get_clock_info("perf_counter")),
    ):
        result[field] = dict(implementation=clock.implementation, resolution_ms=clock.resolution * 1000)
    return result


def run(output: Path, local_model: bool):
    digest, cases = cohort()
    variants = {"rules": {"MODEL_MODE": "fixture", "MODEL_REV": "fixture-v1"}}
    if local_model:
        verify(ROOT / GGUF, SHA)
        with httpx.Client(trust_env=False) as client:
            models = client.get(BASE + "/models").raise_for_status().json()["data"]
        if [m["id"] for m in models] != [ALIAS]:
            raise RuntimeError("Unexpected local model alias")
        variants["hybrid"] = ENV
    env = dict(
        ALLOW_NETWORK="false",
        SEARCH_BACKEND="fixture",
        RETRIEVAL_MODE="adaptive",
        TRACE_FILE="",
        CHECKPOINT_DATABASE_URL="",
        LANGSMITH_TRACING="false",
        LANGCHAIN_TRACING_V2="false",
    )
    report = dict(
        utc=datetime.now(UTC).isoformat(),
        locked_sha256=digest,
        seed=SEED,
        prompt=PROMPT_ID,
        local_gguf_sha256=SHA if local_model else None,
        platform=platform.platform(),
        logical_cpus=os.cpu_count(),
        clocks=timer_info(),
        concurrency=1,
        retrieval="adaptive, fixture backend (no dense embeddings)",
        method=[
            "Fresh loopback API and SQLite per variant. Startup includes schema and seed, excludes imports, browser launch and model server startup.",
            "First pass after clearing the shared retrieval index. Miss counts mark actual index builds. Three more shuffled passes reuse documents and indexes.",
            "Client spans Chromium click through second animation frame after finding insertion. Poll offsets start at click. Frames measure insertion through second frame.",
            "Queue is application wall time to lease. Worker server time includes monotonic stages but excludes the separately timed finish transaction. Intervals are not additive.",
            "Nearest-rank quantiles use all recorded values, including timed failures. Repeated developer inputs on a shared host are descriptive only. Inquiries bypass model calls.",
        ],
        variants={},
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        report["chromium"] = browser.version
        for name, options in variants.items():
            with TemporaryDirectory() as temp, patch.dict(os.environ, env | options):
                result = benchmark(browser, Path(temp), cases, options["MODEL_MODE"])
            report["variants"][name] = result
            report["failures"] = sum(
                bool(r["error"]) for v in report["variants"].values() for r in v["rows"]
            )
            output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8", newline="\n")
        browser.close()
    if report["failures"]:
        raise RuntimeError(f"Failed attempts = {report['failures']}. See {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-model", action="store_true")
    args = parser.parse_args()
    run(args.output, args.local_model)
