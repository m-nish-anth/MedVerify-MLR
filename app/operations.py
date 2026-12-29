"""Readiness is scoped to the pinned catalog and migrations, never an inference success claim."""

import os
from hashlib import sha256
from time import perf_counter

from sqlalchemy import text

from app.seed import blocks, sources
from review.patch import normalize, replace
from review.service import Actor


def preflight(store, settings):
    from engine.search import dense_available

    checks = {}
    try:
        if store.engine.dialect.name == "postgresql":
            checks["runtime_access"] = store.audit_access()
            with store.engine.connect() as c:
                checks["vector"] = bool(
                    c.scalar(text("select 1 from pg_extension where extname='vector'"))
                )
                checks["migration"] = (
                    c.scalar(text("select version_num from alembic_version")) == "0001_workbench"
                )
        else:
            checks["sqlite"] = True
        expected = {r["product"]: r["manifest_hash"] for r in sources()}
        actual = {r["product"]: r["manifest_hash"] for r in store.read(Actor(), "sources")["items"]}
        checks["manifests"] = expected == actual
        checks["seed"] = store.read(Actor(), "document", "A20")["revision"] >= 3
        checks["search"] = os.getenv("SEARCH_BACKEND", "fixture") == "fixture" or dense_available()
    except Exception:
        checks["dependencies"] = False
    return {
        "ready": all(checks.values()),
        "checks": checks,
        "backend": os.getenv("SEARCH_BACKEND", "fixture"),
    }


def stress(pages=200):
    if not 1 <= pages <= 200:
        raise ValueError("Use 1 to 200 synthetic pages")
    # Ten paragraphs per logical page. This measures the editing primitive independently of the UI.
    rows = normalize(
        [
            dict(id=f"p{i:04}", style="body", text=f"Paragraph {i}. " + blocks()[6]["text"])
            for i in range(1, pages * 10 + 1)
        ]
    )
    target = rows[6]
    new = target["text"].replace("300.", "90.")
    before = perf_counter()
    result = replace(rows, target["id"], target["hash"], new)
    seconds = perf_counter() - before
    changed = [a["id"] for a, b in zip(rows, result, strict=True) if a != b]
    if changed != [target["id"]]:
        raise RuntimeError("Non-target drift")
    # Controlled comparator on 20 blocks, deliberately naive global numeric substitution.
    subset = rows[:20]
    t = perf_counter()
    rebuilt = [b["text"].replace("300.", "90.") for b in subset]
    elapsed = perf_counter() - t
    collateral = sum(
        a["text"] != b and a["id"] != target["id"] for a, b in zip(subset, rebuilt, strict=True)
    )
    return dict(
        pages=pages,
        blocks=len(rows),
        unchanged=len(rows) - 1,
        changed=changed,
        seconds=seconds,
        body_manifest=sha256("".join(b["hash"] for b in result).encode()).hexdigest(),
        comparator="global replacement on a repeated-number stress fixture",
        subset=len(subset),
        collateral=collateral,
        comparator_seconds=elapsed,
        model_tokens=0,
    )
