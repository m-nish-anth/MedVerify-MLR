"""Exercise real row policies, concurrent transactions and replay on a disposable DB."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
import sqlalchemy as sa
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.seed import blocks
from app.settings import Settings
from app.worker import graph, inspect_job, process, sync_review
from review import schema_v1 as s
from review.db import Actor, Fault, clock
from review.service import Store

pytestmark = pytest.mark.postgres


@pytest.fixture
def db(monkeypatch):
    url = os.environ.get("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set TEST_POSTGRES_URL to a seeded, disposable PostgreSQL runtime login")
    monkeypatch.setenv("MODEL_MODE", "fixture")
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    monkeypatch.setenv("RETRIEVAL_MODE", "fixture")
    monkeypatch.setenv("ALLOW_NETWORK", "false")
    store = Store(url)
    try:
        assert store.audit_access()
        yield store
    finally:
        store.engine.dispose()


@pytest.fixture
def case(db):
    author = Actor(tenant="pg-" + uuid4().hex)
    with db.transaction("demo") as tx:
        scope = tx.get(s.scope, product="NORVASC", purpose="PROMO")
    with db.transaction(author.tenant, write=True) as tx:
        scope.pop("tenant_id")
        tx.add(s.scope, **scope)
    draft = blocks()
    draft[6]["text"] = draft[6]["text"].replace("300.", "90.")
    doc = db.mutate(author, "document", "", dict(product="NORVASC", blocks=draft), "create")
    return author, dict(document_id=doc["id"], revision=1, blocks=["p07"], kind="PROMO")


def compete(action, participants):
    """Synchronize the starts, then let PostgreSQL order the short transactions."""
    barrier = Barrier(len(participants), timeout=10)

    def invoke(arg):
        barrier.wait()
        try:
            return action(arg)
        except Fault as err:
            return err.status

    with ThreadPoolExecutor(len(participants)) as pool:
        return list(pool.map(invoke, participants))


def checked(db, case):
    actor, request = case
    receipt = db.mutate(actor, "run", "", request, "run")
    job = db.lease(actor.tenant, receipt["run_id"])
    run = db.finish(job, inspect_job(job))
    assert run["disposition"] == "READY_FOR_REVIEW"
    return run


def test_runtime_cannot_rewrite_audit_events(db):
    # Even an unexpected grant must leave the disposable test database unchanged.
    for statement in (
        "DROP TABLE public.event",
        "TRUNCATE public.event",
        "UPDATE public.event SET digest = digest WHERE false",
        "DELETE FROM public.event WHERE false",
        "DROP TABLE public.audit_head",
        "TRUNCATE public.audit_head",
        "DELETE FROM public.audit_head WHERE false",
    ):
        with db.engine.connect() as conn, pytest.raises(sa.exc.ProgrammingError) as denied:
            conn.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
            conn.exec_driver_sql(statement)
        assert getattr(denied.value.orig, "sqlstate", None) == "42501", statement
    with db.engine.connect() as conn:
        # A mutable cursor is required to advance the chain in the append transaction.
        assert conn.scalar(sa.text("SELECT has_table_privilege('public.audit_head', 'UPDATE')"))
        assert not conn.scalar(sa.text("SELECT has_any_column_privilege('public.event', 'UPDATE')"))


def test_rls_pool_join_owner_and_vector(db, case, monkeypatch):
    actor, request = case
    with db.transaction(actor.tenant) as tx:
        pid = tx.conn.scalar(sa.text("SELECT pg_backend_pid()"))
        assert tx.conn.scalar(sa.select(s.document.c.tenant_id)) == actor.tenant
        assert tx.conn.scalar(sa.text("SELECT '[1,0]'::vector <=> '[0,1]'::vector")) == 1
        assert (
            tx.conn.scalar(
                sa.text("""
            SELECT format_type(atttypid, atttypmod) FROM pg_attribute
            WHERE attrelid='chunk'::regclass AND attname='embedding'
        """)
            )
            == "vector(384)"
        )
    with db.engine.connect() as conn:
        assert conn.scalar(sa.text("SELECT pg_backend_pid()")) == pid
        assert not conn.execute(sa.select(s.document)).first()
    with db.transaction("demo") as tx:
        # Deliberately omit every tenant predicate.
        assert not tx.conn.scalar(
            sa.text("""
            SELECT d.document_id FROM document d JOIN revision r USING (document_id)
            WHERE d.document_id = :foreign
        """),
            {"foreign": request["document_id"]},
        )
    with pytest.raises(sa.exc.ProgrammingError) as denied, db.transaction("demo", write=True) as tx:
        tx.conn.execute(
            s.restricted.insert().values(
                tenant_id=actor.tenant, case_id="forbidden", reference="x", created_at=clock()
            )
        )
    assert getattr(denied.value.orig, "sqlstate", None) == "42501"
    with pytest.raises(sa.exc.IntegrityError) as invalid, db.transaction("demo", write=True) as tx:
        tx.add(s.dependency, document_id=request["document_id"], revision=1, block_id="a", requires="b")
    assert getattr(invalid.value.orig, "sqlstate", None) == "23503"
    monkeypatch.setenv("MEDVERIFY_ENV", "private")
    if owner := os.getenv("MIGRATION_DATABASE_URL"):
        with pytest.raises(RuntimeError, match="restricted PostgreSQL"):
            Store(owner)


@pytest.fixture
def cold_graph(monkeypatch):
    """Exercise concurrent first use even if the test cluster already has graph tables."""
    url = os.environ.get("CHECKPOINT_DATABASE_URL")
    if not url:
        yield  # The existing SQLite checkpoint variant uses tmp_path.
        return
    name = "cold_graph_" + uuid4().hex
    schema = sql.Identifier(name)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            fresh = make_conninfo(url, options=f"-c search_path={name}")
            monkeypatch.setenv("CHECKPOINT_DATABASE_URL", fresh)
            yield
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


@pytest.mark.usefixtures("cold_graph")
def test_review_race_database_abort_and_checkpoint_replay(db, case, tmp_path):
    author, request = case
    tenant, doc_id = author.tenant, request["document_id"]
    run = checked(db, case)
    rid = run["review_id"]
    reviewers = [Actor(tenant, name, "reviewer") for name in ("one", "two")]
    claims = compete(lambda actor: db.mutate(actor, "claim", rid, {}, "claim"), reviewers)
    assert claims.count(409) == 1
    i = 1 - claims.index(409)

    def decide(key):
        return db.mutate(
            reviewers[i],
            "decision",
            rid,
            dict(decision="CHECKED", reason="Checked quote"),
            key,
            claims[i]["etag"],
        )

    before = db.verify(tenant, doc_id)

    # Force a real server error on the final insert after event, head, resume and decision.
    def fail_receipt(conn, cursor, sql, parameters, context, many):
        if sql.startswith("INSERT INTO request_key"):
            cursor.execute("SELECT 1 / 0")

    sa.event.listen(db.engine, "before_cursor_execute", fail_receipt)
    try:
        with pytest.raises(sa.exc.DataError) as failure:
            decide("decision")
        assert getattr(failure.value.orig, "sqlstate", None) == "22012"
    finally:
        sa.event.remove(db.engine, "before_cursor_execute", fail_receipt)
    assert db.verify(tenant, doc_id) == before
    assert not db.decision(tenant, rid) and not db.pending_resumes(tenant)
    decisions = compete(decide, ["decision", "concurrent"])
    assert decisions.count(412) == 1
    index = 1 - decisions.index(412)
    assert decide(["decision", "concurrent"][index]) == decisions[index]
    history = db.read(author, "history", doc_id)
    assert history["verified"] and history["head"]["seq"] == before["head"]["seq"] + 1
    event = history["items"][-1]
    assert event["prompt"] == run["prompt"] and event["evidence_policy"] == run["policy"]
    assert event["id"] == decisions[index]["event_id"] and len(db.pending_resumes(tenant)) == 1
    settings = Settings(url=os.environ["TEST_POSTGRES_URL"], data=tmp_path, embedded=False)
    # Simulate a crash before constructing the interrupt, then duplicate delivery.
    assert compete(lambda _: sync_review(db, settings, tenant, run["id"], rid), range(2)) == [
        None,
        None,
    ]
    assert not db.pending_resumes(tenant)
    with graph(settings) as workflow:
        state = workflow.get_state({"configurable": {"thread_id": f"{tenant}:{run['id']}:{rid}"}})
        assert not state.next and state.values["event_id"] == event["id"]
    curator = Actor(tenant, "curator", "curator")
    db.mutate(curator, "refresh", "", dict(product="NORVASC", reason="Simulation"), "refresh")
    assert db.read(author, "review", rid)["status"] == "STALE"
    assert db.read(author, "evidence", run["evidence"][0]["id"])["quote"]
    assert db.verify(tenant, doc_id, history["head"])["verified"]


def test_competing_previews_and_stale_worker(db, case):
    author, request = case
    run = checked(db, case)
    tenant = author.tenant
    previews = [
        db.mutate(author, "patch", "", dict(run_id=run["id"], target="p07", new_text=text), text)
        for text in ("First draft", "Second draft")
    ]
    pending = db.mutate(author, "run", "", request, "later")
    leased = db.lease(tenant, pending["run_id"])

    def apply(p):
        return db.mutate(
            author, "apply", p["id"], dict(confirm=True, old_hash=p["old_hash"]), "apply", p["etag"]
        )

    results = compete(apply, previews)
    assert results.count(412) == 1
    i = 1 - results.index(412)
    assert results[i]["revision"] == 2 and results[i]["unchanged"] == 19
    assert apply(previews[i]) == results[i]
    assert db.finish(leased, run)["reasons"] == ["STALE_INPUT"]
    assert db.read(author, "review", run["review_id"])["stale"]
    actions = [e["action"] for e in db.read(author, "history", request["document_id"])["items"]]
    assert actions.count("PATCH_APPLIED") == 1
    assert actions.count("RUN_QUEUED") == 5  # Two initial checks, then p07, p08 and p12.


def test_worker_redelivery_lease_fencing_and_source_expiry(db, case, tmp_path):
    author, request = case
    tenant = author.tenant
    receipt = db.mutate(author, "run", "", request, "pending")
    old = db.lease(tenant, receipt["run_id"], seconds=-1)
    with pytest.raises(Fault) as expired:
        db.finish(old, {})
    assert expired.value.status == 409
    settings = Settings(url=os.environ["TEST_POSTGRES_URL"], data=tmp_path, embedded=False)

    def worker(_):
        separate = Store(settings.url)
        try:
            return process(separate, settings, tenant, limit=1, run_id=receipt["run_id"])
        finally:
            separate.engine.dispose()

    assert sorted(compete(worker, range(3))) == [0, 0, 1]
    run = db.read(author, "run", receipt["run_id"])
    assert run["disposition"] == "READY_FOR_REVIEW" and not run["stale"]
    assert db.finish(old, {})["review_id"] == run["review_id"]
    with db.transaction(tenant, write=True) as tx:
        assert tx.get(s.job, run_id=receipt["run_id"])["attempts"] == 2
        tx.update(s.scope, {"valid_to": "2020-01-01"}, product="NORVASC", purpose="PROMO")
    assert db.read(author, "queue")["items"][0]["status"] == "STALE"
    assert db.read(author, "run", run["id"])["stale"]
    with pytest.raises(Fault) as stale:
        db.mutate(Actor(tenant, "peer", "reviewer"), "claim", run["review_id"], {}, "take")
    assert stale.value.status == 412
