import os
import time
from contextlib import contextmanager

import psycopg
import pytest

from app import worker
from app.worker_health import healthy, heartbeat_path


def test_probe_requires_a_recent_file(tmp_path, monkeypatch):
    monkeypatch.delenv("WORKER_HEARTBEAT", raising=False)
    assert not healthy(heartbeat_path())
    path = tmp_path / "progress"
    monkeypatch.setenv("WORKER_HEARTBEAT", str(path))
    assert heartbeat_path() == path
    assert not healthy(path) and not healthy(tmp_path)
    path.touch()
    assert healthy(path)
    for offset in (-100, 100):
        stamp = time.time() + offset
        os.utime(path, (stamp, stamp))
        assert not healthy(path)


@pytest.mark.parametrize("mode", ["idle", "read_only", "error"])
def test_worker_reports_completed_polls_only(tmp_path, monkeypatch, mode):
    path = tmp_path / "progress"
    path.touch()
    monkeypatch.setenv("WORKER_HEARTBEAT", str(path))
    monkeypatch.setenv("READ_ONLY", str(mode == "read_only"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(worker, "Store", lambda url: object())

    def poll(store, settings, *, limit):
        assert not path.exists()
        assert limit == 1
        assert settings.readonly == (mode == "read_only")
        if mode == "error":
            raise RuntimeError("no database")
        return 0

    def stop(delay):
        raise SystemExit(delay)

    monkeypatch.setattr(worker, "process", poll)
    monkeypatch.setattr(worker, "sleep", stop)
    with pytest.raises(SystemExit) as stopped:
        worker.main()
    assert stopped.value.code == (3 if mode == "error" else 0.75)
    assert healthy(path) == (mode != "error")


def test_checkpoint_timeout_releases_each_waiting_snapshot(monkeypatch):
    active = []
    ticks = iter([0, 14.99, 15.1])
    delays = []

    class Busy:
        @contextmanager
        def transaction(self):
            active.append(True)
            try:
                yield
            finally:
                active.pop()

        def execute(self, query):
            assert active and "pg_try_advisory_xact_lock" in query
            return self

        def fetchone(self):
            return (False,)

    @contextmanager
    def connect(*args, **kwargs):
        assert kwargs["autocommit"]
        yield Busy()

    def pause(delay):
        assert not active
        delays.append(delay)

    monkeypatch.setenv("CHECKPOINT_DATABASE_URL", "unused")
    monkeypatch.setattr(psycopg, "connect", connect)
    monkeypatch.setattr(worker, "perf_counter", lambda: next(ticks))
    monkeypatch.setattr(worker, "sleep", pause)
    with pytest.raises(psycopg.errors.LockNotAvailable), worker.checkpoint_lock():
        pytest.fail("must not enter the protected block")
    assert not active and delays == [pytest.approx(0.01)]
