"""Local, read-only publication gate. See docs/PREPUSH.md for scope and exceptions."""

import argparse
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

LIMIT = 5_000_000
ALLOW = json.loads(Path(__file__).with_name("prepush_allowlist.json").read_bytes())
PROBES = """.env .env.local .data/run.db tmp/check5/demo model.gguf weights.bin model.onnx
weights.safetensors backup.dump backup.sql bundle.tar run.db-wal traces/run.json trace.jsonl""".split()
BLOCK = re.compile(
    r"(?i)(?:^|/)(?:tmp|\.data|\.cache|\.venv|\.aws|\.ssh|traces?|node_modules)(?:/|$)"
    r"|(?:^|/)(?:id_rsa|id_ed25519|\.npmrc|\.netrc|credentials|secrets?\.json|trace[^/]*\.jsonl)$"
    r"|\.env(?:\.|$)|\.(?:db|sqlite\d?|tfstate)(?:[.-]|$)"
    r"|\.(?:sql|dump|bak|tar|tgz|zip|7z|gz|xz|bz2|trace|log|har|pem|key|p12|pfx|tfvars|tfplan|"
    r"gguf|ggml|bin|onnx|pt|pth|pkl|safetensors|exe|dll|so|mp4|pdf|png|woff2)$"
)
SENSITIVE = re.compile(
    rb"(?i)\b[a-z][a-z0-9+.-]*://[^\s/:]+:[^/\s@]+@"
    rb"|(?:[a-z]:[/\\]+users[/\\]|/(?:users|home)/[\w.-]+/)"
    rb"|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    rb"""|\b[\w-]*(?:api[_-]?key|secret|token|password|passwd)['"]?\s*[:=]\s*['"][^'"]+['"]"""
)
CONFIG = re.compile(
    rb"(?i)^\s*(?:export\s+)?[\w-]*(?:api[_-]?key|secret|token|password|passwd)\s*[:=]\s*\S"
)


class Blocked(Exception):
    pass


RAW_PATH = re.compile(rb"(?i)\b[a-z]:[/\\]+[\w .-]{4,}[/\\]|/(?:users|home)/[\w.-]+/")
PRIVATE = re.compile(
    r"(?i)\b[a-z]:[/\\]|/(?:users|home)/|file://|\\\\[\w.-]+\\|[\w.+%-]{1,64}@[\w.-]{1,255}\.[a-z]{2,}"
)


def check_metadata(value: object) -> None:
    if PRIVATE.search(unquote(str(value)).replace("\0", "")):
        raise Blocked("private path or email in media")


def video_metadata(body: bytes) -> None:
    # Restrict reads to the supplied bytes, including for historical versions.
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "pipe",
            "-f",
            "mov",
            "-show_entries",
            "format_tags:stream_tags:chapter_tags",
            "-of",
            "json",
            "pipe:0",
        ],
        input=body,
        capture_output=True,
        timeout=30,
        env={k: v for k, v in os.environ.items() if k.upper() != "FFREPORT"},
    )
    if result.returncode or result.stderr:
        raise Blocked("ffprobe failed")
    tags = json.loads(result.stdout)
    if "format" not in tags or not tags.get("streams"):
        raise Blocked("incomplete video metadata")
    check_metadata(tags)


def pdf_metadata(body: bytes) -> int:
    from pypdf import PdfReader
    from pypdf.generic import StreamObject

    # Parser diagnostics may include excerpts from the document.
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        reader = PdfReader(io.BytesIO(body), strict=True)
        check_metadata(reader.metadata)
        if "/Metadata" in reader.root_object:
            xmp = reader.root_object["/Metadata"]
            if not isinstance(xmp, StreamObject):
                raise Blocked("invalid PDF metadata")
            check_metadata(xmp.get_data())
        check_metadata(reader.get_fields())
        widgets = 0
        for page in reader.pages:
            for annotation in page.annotations or ():
                obj = annotation.get_object()
                if obj.get("/Subtype") == "/Widget":
                    check_metadata(obj)
                    widgets += 1
        return widgets
    finally:
        logging.disable(previous)


