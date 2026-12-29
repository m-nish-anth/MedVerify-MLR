"""Leased work and immutable server-side evidence handles."""

from copy import deepcopy

import sqlalchemy as sa

from . import audit, scope
from . import schema_v1 as s
from .db import Actor, Tx, body_hash, clock, digest, require, uid


def enqueue(tx: Tx, actor: Actor, doc, blocks, kind):
    require(kind == doc["purpose"] and 0 < len(blocks) <= 10 and len(set(blocks)) == len(blocks))
    rev = tx.get(s.revision, document_id=doc["document_id"], revision=doc["revision"])
    require(set(blocks) <= {b["id"] for b in rev["blocks"]})
    source = scope.resolve(tx, doc)
    response = {"run_id": uid(), "trace_id": uid(), "execution": "QUEUED"}
    row = dict(
        **response,
        document_id=doc["document_id"],
        revision=doc["revision"],
        product=doc["product"],
        blocks=blocks,
        kind=kind,
        source=source,
        source_id=source["source_id"] if source else None,
        request_digest=digest([rev["etag"], blocks, kind, source]),
        created_at=clock(),
        result={},
        stale=False,
    )
    tx.add(s.run, **row)
    tx.add(s.job, run_id=row["run_id"], status="QUEUED", attempts=0, created_at=row["created_at"])
    audit.append(tx, actor, row["document_id"], "RUN_QUEUED", run=row)
    audit.enqueue(tx, "job", row["run_id"])
    return response


def lease(tx, run_id, seconds):
    stmt = tx.query(s.job).where(
        sa.or_(
            s.job.c.status == "QUEUED",
            sa.and_(s.job.c.status == "LEASED", s.job.c.lease_until <= clock()),
        )
    )
    if run_id is not None:
        stmt = stmt.where(s.job.c.run_id == run_id)
    job = (
        tx.conn.execute(
            stmt.order_by(s.job.c.created_at, s.job.c.run_id).with_for_update(skip_locked=True).limit(1)
        )
        .mappings()
        .first()
    )
    if not job:
        return None
    run_id = job["run_id"]
    run = tx.get(s.run, run_id=run_id)
    doc = tx.get(s.document, document_id=run["document_id"])
    rev = tx.get(s.revision, document_id=run["document_id"], revision=run["revision"])
    by_id = {b["id"]: b for b in rev["blocks"]}
    values = {
        "lease_id": uid(),
        "lease_until": clock(seconds),
        "attempts": job["attempts"] + 1,
        "status": "LEASED",
    }
    tx.update(s.job, values, run_id=run_id)
    tx.update(s.run, {"execution": "RUNNING"}, run_id=run_id)
    tx.update(s.outbox, {"delivered_at": clock()}, topic="job", aggregate_id=run_id)
    return {
        "tenant": tx.tenant,
        "run_id": run_id,
        "document_id": doc["document_id"],
        "product": doc["product"],
        "kind": run["kind"],
        "revision": run["revision"],
        "trace_id": run["trace_id"],
        "created_at": run["created_at"],
        "source": run["source"] if scope.current(tx, doc, run) else None,
        "blocks": [by_id[k] for k in run["blocks"]],
        **values,
    }


def checked_quote(tx, source, item):
    block = (
        tx.conn.execute(
            sa.select(s.source_block).filter_by(source_id=source["source_id"], id=item["block_id"])
        )
        .mappings()
        .first()
    )
    start, end = item["start"], item["end"]
    if (
        not block
        or type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= len(block["text"])
    ):
        return False
    text = block["text"]
    checksum = body_hash(text[start:end])
    return (
        item.get("source_id", source["source_id"]) == source["source_id"]
        and item["quote"] == text[start:end]
        and item.get("digest", checksum) == checksum
        and item.get("section", block["section"]) == block["section"]
        and block["hash"] == body_hash(text)
    )


