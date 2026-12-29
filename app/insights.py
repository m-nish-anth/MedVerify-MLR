"""Tenant-visible operating counts and separately labeled, frozen public experiments."""

import json
from collections import Counter
from datetime import UTC, datetime
from functools import lru_cache
from math import ceil
from pathlib import Path

from review.service import Fault

FILE = Path(__file__).parent / "data" / "benchmarks.json"


@lru_cache(maxsize=1)
def benchmarks():
    if not FILE.exists():
        raise Fault(503, "Benchmark snapshot unavailable")
    return json.loads(FILE.read_text("utf8"))


def percentile(values, fraction):
    return round(sorted(values)[max(0, ceil(fraction * len(values)) - 1)], 2) if values else None


def operational(store, user):
    # Always use scoped reads. The restricted ledger is never enumerated here.
    if user.role == "safety":
        raise Fault(403, "Unavailable")
    runs = store.read(user, "runs")["items"]
    terminal = [r for r in runs if r["execution"] in {"COMPLETED", "FAILED"}]
    pending = [r for r in runs if r["execution"] in {"QUEUED", "RUNNING"}]
    reviews = [r["review"] for r in terminal if r.get("review")]
    open_reviews = [r for r in reviews if r["status"] in {"UNASSIGNED", "CLAIMED"}]
    ages = [
        (datetime.now(UTC) - datetime.fromisoformat(r["created_at"])).total_seconds()
        for r in open_reviews
    ]
    latency = [r["server_ms"] for r in terminal if r.get("server_ms") is not None]
    waiting = [r["queue_ms"] for r in terminal if r.get("queue_ms") is not None]
    outcomes = Counter(r["disposition"] for r in terminal)
    reasons = Counter(
        k for r in terminal if r["disposition"] == "HOLD_ERROR" for k in r.get("reasons", [])
    )
    return dict(
        attempts=len(runs),
        terminal=len(terminal),
        pending=len(pending),
        queue_p95=percentile(waiting, 0.95),
        p50=percentile(latency, 0.50),
        p95=percentile(latency, 0.95),
        timed=len(latency),
        outcomes=dict(outcomes),
        open=len(open_reviews),
        oldest_minutes=round(max(ages, default=0) / 60, 1),
        returned=sum(r.get("decision") == "RETURNED" for r in reviews),
        stale=sum(bool(r["stale"]) for r in runs),
        errors=outcomes["HOLD_ERROR"],
        manifest_errors=reasons["INDEX_MANIFEST_MISMATCH"],
        calls=sum(r.get("usage", {}).get("calls", 0) for r in terminal),
        repairs=sum(r.get("usage", {}).get("repairs", 0) for r in terminal),
    )
