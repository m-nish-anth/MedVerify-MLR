"""Domain boundary shared by HTTP, worker, CLI and MCP. All mutations are atomic."""

import os
import re

from . import audit, patch, queue, scope
from . import schema_v1 as s
from .db import Actor, Database, Fault, body_hash, clock, digest, make_engine, require, uid

__all__ = ["Actor", "Fault", "Store"]

ACCESS = {
    "document": {"author", "medical"},
    "run": {"author", "medical"},
    "claim": {"reviewer", "medical"},
    "decision": {"reviewer", "medical"},
    "patch": {"author"},
    "apply": {"author"},
    "refresh": {"curator"},
    "restricted": {"author", "medical"},
}
ROLES = {"author", "reviewer", "medical", "curator", "auditor", "safety"}


def public(row):
    return {k: v for k, v in row.items() if k != "tenant_id"}


def allowed(actor, doc):
    return (
        actor.role in {"auditor", "curator"}
        or actor.role == "author"
        and actor.user == doc["author"]
        or actor.role == "medical"
        and doc["purpose"] == "INQUIRY"
        or actor.role == "reviewer"
        and doc["purpose"] == "PROMO"
    )


def document(tx, actor, doc_id, revision=None, locked=False):
    doc = tx.get(s.document, document_id=doc_id, locked=locked)
    require(allowed(actor, doc), 404, "Resource not found")
    n = revision or doc["revision"]
    rev = tx.get(s.revision, document_id=doc_id, revision=n)
    patch.validate_manifest(rev["blocks"])
    require(
        patch.etag(doc_id, n, rev["blocks"]) == rev["etag"], 409, "Stored version integrity failure"
    )
    return {**public(doc), "id": doc_id, "revision": n, "etag": rev["etag"], "blocks": rev["blocks"]}


def insert_revision(tx, doc_id, n, blocks, parent=None):
    tx.add(
        s.revision,
        document_id=doc_id,
        revision=n,
        parent=parent,
        blocks=blocks,
        etag=patch.etag(doc_id, n, blocks),
        created_at=clock(),
    )
    for row in blocks:
        for ref in row["depends_on"]:
            tx.add(s.dependency, document_id=doc_id, revision=n, block_id=row["id"], requires=ref)


def create(tx, actor, data, doc_id=None, n=1):
    doc_id = doc_id or uid()
    fields = {k: data.get(k, scope.DEFAULT.get(k)) for k in scope.KEYS}
    require(fields["purpose"] in ("PROMO", "INQUIRY"))
    require(actor.role == "author" or fields["purpose"] == "INQUIRY", 403, "Inquiry only")
    if data.get("snapshot"):
        selected = scope.resolve(tx, fields)
        require(
            selected and data["snapshot"] in {selected["digest"], selected["source_id"]},
            412,
            "Snapshot changed",
        )
    blocks = patch.normalize(data["blocks"])
    tx.add(s.document, document_id=doc_id, author=actor.user, revision=n, created_at=clock(), **fields)
    insert_revision(tx, doc_id, n, blocks)
    audit.append(tx, actor, doc_id, "DOCUMENT_CREATED", revision=n, after=digest(blocks))
    return document(tx, actor, doc_id)


def review_view(actor, row, run):
    status = "STALE" if run["stale"] else row["status"]
    if status == "CLAIMED" and row["lease_until"] <= clock():
        status = "UNASSIGNED"
    view = public(row)
    if actor.role in {"curator", "auditor"}:
        view["reason"] = None
    return {
        **view,
        "id": row["review_id"],
        "etag": '"' + digest([row["review_id"], row["version"]]) + '"',
        "status": status,
        "assignee": None if status == "UNASSIGNED" else row["assignee"],
        **{k: run[k] for k in ("document_id", "revision", "product", "kind", "disposition", "stale")},
    }


def run_view(tx, actor, row):
    review = tx.get(s.review, run_id=row["run_id"], optional=True)
    result = {**row["result"], **public(row)}
    result.pop("result")
    return {
        "reasons": [],
        "atoms": [],
        "evidence": [],
        "proposal": None,
        "ranks": [],
        **result,
        "id": row["run_id"],
        "review_id": review.get("review_id"),
        "review": review_view(actor, review, row) if review else None,
    }