@dataclass
class Publication:
    no_video: bool = False
    media: set[str] = field(default_factory=set)
    identities: set[bytes] = field(default_factory=set)
    roles: Counter[bytes] = field(default_factory=Counter)
    widgets: int = 0
    videos: int = 0

    def headers(self, header: bytes) -> None:
        for role, addr in re.findall(rb"(?m)^(author|committer|tagger) [^<\n]*<([^>\n]*)>", header):
            self.roles[role] += 1
            self.identities.add(addr.lower())

    def inspect_file(self, path: str, body: bytes) -> bytes:
        if self.no_video and (
            path.lower().endswith(
                (
                    ".mp4",
                    ".m4v",
                    ".mov",
                    ".webm",
                    ".mkv",
                    ".avi",
                    ".mpeg",
                    ".mpg",
                    ".wmv",
                    ".flv",
                    ".3gp",
                    ".ogv",
                    ".m2ts",
                    ".vob",
                )
            )
            or body[4:8] in (b"ftyp", b"moov", b"mdat")
            or body.startswith((b"\x1aE\xdf\xa3", b"FLV\x01"))
            or (body.startswith(b"RIFF") and body[8:12] == b"AVI ")
        ):
            raise Blocked("video excluded from publication")
        text = inspect(path, body)  # Enforce exact path + SHA before invoking any media parser.
        if path.endswith((".pdf", ".mp4")) and (sha := digest(body)) not in self.media:
            self.media.add(sha)
            if RAW_PATH.search(body.replace(b"\0", b"")):
                raise Blocked("private path in raw media")
            if path.endswith(".pdf"):
                check_metadata(body.replace(b"\0", b"").decode("latin1"))
                self.widgets += pdf_metadata(body)
            else:
                video_metadata(body)
                self.videos += 1
        return text

    def summary(self) -> str:
        review = sum(not addr.endswith(b"@users.noreply.github.com") for addr in self.identities)
        return (
            f"{self.videos} MP4, {len(self.media) - self.videos} PDF, {self.widgets} widgets\n"
            f"Git headers: {self.roles[b'author']} authors, {self.roles[b'committer']} committers, "
            f"{self.roles[b'tagger']} taggers, distinct addresses={len(self.identities)}, "
            f"{review} outside GitHub noreply" + (" (REVIEW before publishing)" if review else "")
        )


def git(*args: str, data: bytes = b"") -> bytes:
    return subprocess.run(
        ["git", "--no-replace-objects", *args],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""},
        input=data,
        capture_output=True,
        check=True,
    ).stdout


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def inspect(path: str, body: bytes) -> bytes:
    """Keep exceptions bound to a specific path and exact bytes."""
    if digest(body) in ALLOW["files"].get(path, []):
        return b""
    if len(body) > LIMIT:
        raise Blocked("oversize file")
    if BLOCK.search(path) and path != ".env.example":
        raise Blocked("restricted path or changed pinned file")
    if b"\0" in body or body.startswith(b"version https://git-lfs.github.com/spec/"):
        raise Blocked("unreviewed binary or LFS pointer")
    body.decode("utf-8")
    config = path.endswith((".example", ".ini", ".toml", ".yaml", ".yml", ".sh", ".cfg", ".txt"))
    lines = body.split(b"\n")
    reviewed = ALLOW["lines"].get(path, [])
    for i, line in enumerate(lines):
        if reviewed and digest(line) in reviewed:
            lines[i] = b""
        elif SENSITIVE.search(line) or (config and CONFIG.search(line)):
            raise Blocked(f"credential or private path at line {i + 1}")
    return b"\n".join(lines)


def batch(ids: set[str], check: bool = False) -> bytes:
    return git(
        "cat-file",
        "--batch-check" if check else "--batch",
        data="".join(f"{x}\n" for x in ids).encode(),
    )


