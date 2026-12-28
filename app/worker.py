"""The outbox is authoritative. LangGraph stores only scoped identifiers across a pause."""

import logging
import os
from contextlib import contextmanager
from datetime import UTC, datetime
from queue import Empty, Queue
from threading import BoundedSemaphore, Thread
from time import monotonic, sleep
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.settings import Settings
from review.service import Store

log = logging.getLogger(__name__)
capacity = BoundedSemaphore(4)


class Pending(TypedDict, total=False):
    review_id: str
    event_id: str


def pause(state: Pending) -> Pending:
    return {"event_id": interrupt(state["review_id"])}


@contextmanager
def graph(settings):
    backend: Any
    url = os.getenv("CHECKPOINT_DATABASE_URL")
    if url:
        from langgraph.checkpoint.postgres import PostgresSaver

        backend = PostgresSaver.from_conn_string(url)
    else:
        if not settings.local:
            raise RuntimeError("Private worker requires CHECKPOINT_DATABASE_URL")
        backend = SqliteSaver.from_conn_string(str(settings.data / "graph.sqlite3"))
    with backend as saver:
        saver.setup()
        builder = StateGraph(Pending)
        builder.add_node("wait_for_decision", pause)
        builder.add_edge(START, "wait_for_decision")
        builder.add_edge("wait_for_decision", END)
        yield builder.compile(checkpointer=saver)


def sync_review(store, settings, tenant, run_id, review_id):
    """Rebuild a missing interrupt after a crash, always read the decision from SQL."""
    with graph(settings) as workflow:
        cfg = {"configurable": {"thread_id": f"{tenant}:{run_id}:{review_id}"}}
        current = workflow.get_state(cfg)
        if not current.values:
            workflow.invoke({"review_id": review_id}, cfg)
        decision = store.decision(tenant, review_id)
        if not decision:
            return
        current = workflow.get_state(cfg)
        if current.next:
            workflow.invoke(Command(resume=decision["event_id"]), cfg)
        if workflow.get_state(cfg).values.get("event_id") != decision["event_id"]:
            raise RuntimeError("Checkpoint receipt mismatch")
        store.ack_resume(tenant, review_id)


def hold(reason, disposition="HOLD_ERROR"):
    return dict(
        disposition=disposition,
        reasons=[reason],
        atoms=[],
        evidence=[],
        ranks=[],
        proposal=None,
        traces={},
    )


def inspect_job(job):
    from engine.pipeline import analyze, screen
    from sources.manifest import load

    source = job["source"]
    if not source:
        return hold("NO_ELIGIBLE_SOURCE", "HOLD_EVIDENCE")
    if any(screen(block["text"]) != "OK" for block in job["blocks"]):
        return hold("RESTRICTED_INPUT")
    label = load(job["product"])
    if source["digest"] != label.raw_hash or source["manifest_hash"] != label.manifest_hash:
        return hold("INDEX_MANIFEST_MISMATCH")
    results = []
    for b in job["blocks"]:
        # Identifier-heavy label searches favored BM25 in the developer comparison.
        mode = os.getenv(
            "RETRIEVAL_MODE",
            "fixture" if os.getenv("SEARCH_BACKEND", "fixture") == "fixture" else "bm25",
        )
        part = analyze(b["text"], job["product"], block=b["id"], kind=job["kind"], mode=mode)
        if not part["atoms"] and part["disposition"] == "READY_FOR_REVIEW":
            return hold("INCOMPLETE_COVERAGE")
        results.append(part)
    if len(results) == 1:
        return results[0]
    if sum(len(item["atoms"]) for item in results) > 10:
        return hold("ATOM_LIMIT")
    combined = hold("", "READY_FOR_REVIEW")
    combined.update(reasons=[], model=results[0].get("model"), mode=results[0].get("mode"), usage={})
    priority = ["READY_FOR_REVIEW", "REFER_MEDICAL", "HOLD_EVIDENCE", "HOLD_ERROR"]
    for index, part in enumerate(results):
        prefix = f"b{index}-"
        for atom in part["atoms"]:
            combined["atoms"].append(
                dict(
                    atom,
                    id=prefix + atom["id"],
                    evidence_ids=[prefix + i for i in atom["evidence_ids"]],
                )
            )
        combined["evidence"].extend(dict(e, id=prefix + e["id"]) for e in part["evidence"])
        combined["ranks"].extend(part["ranks"])
        combined["reasons"].extend(part["reasons"])
        if priority.index(part["disposition"]) > priority.index(combined["disposition"]):
            combined["disposition"] = part["disposition"]
        combined["traces"][str(index)] = part.get("traces", {})
        combined["usage"][str(index)] = part.get("usage", {})
    return combined


def bounded(job, seconds=30):
    # A timed-out task cannot persist results. Limit abandoned calls even on adapter failures.
    if not capacity.acquire(blocking=False):
        return hold("WORKER_BUSY")
    outputs: Queue = Queue(maxsize=1)

    def run():
        try:
            outputs.put(inspect_job(job))
        except Exception as exc:
            log.warning("check failed trace=%s class=%s", job["trace_id"], type(exc).__name__)
            outputs.put(hold("ANALYSIS_FAILED"))
        finally:
            capacity.release()

    Thread(target=run, daemon=True).start()
    try:
        return outputs.get(timeout=seconds)
    except Empty:
        return hold("WORKER_TIMEOUT")


def process(store, settings, tenant="demo", limit=16, run_id=None):
    if settings.readonly:
        return 0
    count = 0
    for _ in range(limit):
        job = store.lease(tenant=tenant, run_id=run_id)
        if not job:
            break
        start = monotonic()
        wait = (datetime.now(UTC) - datetime.fromisoformat(job["created_at"])).total_seconds()
        result = bounded(job)
        result["queue_ms"] = round(max(0, wait * 1000), 2)
        result["server_ms"] = round((monotonic() - start) * 1000, 2)
        before = monotonic()
        saved = store.finish(job, result)
        log.info(
            "run=%s commit_ms=%.2f outcome=%s",
            job["run_id"],
            (monotonic() - before) * 1000,
            result["disposition"],
        )
        count += 1
        if saved.get("review_id"):
            sync_review(store, settings, tenant, job["run_id"], saved["review_id"])
    for record in store.pending_resumes(tenant):
        sync_review(store, settings, tenant, record["run_id"], record["review_id"])
    return count


def main():
    settings = Settings()
    store = Store(settings.url)
    while True:
        try:
            if not process(store, settings):
                sleep(0.75)
        except Exception as exc:
            log.error("Will retry pending work (%s)", type(exc).__name__)
            sleep(3)


if __name__ == "__main__":
    main()