def read(tx, actor, resource, id):
    if resource == "safety":
        require(actor.role == "safety", 403, "Safety desk only")
        rows = tx.conn.execute(
            tx.query(s.restricted).order_by(s.restricted.c.created_at.desc())
        ).mappings()
        return {"items": [dict(public(row), id=row["case_id"]) for row in rows]}
    require(actor.role in ROLES - {"safety"}, 403, "Forbidden resource")
    if resource == "sources":
        rows = tx.conn.execute(
            tx.query(s.scope, purpose="PROMO").order_by(s.scope.c.product)
        ).mappings()
        return {"items": [item for row in rows if (item := scope.resolve(tx, row))]}
    if resource == "document":
        key, _, n = id.partition("@")
        require(not n or n.isdecimal() and len(n) <= 8 and int(n) > 0)
        return document(tx, actor, key, int(n) if n else None)
    if resource == "history":
        document(tx, actor, id)
        return audit.read_chain(tx, id)
    if resource in {"run", "review", "evidence"}:
        review = tx.get(s.review, review_id=id) if resource == "review" else {}
        evidence = tx.get(s.evidence, evidence_id=id) if resource == "evidence" else {}
        run = tx.get(s.run, run_id=(review or evidence).get("run_id", id))
        doc = document(tx, actor, run["document_id"])
        run = scope.observed(tx, doc, run)
        if review:
            return review_view(actor, review, run)
        if evidence:
            require(
                evidence["payload"] in run["result"].get("evidence", [])
                and evidence["payload"]["id"] == id
                and queue.evidence_valid(tx, run),
                409,
                "Citation integrity failure",
            )
            return {**evidence["payload"], "run_id": run["run_id"], "source": run["source"]}
        return run_view(tx, actor, run)
    docs = {
        r["document_id"]: r
        for r in tx.conn.execute(
            tx.query(s.document).order_by(s.document.c.created_at.desc())
        ).mappings()
        if allowed(actor, r)
    }
    if resource == "documents":
        return {
            "items": [
                {
                    **public(doc),
                    "id": key,
                    "etag": tx.get(s.revision, document_id=key, revision=doc["revision"])["etag"],
                }
                for key, doc in docs.items()
            ]
        }
    require(resource in {"runs", "queue"}, 404, "Resource not found")
    rows = (
        tx.query(s.run).where(s.run.c.document_id.in_(docs.keys())).order_by(s.run.c.created_at.desc())
    )
    if id:
        rows = rows.where(s.run.c.document_id == id)
    active: dict = {}
    items = [
        run_view(tx, actor, scope.observed(tx, docs[row["document_id"]], row, active))
        for row in tx.conn.execute(rows).mappings()
    ]
    if resource == "queue":
        items = [r["review"] for r in items if r["review"]]
    return {"items": items}


def adjudicate(tx, actor, action, id, data, etag):
    row = tx.get(s.review, review_id=id, locked=True)
    run = tx.get(s.run, run_id=row["run_id"])
    doc = document(tx, actor, run["document_id"], locked=True)
    require(actor.user != doc["author"], 403, "A separate reviewer is required")
    require(scope.current(tx, doc, run), 412, "Prior source or revision is stale")
    values = {"version": row["version"] + 1}
    if action == "claim":
        require(
            review_view(actor, row, run)["status"] == "UNASSIGNED", 409, "Already claimed or decided"
        )
        values.update(status="CLAIMED", assignee=actor.user, lease_until=clock(600))
        audit.append(tx, actor, doc["id"], "REVIEW_CLAIMED", run=run, review_id=id)
    else:
        require(etag == review_view(actor, row, run)["etag"], 412, "Review changed")
        require(
            row["status"] == "CLAIMED"
            and row["assignee"] == actor.user
            and row["lease_until"] > clock(),
            409,
            "Claim the review first",
        )
        decision = data["decision"]
        require(decision in {"CHECKED", "RETURNED", "ESCALATED"} and data["reason"].strip())
        if decision == "CHECKED":
            require(
                run["kind"] == "PROMO"
                and run["disposition"] == "READY_FOR_REVIEW"
                and queue.evidence_valid(tx, run),
                409,
                "Valid supporting evidence is required",
            )
        event_id = audit.append(
            tx,
            actor,
            doc["id"],
            "REVIEW_DECIDED",
            run=run,
            outcome=decision,
            review_id=id,
            reason="HUMAN_REVIEW",
            note_hash=body_hash(data["reason"]),
        )
        values.update(
            status=decision,
            decision=decision,
            reason=data["reason"],
            event_id=event_id,
            lease_until=None,
            decided_at=clock(),
        )
        audit.enqueue(tx, "resume", id)
    tx.update(s.review, values, review_id=id)
    return review_view(actor, {**row, **values}, run)


