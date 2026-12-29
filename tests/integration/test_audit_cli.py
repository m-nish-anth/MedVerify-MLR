"""A detached export must be replayable off the machine and fail closed on drift."""

import json
import shutil
import sys
from hashlib import sha256

import pytest

from app import cli
from app.operations import stress


@pytest.fixture
def invoke(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + (tmp_path / "demo.db").as_posix())
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SEARCH_BACKEND", "fixture")
    monkeypatch.setenv("EMBEDDED_WORKER", "true")
    monkeypatch.setenv("ALLOW_NETWORK", "false")
    monkeypatch.setenv("MODEL_MODE", "fixture")

    def command(*args, fail=False):
        monkeypatch.setattr(sys, "argv", ["medverify", *map(str, args)])
        if fail:
            with pytest.raises(SystemExit) as error:
                cli.main()
            assert error.value.code == 1
        else:
            cli.main()
        return json.loads(capsys.readouterr().out or "{}")

    return command


def test_cli_rollout_checks(invoke, tmp_path):
    assert not invoke("preflight", fail=True)["ready"]
    invoke("seed")
    assert invoke("preflight")["ready"]
    assert invoke("stress", "--pages", 200)["unchanged"] == 1999
    with pytest.raises(ValueError):
        stress(201)
    result = invoke("evaluate", "--modes", "adaptive", "--output", tmp_path / "report.json")
    assert result["adaptive"]["failures"] == [0, 10]
    assert not invoke("verify-audit", "--stream", "missing", fail=True)["verified"]


def test_offline_bundle_independent_verification(invoke, tmp_path, monkeypatch):
    invoke("seed")
    proof = tmp_path / "export"
    head = tmp_path / "checkpoint.json"
    assert invoke("verify-audit", "--export", head)["verified"]
    assert not invoke("verify-audit", "--export", head, fail=True)["verified"]
    live = invoke("verify-audit", "--bundle", proof, "--compare", head)
    assert live["verified"] and live["head"]["seq"] >= 3
    assert not invoke("verify-audit", "--bundle", proof, fail=True)["verified"]
    monkeypatch.setenv("DATABASE_URL", "not-a-database")
    check = ("verify-audit", "--check-bundle", proof)
    assert invoke(*check, "--compare", head) == live
    copy = shutil.copytree(proof, tmp_path / "modified")
    audit = copy / "audit.json"
    payload = bytearray(audit.read_bytes())
    payload[payload.index(b"A20") + 2] ^= 1
    audit.write_bytes(payload)
    assert not invoke("verify-audit", "--check-bundle", copy, fail=True)["verified"]
    for name in ("manifest.sha256", "audit.csv", "audit.json"):
        file = proof / name
        original = file.read_bytes()
        file.write_bytes(original + b" ")
        assert not invoke(*check, fail=True)["verified"]
        file.write_bytes(original)
    assert not invoke(*check, "--tenant", "stranger", fail=True)["verified"]
    assert not invoke(*check, "--stream", "other", "--compare", head, fail=True)["verified"]
    checkpoint = json.loads(head.read_bytes())
    head.write_text(json.dumps(dict(checkpoint, digest="0" * 64)))
    assert not invoke(*check, "--compare", head, fail=True)["verified"]
    file = proof / "audit.json"
    original = json.loads(file.read_bytes())
    for change in ("gap", "edit", "id", "malformed", "empty"):
        data = json.loads(json.dumps(original))
        items = data["items"]
        if change == "gap":
            del items[1]
        elif change == "edit":
            items[0]["reason"] = "tampered"
        elif change == "id":
            del items[0]["id"]
        elif change == "malformed":
            items[0] = None
        else:
            items.clear()
        file.write_text(json.dumps(data, indent=2), encoding="utf8", newline="\n")
        # Even with a newly computed checksum the contents must pass ledger replay.
        (proof / "manifest.sha256").write_text(
            "".join(
                sha256((proof / n).read_bytes()).hexdigest() + "  " + n + "\n"
                for n in ("audit.json", "audit.csv")
            ),
            encoding="ascii",
            newline="\n",
        )
        assert not invoke(*check, fail=True)["verified"]
