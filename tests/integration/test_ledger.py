"""Exercise transactions with isolated database files and independent connections."""

import os
from concurrent.futures import ThreadPoolExecutor

import pytest
import sqlalchemy as sa

from app.seed import blocks
from review import schema_v1 as s
from review.service import Actor, Fault, Store
from review.verify import export_head

a = Actor()
r = Actor(user="peer", role="reviewer")
c = Actor(user="curator", role="curator")
source = dict(
    product="NORVASC",
    digest="1" * 64,
    setid="fiction",
    version=1,
    url="https://example.org",
    blocks=[{"id": "b", "text": "90"}],
)
request_data = dict(document_id="A20", revision=3, blocks=["p07"], kind="PROMO")
proof: dict = dict(
    disposition="READY_FOR_REVIEW",
    atoms=[{"id": "a", "evidence_ids": ["e"]}],
    evidence=[{"id": "e", "block_id": "b", "quote": "90", "start": 0, "end": 2}],
    reasons=[],
)


@pytest.fixture
def db(tmp_path):
    store = Store("sqlite:///" + (tmp_path / "test.db").as_posix())
    store.setup()
    store.seed([source], blocks())
    yield store
    store.engine.dispose()


def start(db):
    run = db.mutate(a, "run", "", request_data, "run")
    assert run == db.mutate(a, "run", "", request_data, "run")
    return run["run_id"]


def finish(db):
    start(db)
    return db.finish(db.lease(), proof)


def test_recovery_refuses_an_unrelated_receipt_then_replays_sql(db, tmp_path, monkeypatch):
    from langgraph.types import Command

    from app.settings import Settings
    from app.worker import graph, sync_review

    monkeypatch.delenv("CHECKPOINT_DATABASE_URL", raising=False)
    run = finish(db)
    rid = run["review_id"]
    cfg = {"configurable": {"thread_id": f"demo:{run['id']}:{rid}"}}
    stale = Settings(data=tmp_path / "stale", local=True)
    with graph(stale) as workflow:
        workflow.invoke({"review_id": rid}, cfg)
        workflow.invoke(Command(resume="unrelated-event"), cfg)
    sync_review(db, stale, "demo", run["id"], rid)
    assert db.decision("demo", rid) is None
    claim = db.mutate(r, "claim", rid, {}, "claim")
    decision = db.mutate(
        r, "decision", rid, dict(decision="CHECKED", reason="Checked source"), "decision", claim["etag"]
    )
    before = db.verify("demo", "A20")
    with pytest.raises(RuntimeError, match="Checkpoint receipt mismatch"):
        sync_review(db, stale, "demo", run["id"], rid)
    assert len(db.pending_resumes()) == 1
    fresh = Settings(data=tmp_path / "recovered", local=True)
    for _ in range(2):
        sync_review(db, fresh, "demo", run["id"], rid)
        assert not db.pending_resumes()
        with graph(fresh) as workflow:
            state = workflow.get_state(cfg)
            assert not state.next and state.values["event_id"] == decision["event_id"]
        assert db.verify("demo", "A20") == before


def test_patch_conflict_undo_and_refresh(db):
    run = finish(db)
    content = dict(run_id=run["id"], target="p07", new_text="90")
    first, second = [db.mutate(a, "patch", "", content, k) for k in ("one", "two")]

    def apply(preview):
        return db.mutate(
            a,
            "apply",
            preview["id"],
            dict(confirm=True, old_hash=preview["old_hash"]),
            "apply",
            preview["etag"],
        )

    changed = apply(first)
    assert apply(first) == changed
    assert changed["unchanged"] == 19 and changed["dependents"] == ["p08", "p12"]
    assert db.read(a, "review", run["review_id"])["stale"]
    with pytest.raises(Fault) as stale:
        apply(second)
    assert stale.value.status == 412
    job = db.lease(run_id=changed["run_id"])
    db.finish(job, proof)
    undo = db.mutate(
        a, "patch", "", dict(run_id=changed["run_id"], target="p07", undo_revision=3), "undo"
    )
    assert apply(undo)["revision"] == 5
    assert db.read(a, "document", "A20")["blocks"] == db.read(a, "document", "A20@3")["blocks"]
    assert db.verify("demo", "A20")["verified"]