def preview(tx, actor, data):
    run = tx.get(s.run, run_id=data["run_id"])
    doc = document(tx, actor, run["document_id"])
    require(doc["purpose"] == "PROMO", 403, "Cannot revise inquiries")
    require(
        scope.current(tx, doc, run) and data.get("revision", run["revision"]) == run["revision"],
        412,
        "Recheck this revision",
    )
    target = data["target"]
    require(
        target in run["blocks"] and run["execution"] == "COMPLETED" and run["source"],
        422,
        "Select a checked paragraph with a current source",
    )
    blocks = doc["blocks"]
    old = next(b for b in blocks if b["id"] == target)
    undo = data.get("undo_revision")
    new = data.get("new_text")
    require((undo is None) != (new is None))
    if undo is not None:
        require(0 < undo < doc["revision"])
        prior = document(tx, actor, doc["id"], undo)
        new = next(b["text"] for b in prior["blocks"] if b["id"] == target)
    patch.replace(blocks, target, old["hash"], new)
    deps, incomplete = patch.impact(blocks, target)
    pid = uid()
    reason = "RESTORE_PRIOR_BODY" if undo else "MANUAL_EDIT"
    if not undo and new == run["result"].get("proposal"):
        reason = (run["result"].get("reasons") or ["SOURCE_CORRECTION"])[0]
    value = dict(
        id=pid,
        patch_id=pid,
        run_id=run["run_id"],
        document_id=doc["id"],
        revision=doc["revision"],
        old_text=old["text"],
        new_text=new,
        old_hash=old["hash"],
        target=target,
        etag=doc["etag"],
        expires_at=clock(900),
        unchanged=len(blocks) - 1,
        dependents=deps,
        whole_asset=incomplete,
        hashes={b["id"]: b["hash"] for b in blocks if b["id"] != target},
        reason=reason,
        evidence=[e["id"] for e in run["result"]["evidence"]],
        source_digest=run["source"]["digest"],
        generation=run["source"]["generation"],
        policy=audit.POLICY,
    )
    tx.add(
        s.patch,
        patch_id=pid,
        run_id=run["run_id"],
        document_id=doc["id"],
        revision=doc["revision"],
        actor=actor.user,
        preview=value,
        digest=digest(value),
    )
    audit.append(tx, actor, doc["id"], "PATCH_PREVIEWED", run=run, patch_id=pid, reason=reason)
    return value


def apply_patch(tx, actor, id, data, etag):
    ref = tx.get(s.patch, patch_id=id)
    doc = document(tx, actor, ref["document_id"], locked=True)
    stored = tx.get(s.patch, patch_id=id, locked=True)
    p = stored["preview"]
    run = tx.get(s.run, run_id=stored["run_id"])
    require(stored["actor"] == actor.user, 403, "Only preview owner can confirm")
    require(data.get("confirm") is True)
    require(
        stored["applied_at"] is None
        and p["expires_at"] > clock()
        and digest(p) == stored["digest"]
        and etag == doc["etag"] == p["etag"]
        and p["old_hash"] == data["old_hash"]
        and scope.current(tx, doc, run)
        and p["policy"] == audit.POLICY,
        412,
        "This preview expired or changed. Generate another preview.",
    )
    revised = patch.replace(doc["blocks"], p["target"], p["old_hash"], p["new_text"])
    n = doc["revision"] + 1
    insert_revision(tx, doc["id"], n, revised, doc["revision"])
    tx.update(s.document, {"revision": n}, document_id=doc["id"])
    tx.update(s.patch, {"applied_at": clock()}, patch_id=id)
    affected = [p["target"], *p["dependents"]]
    # Decisions are revision-bound, even unchanged blocks need a fresh revision before sign-off.
    rows = tx.conn.execute(tx.query(s.run, document_id=doc["id"], stale=False)).mappings()
    scope.stale(tx, [r["run_id"] for r in rows])
    new_doc = document(tx, actor, doc["id"])
    audit.append(
        tx,
        actor,
        doc["id"],
        "PATCH_APPLIED",
        run=run,
        revision=n,
        patch_id=id,
        before=p["old_hash"],
        after=body_hash(p["new_text"]),
        target=p["target"],
        reason=p["reason"],
    )
    jobs = [queue.enqueue(tx, actor, new_doc, [key], "PROMO") for key in affected]
    return {
        **jobs[0],
        "document_id": doc["id"],
        "revision": n,
        "etag": new_doc["etag"],
        "unchanged": p["unchanged"],
        "hashes": p["hashes"],
        "dependents": p["dependents"],
        "recheck_run_ids": [j["run_id"] for j in jobs[1:]],
    }


