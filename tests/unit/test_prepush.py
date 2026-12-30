import io
import subprocess
from pathlib import Path

import pytest
from pypdf import PdfWriter
from reportlab.pdfgen.canvas import Canvas

from tools import prepush


def test_video_exclusion_precedes_local_exceptions(monkeypatch):
    publication = prepush.Publication(no_video=True)
    for path, data in (
        ("docs/demo.mp4", b"approved"),
        ("demo.MOV", b"approved"),
        ("movie.txt", b"1234ftyp"),
        ("movie.txt", b"\x1aE\xdf\xa3"),
        ("movie.txt", b"RIFF1234AVI "),
    ):
        monkeypatch.setitem(prepush.ALLOW["files"], path, [prepush.digest(data)])
        with pytest.raises(prepush.Blocked, match="video excluded"):
            publication.inspect_file(path, data)
    assert publication.inspect_file("README.md", b"Text about demo.mp4")


def test_publication_redacts_video_and_scanner_output(monkeypatch):
    def probe(*args, **kwargs):
        tags = b'{"format":{},"streams":[{"tags":{"title":"canary@example.invalid"}}]}'
        return subprocess.CompletedProcess([], 0, tags, b"")

    monkeypatch.setattr(prepush.subprocess, "run", probe)
    monkeypatch.setattr(prepush.shutil, "which", lambda name: name)
    for operation in (lambda: prepush.video_metadata(b""), lambda: prepush.scan("scanner", b"")):
        with pytest.raises(prepush.Blocked) as exc:
            operation()
        assert "canary" not in str(exc.value)


def test_publication_checks_pdf_metadata_and_widgets():
    writer = PdfWriter()
    writer.add_metadata({"/Author": "canary@example.invalid"})
    stream = io.BytesIO()
    writer.write(stream)
    with pytest.raises(prepush.Blocked, match="email"):
        prepush.pdf_metadata(stream.getvalue())

    stream = io.BytesIO()
    pdf = Canvas(stream)
    pdf.acroForm.textfield(name="sample", value="D:/Research/canary")
    pdf.showPage()
    pdf.save()
    with pytest.raises(prepush.Blocked, match="private"):
        prepush.pdf_metadata(stream.getvalue())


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
    git("tag", "-a", "fixture", "-m", "sample")
    report = prepush.audit("")
    assert report.startswith("PASS")
    assert "1 taggers, distinct addresses=1, 1 outside GitHub noreply" in report
    assert "test@example.invalid" not in report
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