def test_race_rollback_and_replay(db):
    rid = finish(db)["review_id"]

    def claim(user):
        try:
            return db.mutate(user, "claim", rid, {}, "take")
        except Fault as exc:
            return exc.status

    peers = [r, Actor(user="peer2", role="reviewer")]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(claim, peers))
    assert results.count(409) == 1
    winner = 1 - results.index(409)

    def decide():
        return db.mutate(
            peers[winner],
            "decision",
            rid,
            dict(decision="CHECKED", reason="Inspected"),
            "decide",
            results[winner]["etag"],
        )

    checkpoint = db.verify("demo", "A20")
    with db.engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TRIGGER fail BEFORE INSERT ON outbox WHEN NEW.topic='resume' BEGIN SELECT RAISE(ABORT,'fault'); END"
        )
    with pytest.raises(sa.exc.IntegrityError):
        decide()
    assert not db.decision("demo", rid) and db.verify("demo", "A20") == checkpoint
    with db.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER fail")
    assert decide() == decide()
    assert len(db.pending_resumes()) == 1
    db.ack_resume("demo", rid)
    assert not db.pending_resumes()
    db.mutate(c, "refresh", "", dict(product="NORVASC", reason="Simulation"), "next")
    assert db.decision("demo", rid)["stale"] and db.read(r, "review", rid)["decision"] == "CHECKED"
    assert db.verify("demo", "A20", checkpoint["head"])["verified"]


def test_leases_tenant_and_binding(db):
    run_id = start(db)
    with pytest.raises(Fault) as conflict:
        db.mutate(a, "run", "", dict(request_data, blocks=["p08"]), "run")
    assert conflict.value.status == 409
    assert db.read(Actor("foreign"), "runs") == {"items": []}
    with pytest.raises(Fault):
        db.read(Actor("foreign"), "run", run_id)
    old = db.lease(seconds=-1)
    fresh = db.lease()
    with pytest.raises(Fault):
        db.finish(old, proof)
    result = db.finish(fresh, dict(proof, evidence=[dict(proof["evidence"][0], quote="300")]))
    assert result["disposition"] == "HOLD_ERROR" and not result["review_id"]
    assert db.finish(fresh, proof) == result


def test_tamper_and_rollback(db, tmp_path):
    path = tmp_path / "checkpoint.json"
    export_head(db, "demo", "A20", path)
    with pytest.raises(FileExistsError):
        export_head(db, "demo", "A20", path)
    before = db.verify("demo", "A20")["head"]
    start(db)
    checkpoint = db.verify("demo", "A20")["head"]
    with db.engine.begin() as conn:
        conn.execute(s.event.delete().where(s.event.c.seq > before["seq"]))
        conn.execute(s.head.update().values(**before))
    assert db.verify("demo", "A20")["verified"]
    assert not db.verify("demo", "A20", checkpoint)["verified"]
    with db.engine.begin() as conn:
        conn.execute(s.event.update().values(digest="invalid"))
    assert db.verify("demo", "A20")["error"] == "Digest mismatch at 1"


def test_quarantine_and_scope(db):
    with pytest.raises(Fault):
        db.seed([dict(source, digest="2" * 64)], blocks())
    with db.engine.begin() as conn:
        assert conn.scalar(sa.select(s.quarantine.c.raw_hash)) == "2" * 64
        conn.execute(s.scope.update().values(valid_to="2020-01-01"))
    start(db)
    job = db.lease()
    assert not job["source"]
    assert db.finish(job, proof)["reasons"] == ["NO_ELIGIBLE_SOURCE"]


@pytest.mark.postgres
def test_postgres_no_session_or_pool_leak():
    url = os.environ.get("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set TEST_POSTGRES_URL to migrated disposable medverify_app database")
    db = Store(url)
    with db.transaction("demo") as tx:
        assert tx.conn.scalar(sa.text("SELECT current_setting('medverify.tenant')")) == "demo"
        assert not tx.conn.scalar(
            sa.text(
                "SELECT has_table_privilege('event','UPDATE') OR has_table_privilege('event','DELETE')"
            )
        )
        assert tx.conn.scalar(
            sa.text("SELECT relforcerowsecurity FROM pg_class WHERE oid='event'::regclass")
        )
    with db.engine.connect() as conn:
        assert not conn.scalar(sa.text("SELECT current_setting('medverify.tenant',true)"))
        assert not conn.execute(sa.select(s.document)).first()
    assert db.read(Actor("foreign"), "documents") == {"items": []}
    db.engine.dispose()