def command(tx, actor, action, id, data, etag):
    if action == "document":
        return create(tx, actor, data)
    if action == "run":
        doc = document(tx, actor, data["document_id"], locked=True)
        require(doc["author"] == actor.user, 403, "Only the author can request preflight")
        require(doc["revision"] == data["revision"], 412, "Revision changed")
        return queue.enqueue(tx, actor, doc, data["blocks"], data["kind"])
    if action in {"claim", "decision"}:
        return adjudicate(tx, actor, action, id, data, etag)
    if action == "patch":
        return preview(tx, actor, data)
    if action == "apply":
        return apply_patch(tx, actor, id, data, etag)
    if action == "refresh":
        return scope.refresh(tx, actor, data)
    if action == "restricted":
        ref = data["reference"]
        require(re.fullmatch("[a-zA-Z0-9_-]{1,100}", ref))
        item = {"case_id": uid(), "reference": ref, "created_at": clock()}
        tx.add(s.restricted, **item)
        audit.append(tx, actor, "restricted", "RESTRICTED_HANDOFF", case_id=item["case_id"])
        return {"id": item["case_id"], **item}
    raise Fault(404, "Resource not found")


class Store(Database):
    def __init__(self, url: str):
        super().__init__(url)
        if os.getenv("MEDVERIFY_ENV", "local") != "local" and not self.audit_access():
            self.engine.dispose()
            raise RuntimeError("Private runtime requires restricted PostgreSQL access")

    def setup(self):
        with self.engine.begin() as conn:
            if conn.dialect.name == "sqlite":
                s.create_schema(conn)

    def seed(self, sources, blocks, tenant="demo"):
        migration = os.getenv("MIGRATION_DATABASE_URL")
        admin = (
            make_engine(migration) if migration and self.engine.dialect.name == "postgresql" else None
        )
        try:
            with self.transaction(tenant, write=True, engine=admin) as tx:
                ok = scope.register(tx, sources)
                if ok and not tx.get(s.document, document_id="A20", optional=True):
                    create(tx, Actor(tenant), {"product": "NORVASC", "blocks": blocks}, "A20", 3)
        finally:
            if admin:
                admin.dispose()
        require(ok, 409, "Unexpected source digest quarantined")

    def read(self, actor: Actor, resource: str, id: str = "") -> dict:
        with self.transaction(actor.tenant) as tx:
            return read(tx, actor, resource, id)

    def mutate(
        self, actor: Actor, action: str, id: str, data: dict, key: str, etag: str | None = None
    ) -> dict:
        require(actor.role in ACCESS.get(action, set()), 403, "Forbidden action")
        require(key and key.strip() and len(key) <= 160, 422, "Idempotency-Key required")
        fingerprint = digest([actor.role, data, etag])
        identity = {"actor": actor.user, "route": f"{action}/{id}", "request_key": key}
        with self.transaction(actor.tenant, write=True) as tx:
            prior = tx.get(s.receipt, optional=True, **identity)
            if prior:
                require(
                    prior["request_digest"] == fingerprint, 409, "Key already used for another request"
                )
                return prior["response"]
            result = command(tx, actor, action, id, data, etag)
            tx.add(
                s.receipt, **identity, request_digest=fingerprint, response=result, created_at=clock()
            )
            return result

    def lease(self, tenant="demo", run_id=None, seconds=60):
        with self.transaction(tenant, write=True) as tx:
            return queue.lease(tx, run_id, seconds)

    def finish(self, job, result):
        with self.transaction(job["tenant"], write=True) as tx:
            run = queue.finish(tx, job, result)
            return run_view(tx, Actor(job["tenant"], "worker", "auditor"), run)

    def decision(self, tenant, review_id):
        with self.transaction(tenant) as tx:
            row = tx.get(s.review, review_id=review_id, optional=True)
            if not row.get("decision"):
                return None
            return {k: row[k] for k in ("decision", "event_id", "review_id", "run_id")} | {
                "stale": row["status"] == "STALE"
            }

    def pending_resumes(self, tenant="demo"):
        with self.transaction(tenant) as tx:
            rows = tx.conn.execute(
                tx.query(s.outbox, topic="resume", delivered_at=None).order_by(s.outbox.c.created_at)
            ).mappings()
            return [
                {
                    "tenant": tenant,
                    "review_id": r["aggregate_id"],
                    "run_id": tx.get(s.review, review_id=r["aggregate_id"])["run_id"],
                }
                for r in rows
            ]

    def ack_resume(self, tenant, review_id):
        with self.transaction(tenant, write=True) as tx:
            tx.update(s.outbox, {"delivered_at": clock()}, topic="resume", aggregate_id=review_id)

    def verify(self, tenant, document_id, checkpoint=None):
        with self.transaction(tenant) as tx:
            result = audit.read_chain(tx, document_id, checkpoint)
            result.pop("items")
            return result
