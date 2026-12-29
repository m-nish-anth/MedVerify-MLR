"""Resolve a single active source before retrieval. Never rank across versions."""

import sqlalchemy as sa

from . import audit
from . import schema_v1 as s
from .db import Actor, Fault, Tx, body_hash, clock, require

KEYS = ("product", "market", "language", "audience", "purpose")
DEFAULT = {"market": "US", "audience": "HCP", "language": "en", "purpose": "PROMO"}


def _blocks(manifest, inline):
    if inline is not None:
        for pos, row in enumerate(inline):
            yield {
                "id": row["id"],
                "text": row["text"],
                "hash": body_hash(row["text"]),
                "position": pos,
                "path": row.get("path", ""),
                "section": row.get("section", ""),
                "heading": row.get("heading", ""),
                "qualifiers": row.get("qualifiers", []),
                "kind": row.get("kind", "paragraph"),
            }
        return
    if not manifest.get("manifest_hash"):
        # Metadata-only synthetic sources can exercise eligibility but cannot prove evidence.
        return
    from sources.manifest import load

    label = load(manifest["product"])
    require(
        (label.raw_hash, label.source_id, label.manifest_hash)
        == (manifest["digest"], manifest["source_id"], manifest["manifest_hash"]),
        409,
        "Source identity mismatch",
    )
    for pos, row in enumerate(label.blocks):
        yield {
            "id": row.id,
            "text": row.text,
            "hash": row.hash,
            "position": pos,
            "path": row.path,
            "section": row.section,
            "heading": row.heading,
            "qualifiers": list(row.qualifiers),
            "kind": row.kind,
        }


def register(tx: Tx, sources: list[dict]) -> bool:
    """Return False on a changed digest. Commit quarantine without replacing the active selection."""
    for entry in sources:
        item = entry.copy()
        inline = item.pop("blocks", None)
        key = {"setid": item["setid"], "version": item["version"]}
        source_id = item.setdefault("source_id", f"{key['setid']}:v{key['version']}")
        found = tx.conn.execute(sa.select(s.source).filter_by(**key)).mappings().first()
        if found:
            if found["raw_hash"] != item["digest"] or found["source_id"] != source_id:
                condition = dict(**key, raw_hash=item["digest"])
                if not tx.conn.scalar(sa.select(s.quarantine.c.setid).filter_by(**condition)):
                    tx.conn.execute(s.quarantine.insert().values(**condition, created_at=clock()))
                return False
            require(found["manifest"]["product"] == item["product"], 409, "Wrong product")
        else:
            tx.conn.execute(
                s.source.insert().values(
                    **key,
                    source_id=source_id,
                    spl_id=item.get("spl_id", ""),
                    raw_hash=item["digest"],
                    manifest=item,
                    state="ACTIVE",
                )
            )
            rows = [dict(source_id=source_id, **row) for row in _blocks(item, inline)]
            if rows:
                tx.conn.execute(s.source_block.insert(), rows)
        for purpose in ("PROMO", "INQUIRY"):
            scope = dict(DEFAULT, product=item["product"], purpose=purpose)
            if not tx.get(s.scope, **scope, optional=True):
                tx.add(
                    s.scope,
                    **scope,
                    policy=audit.POLICY,
                    source_id=source_id,
                    valid_from=clock()[:10],
                    valid_to=None,
                    generation=1,
                )
    return True


def resolve(tx: Tx, document: dict) -> dict | None:
    scope = tx.get(s.scope, optional=True, **{key: document[key] for key in KEYS})
    today = clock()[:10]
    if (
        not scope
        or scope["policy"] != audit.POLICY
        or scope["valid_from"] > today
        or scope["valid_to"]
        and scope["valid_to"] < today
    ):
        return None
    ref = (
        tx.conn.execute(sa.select(s.source).filter_by(source_id=scope["source_id"])).mappings().first()
    )
    if not ref or ref["state"] != "ACTIVE" or ref["manifest"]["product"] != document["product"]:
        return None
    return {
        **ref["manifest"],
        "generation": scope["generation"],
        "simulated": scope["generation"] > 1,
        "policy": scope["policy"],
        "valid_from": scope["valid_from"],
        "valid_to": scope["valid_to"],
    }


def current(tx, document, run):
    return (
        not run["stale"]
        and document["revision"] == run["revision"]
        and resolve(tx, document) == run["source"]
    )


def observed(tx, document, run, cache=None):
    """Expiry and deactivation can occur without a refresh writing the stale flag."""
    if run["stale"] or document["revision"] != run["revision"]:
        return {**run, "stale": True}
    if cache is None:
        cache = {}
    key = tuple(document[k] for k in KEYS)
    if key not in cache:
        cache[key] = resolve(tx, document)
    return {**run, "stale": cache[key] != run["source"]}


def stale(tx: Tx, run_ids: list[str]):
    if not run_ids:
        return
    tx.conn.execute(
        s.run.update().where(tx.filters(s.run), s.run.c.run_id.in_(run_ids)).values(stale=True)
    )
    tx.conn.execute(
        s.review.update()
        .where(tx.filters(s.review), s.review.c.run_id.in_(run_ids))
        .values(status="STALE", lease_until=None, version=s.review.c.version + 1)
    )


def refresh(tx: Tx, actor: Actor, data: dict):
    product = data["product"]
    require(data["reason"].strip(), 422, "Specify a reason")
    where = tx.filters(s.scope, product=product)
    if not tx.conn.scalar(sa.select(s.scope.c.product).where(where)):
        raise Fault(404, "Resource not found")
    tx.conn.execute(s.scope.update().where(where).values(generation=s.scope.c.generation + 1))
    source = resolve(tx, dict(DEFAULT, product=product))
    if source is None:
        raise Fault(409, "Cannot simulate an inactive source")
    # Generation advanced for all purposes and audiences, even if an inquiry
    # resolves to a different source ID from the promotion.
    runs = tx.conn.execute(tx.query(s.run, product=product, stale=False)).mappings().all()
    stale(tx, [r["run_id"] for r in runs])
    # A refresh has its own stream, plus a reference on each affected document.
    change_id = audit.append(
        tx,
        actor,
        "source/" + product,
        "SOURCE_REFRESHED",
        run={"source": source},
        outcome="SIMULATED",
        reason="SIMULATED_REFRESH",
        note_hash=body_hash(data["reason"]),
    )
    for doc_id in sorted({r["document_id"] for r in runs}):
        doc = tx.get(s.document, document_id=doc_id)
        audit.append(
            tx,
            actor,
            doc_id,
            "SOURCE_REFRESHED",
            revision=doc["revision"],
            run={"source": source},
            outcome="STALE",
            reason="SIMULATED_REFRESH",
            change_id=change_id,
        )
    return {**source, "event_id": change_id, "stale_count": len(runs)}
