"""JCS event ledger. Mutation and its event must use the same transaction."""

from . import schema_v1 as s
from .db import Actor, Tx, clock, digest, uid

ZERO = "0" * 64
POLICY = "preflight-v1"


def enqueue(tx: Tx, topic: str, aggregate_id: str):
    tx.add(s.outbox, outbox_id=uid(), topic=topic, aggregate_id=aggregate_id, created_at=clock())


def append(
    tx: Tx,
    actor: Actor,
    stream: str,
    action: str,
    *,
    revision: int | None = None,
    run: dict | None = None,
    outcome: str | None = None,
    reason: str | None = None,
    **details,
) -> str:
    """Accept only sanitized codes and references, never a draft or staff note."""
    current = tx.get(s.head, stream=stream, locked=True, optional=True)
    if not current:
        current = {"seq": 0, "digest": ZERO}
        tx.add(s.head, stream=stream, **current)
    run = run or {}
    source = run.get("source") or {}
    result = run.get("result") or {}
    event_id = uid()
    seq = current["seq"] + 1
    payload = {
        "id": event_id,
        "tenant": tx.tenant,
        "stream": stream,
        "seq": seq,
        "prev": current["digest"],
        "action": action,
        "actor": actor.user,
        "role": actor.role,
        "at": clock(),
        "run_id": run.get("run_id"),
        "revision": revision or run.get("revision"),
        "source_digest": source.get("digest"),
        "manifest": source.get("manifest_hash"),
        "source_version": source.get("version"),
        "generation": source.get("generation"),
        "evidence_hashes": [e["quote_hash"] for e in result.get("evidence", [])],
        "outcome": outcome,
        "reason": reason,
        "policy": POLICY,
        "evidence_policy": result.get("policy"),
        "prompt": result.get("prompt_revision") or result.get("prompt"),
        "model": result.get("model_revision"),
        **details,
    }
    checksum = digest(payload)
    tx.add(s.event, stream=stream, seq=seq, event_id=event_id, payload=payload, digest=checksum)
    tx.update(s.head, {"seq": seq, "digest": checksum}, stream=stream)
    enqueue(tx, "event", event_id)
    return event_id


def read_chain(tx: Tx, stream: str, checkpoint: dict | None = None):
    head = tx.get(s.head, stream=stream, optional=True)
    rows = tx.conn.execute(tx.query(s.event, stream=stream).order_by(s.event.c.seq)).mappings()
    return verify_chain(tx.tenant, stream, rows, head, checkpoint)


def verify_chain(tenant, stream, rows, head, checkpoint=None):
    """Verify the observed history and, optionally, a previously retained head."""
    prev = ZERO
    entries = []
    error = None
    for seq, row in enumerate(rows, start=1):
        payload = row["payload"]
        if not isinstance(payload, dict):
            error = error or f"Invalid payload at {seq}"
            break
        if not error:
            if seq != row["seq"] or type(payload.get("seq")) is not int or seq != payload["seq"]:
                error = f"Sequence gap at {seq}"
            elif (
                payload.get("stream") != stream
                or payload.get("tenant") != tenant
                or row["event_id"] != payload.get("id")
            ):
                error = f"Wrong stream or event at {seq}"
            else:
                try:
                    if prev != payload.get("prev") or row["digest"] != digest(payload):
                        error = f"Digest mismatch at {seq}"
                except ValueError:  # Invalid RFC 8785 numbers or Unicode.
                    error = f"Invalid payload at {seq}"
        prev = row["digest"]
        entries.append({**payload, "digest": prev})
    if not error and (not head or len(entries) != head["seq"] or prev != head["digest"]):
        error = f"Head mismatch at {len(entries) + 1}"
    if checkpoint is not None and not error:
        index = checkpoint.get("seq")
        if (
            type(index) is not int
            or not 1 <= index <= len(entries)
            or checkpoint.get("tenant", tenant) != tenant
            or checkpoint.get("stream", stream) != stream
            or entries[index - 1]["digest"] != checkpoint.get("digest")
        ):
            error = "External checkpoint mismatch"
    return {
        "items": entries,
        "verified": error is None,
        "error": error,
        "head": {"seq": (head or {}).get("seq", 0), "digest": (head or {}).get("digest", ZERO)},
    }