def history() -> tuple[dict[str, set[str]], set[str], int]:
    if git("rev-parse", "--is-shallow-repository").strip() != b"false":
        raise Blocked("shallow repository")
    if git("rev-parse", "--show-prefix").strip():
        raise Blocked("run from repository root")
    probes = b"".join(s.encode() + b"\0" for s in PROBES)
    if git("check-ignore", "--no-index", "-z", "--stdin", data=probes) != probes:
        raise Blocked("missing ignore rule")
    if git("ls-files", "-ci", "--exclude-standard", "-z"):
        raise Blocked("tracked ignored file")
    commits = git("rev-list", "--all", "HEAD").decode().splitlines()
    blobs: dict[str, set[str]] = {}
    # A rev-list listing alone drops additional paths for identical content.
    for commit in [*commits, None]:
        entries = git("ls-tree", "-rz", commit) if commit else git("ls-files", "--stage", "-z")
        for entry in entries.split(b"\0")[:-1]:
            meta, name = entry.split(b"\t", 1)
            mode, kind, value = meta.decode().split()
            if mode not in {"100644", "100755"} or (not commit and value != "0"):
                raise Blocked("unsupported mode or unresolved index")
            blobs.setdefault(value if commit else kind, set()).add(name.decode())
    ids = set(git("rev-list", "--all", "HEAD", "--objects", "--no-object-names").decode().splitlines())
    messages = set()
    for line in batch(ids | blobs.keys(), check=True).decode().splitlines():
        oid, typ, size = line.split()
        if typ in {"commit", "tag"}:
            messages.add(oid)
        elif typ == "blob" and oid not in blobs:
            raise Blocked("unnamed blob")
        if int(size) > LIMIT and (blobs.get(oid) != {"docs/demo.mp4"} or int(size) > 100_000_000):
            raise Blocked(f"oversize object {oid[:12]}")
    return blobs, messages, len(commits)


def scan(executable: str, data: bytes) -> None:
    cli = shutil.which(executable)
    if not cli:
        raise Blocked("Gitleaks required")
    # An empty cwd prevents silent repo-local suppression rules. Never persist a report.
    with tempfile.TemporaryDirectory() as cwd:
        result = subprocess.run(
            [
                str(Path(cli).resolve()),
                "stdin",
                "--redact",
                "--ignore-gitleaks-allow",
                "--exit-code=42",
                "--no-banner",
                "--log-level=error",
                "--report-format=json",
                "--report-path=-",
            ],
            cwd=cwd,
            input=data,
            capture_output=True,
            env={k: v for k, v in os.environ.items() if not k.upper().startswith("GITLEAKS_")},
        )
    if result.returncode == 42:
        raise Blocked("Gitleaks finding")
    if result.returncode or result.stderr or result.stdout.strip() != b"[]":
        raise Blocked("Gitleaks failed")


def audit(executable: str, *, no_video: bool = False) -> str:
    blobs, messages, count = history()
    publication = Publication(no_video=no_video)
    texts: set[bytes] = set()
    raw = batch(set(blobs) | messages)
    offset = 0
    for _ in range(len(blobs) + len(messages)):
        end = raw.index(b"\n", offset)
        oid, kind, length = raw[offset:end].decode().split()
        offset = end + int(length) + 2
        body = raw[end + 1 : offset - 1]
        if kind in {"tag", "commit"}:
            header, _, message = body.partition(b"\n\n")
            publication.headers(header)
            texts.add(inspect("message", message))
        else:
            for path in blobs[oid]:
                try:
                    texts.add(publication.inspect_file(path, body))
                except Blocked as exc:
                    raise Blocked(f"object {oid[:12]} {exc}") from None
    paths = git("ls-files", "--cached", "--others", "--exclude-standard", "-z").split(b"\0")[:-1]
    deleted = set(git("ls-files", "--deleted", "-z").split(b"\0"))
    for name in paths:
        if name in deleted:
            continue
        file = Path(name.decode())
        if any(p.is_symlink() or p.is_junction() for p in (file, *file.parents)):
            raise Blocked("link in worktree")
        if not file.is_file() or file.stat().st_size > (
            100_000_000 if name == b"docs/demo.mp4" else LIMIT
        ):
            raise Blocked("oversize or unsupported worktree file")
        try:
            texts.add(publication.inspect_file(name.decode(), file.read_bytes()))
        except Blocked as exc:
            raise Blocked(f"worktree path digest {digest(name)[:12]} {exc}") from None
    scan(executable, b"\n\n".join(sorted(texts)))
    return (
        f"PASS {count} commits, {len(blobs)} history/index blobs, {len(paths)} worktree entries, "
        f"Gitleaks, {publication.summary()}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gitleaks", default="gitleaks")
    parser.add_argument("--no-video", action="store_true", help="Reject even approved local recordings")
    args = parser.parse_args()
    try:
        print(audit(args.gitleaks, no_video=args.no_video))
    except Blocked as exc:
        raise SystemExit(f"BLOCKED {exc}") from None
    except Exception as exc:
        raise SystemExit(f"INCOMPLETE {type(exc).__name__}") from None
