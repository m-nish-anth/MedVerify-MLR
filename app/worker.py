"""The outbox is authoritative. LangGraph stores only scoped identifiers across a pause."""

import logging
import os
from contextlib import contextmanager
from contextvars import copy_context
from datetime import UTC, datetime
from queue import Empty, Queue
from threading import BoundedSemaphore, Lock, Thread
from time import perf_counter, sleep
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from app.settings import Settings
from app.worker_health import heartbeat_path
from engine.telemetry import span
from review.service import Store

log = logging.getLogger(__name__)
capacity = BoundedSemaphore(4)
local_checkpoint_lock = Lock()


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


@contextmanager
def checkpoint_lock():
    """Serialize saver setup and replay, outside analysis and business transactions."""
    url = os.getenv("CHECKPOINT_DATABASE_URL")
    if url:
        import psycopg

        # A dedicated session keeps saver DDL in autocommit mode, and avoids
        # exhausting the business connection pool with waiting workers.
        # A blocking SELECT in a second worker would hold an old snapshot and
        # stall the first worker's CREATE INDEX CONCURRENTLY on a fresh database.
        # End each failed transaction before sleeping. Only the winner keeps a lock.
        query = "SELECT pg_try_advisory_xact_lock(hashtextextended('medverify.graph', 0))"
        with psycopg.connect(url, connect_timeout=5, autocommit=True) as lock:
            deadline = perf_counter() + 15
            while True:
                with lock.transaction():
                    row = lock.execute(query).fetchone()
                    if row and row[0]:
                        yield
                        return
                remaining = deadline - perf_counter()
                if remaining <= 0:
                    raise psycopg.errors.LockNotAvailable("Checkpoint lock timed out")
                sleep(min(0.05, remaining))
    else:
        with local_checkpoint_lock:
            yield


def sync_review(store, settings, tenant, run_id, review_id):
    """Rebuild a missing interrupt after a crash, always read the decision from SQL."""
    with checkpoint_lock(), graph(settings) as workflow:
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
    from engine.atoms import extract
    from engine.pipeline import analyze, screen
    from sources.manifest import load

    source = job["source"]
    if not source:
        return hold("NO_ELIGIBLE_SOURCE", "HOLD_EVIDENCE")
    if any(screen(block["text"]) != "OK" for block in job["blocks"]):
        return hold("RESTRICTED_INPUT")
    with span("source.verify"):
        label = load(job["product"])
        if source["digest"] != label.raw_hash or source["manifest_hash"] != label.manifest_hash:
            return hold("INDEX_MANIFEST_MISMATCH")
    if len(job["blocks"]) > 1:
        try:
            n = sum(
                len(extract(b["text"], job["product"], b["id"], inquiry=job["kind"] == "INQUIRY"))
                for b in job["blocks"]
            )
        except ValueError:
            return hold("ATOM_BOUNDS")
        if n > 10:
            return hold("ATOM_LIMIT")
    results = []
    for b in job["blocks"]:
        mode = os.getenv("RETRIEVAL_MODE", "adaptive")
        part = analyze(b["text"], job["product"], block=b["id"], kind=job["kind"], mode=mode)
        if not part["atoms"] and part["disposition"] == "READY_FOR_REVIEW":
            return hold("INCOMPLETE_COVERAGE")
        results.append(part)
    if len(results) == 1:
        return results[0]
    if sum(len(item["atoms"]) for item in results) > 10:
        return hold("ATOM_LIMIT")
    combined = hold("", "READY_FOR_REVIEW")
    combined.update(
        reasons=[],
        usage={"calls": 0, "repairs": 0, "tokens": []},
        retrieval_path=sorted({s for r in results for s in r.get("retrieval_path", [])}),
        **{k: results[0].get(k) for k in ("model", "mode", "policy", "prompt", "model_revision")},
    )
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
        combined["ranks"].extend(dict(rank, atom_id=prefix + rank["atom_id"]) for rank in part["ranks"])
        combined["reasons"].extend(part["reasons"])
        if priority.index(part["disposition"]) > priority.index(combined["disposition"]):
            combined["disposition"] = part["disposition"]
        for stage, elapsed in part.get("traces", {}).items():
            combined["traces"][stage] = round(combined["traces"].get(stage, 0) + elapsed, 3)
        usage = part.get("usage", {})
        for key in ("calls", "repairs"):
            combined["usage"][key] += usage.get(key, 0)
        combined["usage"]["tokens"].extend(usage.get("tokens", []))
    combined["reasons"] = list(dict.fromkeys(combined["reasons"]))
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

    Thread(target=copy_context().run, args=(run,), daemon=True).start()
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
        start = perf_counter()
        wait = (datetime.now(UTC) - datetime.fromisoformat(job["created_at"])).total_seconds()
        with span(
            "preflight",
            run_id=job["run_id"],
            request_id=job["trace_id"],
            attempts=job.get("attempts"),
            source_digest=(job.get("source") or {}).get("digest"),
            queue_ms=round(max(0, wait * 1000), 2),
        ) as tags:
            result = bounded(job)
            result["queue_ms"] = round(max(0, wait * 1000), 2)
            result["server_ms"] = round((perf_counter() - start) * 1000, 2)
            before = perf_counter()
            with span("db.commit"):
                saved = store.finish(job, result)
            usage = result.get("usage", {})
            tags.update(
                calls=usage.get("calls", 0),
                repairs=usage.get("repairs", 0),
                disposition=saved["disposition"],
                model_mode=result.get("model"),
                policy=result.get("policy"),
            )
        log.info(
            "run=%s commit_ms=%.2f outcome=%s",
            job["run_id"],
            (perf_counter() - before) * 1000,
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
    heartbeat = heartbeat_path()
    if heartbeat:
        heartbeat.unlink(missing_ok=True)
    while True:
        try:
            # In Compose, record completed polls including idle and read-only cycles.
            # A single job per poll keeps the heartbeat current even with a backlog.
            processed = process(store, settings, limit=1 if heartbeat else 16)
            if heartbeat:
                heartbeat.touch(mode=0o600)
            if not processed:
                sleep(0.75)
        except Exception as exc:
            log.error("Will retry pending work (%s)", type(exc).__name__)
            sleep(3)


if __name__ == "__main__":
    main()