def evidence_valid(tx, run):
    rows = run["result"].get("evidence", [])
    if not rows:
        return False
    for item in rows:
        stored = tx.get(s.evidence, evidence_id=item["id"], run_id=run["run_id"], optional=True)
        if (
            not stored
            or stored["payload"] != item
            or stored["source_id"] != run["source_id"]
            or any(stored[k] != item[k] for k in ("block_id", "start", "end", "quote_hash"))
            or stored["quote_hash"] != body_hash(item["quote"])
            or not checked_quote(tx, run["source"], item)
        ):
            return False
    return True


def error(code):
    return {
        "disposition": "HOLD_ERROR",
        "reasons": [code],
        "atoms": [],
        "evidence": [],
        "proposal": None,
    }


def validate_result(tx, run, result):
    result = deepcopy(result)
    if not run["source"]:
        return {**error("NO_ELIGIBLE_SOURCE"), "disposition": "HOLD_EVIDENCE"}
    state = result.get("disposition")
    if state not in {"READY_FOR_REVIEW", "HOLD_EVIDENCE", "HOLD_ERROR", "REFER_MEDICAL"}:
        return error("INVALID_RESULT")
    if state == "HOLD_ERROR":
        return {**result, "evidence": [], "atoms": [], "proposal": None}
    atoms = result.setdefault("atoms", [])
    evidence = result.setdefault("evidence", [])
    if state == "READY_FOR_REVIEW" and (not evidence or not atoms or run["kind"] != "PROMO"):
        return error("INCOMPLETE_PROOF")
    mapping = {}
    try:
        for row in evidence:
            if not checked_quote(tx, run["source"], row) or row["id"] in mapping:
                return error("INVALID_CITATION")
            candidate = row["id"]
            mapping[candidate] = uid()
            row.update(
                candidate_id=candidate,
                id=mapping[candidate],
                quote_hash=body_hash(row["quote"]),
                url=run["source"]["url"],
                source_id=run["source_id"],
            )
        if len(atoms) > 10 or len({a["id"] for a in atoms}) != len(atoms):
            return error("INVALID_ATOMS")
        for atom in atoms:
            ids = atom.get("evidence_ids", [])
            if state == "READY_FOR_REVIEW" and not ids:
                return error("INCOMPLETE_PROOF")
            atom["evidence_ids"] = [mapping[key] for key in ids]
    except (KeyError, TypeError):
        return error("INVALID_CITATION")
    return result


def finish(tx, job, result):
    run_id = job["run_id"]
    stored = tx.get(s.job, run_id=run_id, locked=True)
    run = tx.get(s.run, run_id=run_id)
    if stored["status"] == "FINISHED":
        return run
    require(
        stored["lease_id"] == job["lease_id"] and stored["lease_until"] > clock(),
        409,
        "Job lease expired",
    )
    doc = tx.get(s.document, document_id=run["document_id"])
    stale = not scope.current(tx, doc, run)
    result = error("STALE_INPUT") if stale else validate_result(tx, run, result)
    disposition = result["disposition"]
    failed = disposition == "HOLD_ERROR"
    for item in result["evidence"]:
        tx.add(
            s.evidence,
            evidence_id=item["id"],
            run_id=run_id,
            source_id=run["source_id"],
            block_id=item["block_id"],
            start=item["start"],
            end=item["end"],
            quote_hash=item["quote_hash"],
            payload=item,
        )
    for atom in result["atoms"]:
        tx.add(s.atom, run_id=run_id, atom_id=atom["id"], payload=atom)
    values = dict(
        result=result,
        disposition=disposition,
        execution="FAILED" if failed else "COMPLETED",
        finished_at=clock(),
        stale=stale,
    )
    run.update(values)
    tx.update(s.run, values, run_id=run_id)
    tx.update(
        s.job,
        dict(status="FINISHED", lease_until=None, last_error="HOLD_ERROR" if failed else None),
        run_id=run_id,
    )
    if not failed:
        tx.add(
            s.review, review_id=uid(), run_id=run_id, status="UNASSIGNED", version=1, created_at=clock()
        )
    reasons = result.get("reasons") or []
    audit.append(
        tx,
        Actor(tx.tenant, "worker", "worker"),
        run["document_id"],
        "RUN_FINISHED",
        run=run,
        outcome=disposition,
        reason=reasons[0] if reasons else None,
    )
    return run
