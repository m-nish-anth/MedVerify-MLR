from pathlib import Path

import pytest

from tools import prepush


def test_gate_denies_artifacts_and_credentials_without_echoing_them():
    for path in (
        "tmp/a",
        ".data/a",
        ".env",
        "a.DB-wal",
        "run.dump",
        "a.onnx",
        "traces/a",
        "schema.sql",
    ):
        with pytest.raises(prepush.Blocked):
            prepush.inspect(path, b"")
    for data in (
        b"a" * (prepush.LIMIT + 1),
        b"sqlite\0",
        b"postgres" + b"://a:canary@localhost",
        b"C:/Use" + b"rs/canary/private",
        b"API_" + b"KEY=canary",
    ):
        with pytest.raises(prepush.Blocked) as error:
            prepush.inspect("a.ini", data)
        assert "canary" not in str(error.value)
    with pytest.raises(prepush.Blocked, match="required"):
        prepush.scan("absent-scanner-for-tests", b"")


def test_media_exception_requires_both_name_and_digest(monkeypatch):
    monkeypatch.setitem(prepush.ALLOW["files"], "docs/demo.mp4", [prepush.digest(b"ok")])
    assert not prepush.inspect("docs/demo.mp4", b"ok")
    with pytest.raises(prepush.Blocked):
        prepush.inspect("docs/demo.mp4", b"new")
    with pytest.raises(prepush.Blocked):
        prepush.inspect("other.mp4", b"ok")


def test_gate_checks_index_worktree_and_other_refs(tmp_path, monkeypatch):
    rules = Path(".gitignore").read_bytes()
    monkeypatch.chdir(tmp_path)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(key, raising=False)
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.invalid")
    monkeypatch.setattr(prepush, "scan", lambda *args: None)
    git = prepush.git
    git("init", "-q")
    Path(".gitignore").write_bytes(rules)
    safe = Path("sample")
    safe.write_bytes(b"ok")
    git("add", ".")

    def fixture_ref(ref):
        tree = git("write-tree").strip().decode()
        oid = git("commit-tree", tree, "-m", "fixture").strip().decode()
        git("update-ref", ref, oid)

    fixture_ref("HEAD")
    Path(".env").write_bytes(b"\0")
    assert prepush.audit("").startswith("PASS")
    safe.write_bytes(b"\0")
    git("add", "sample")
    safe.write_bytes(b"ok")
    with pytest.raises(prepush.Blocked, match="binary"):
        prepush.audit("")
    git("add", "sample")
    extra = Path("other.ggml")
    extra.write_bytes(b"ok")
    with pytest.raises(prepush.Blocked, match="worktree"):
        prepush.audit("")
    git("add", "other.ggml")
    fixture_ref("refs/heads/other")
    git("rm", "other.ggml", "-f")
    with pytest.raises(prepush.Blocked, match="restricted"):
        prepush.audit("")
