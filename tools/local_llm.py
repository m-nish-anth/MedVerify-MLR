"""Explicitly fetch verified assets or run the offline loopback llama.cpp server."""

import argparse
import hashlib
import shutil
import subprocess
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1] / ".cache/local-llm"
REPO = "Qwen/Qwen2.5-1.5B-Instruct-GGUF"
REV = "91cad51170dc346986eccefdc2dd33a9da36ead9"
GGUF = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
SHA = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
BUILD = "b13774"
ARCHIVE = f"llama-{BUILD}-bin-win-vulkan-x64.zip"
ARCHIVE_SHA = "0c2e37166d739db7231e2c610e7450e7325f08d4c22a766fc36d9194f467776a"
ALIAS = "medverify-local"
BASE = "http://127.0.0.1:18081/v1"
JUDGE_REPO = "Qwen/Qwen2.5-3B-Instruct-GGUF"
JUDGE_REV = "7dabda4d13d513e3e842b20f0d435c732f172cbe"
JUDGE_GGUF = "qwen2.5-3b-instruct-q4_k_m.gguf"
JUDGE_SHA = "626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d"
ENV = {
    "MODEL_MODE": "local",
    "MODEL_ID": ALIAS,
    "MODEL_REV": SHA,
    "MODEL_URL": BASE + "/chat/completions",
    "MODEL_API_KEY": "",
    "ALLOW_NETWORK": "false",
}


def verify(path: Path, sha: str) -> None:
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha:
            raise ValueError(f"SHA-256 mismatch for {path.name}")


def _fetch(url: str, name: str, sha: str) -> None:
    target = ROOT / name
    if target.exists():
        verify(target, sha)
        return
    partial = target.with_suffix(".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=120, trust_env=False) as r:
        r.raise_for_status()
        with partial.open("wb") as out:
            for chunk in r.iter_bytes():
                out.write(chunk)
    verify(partial, sha)
    partial.replace(target)


def fetch(judge: bool = False) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    repo, rev, file, checksum = (
        (JUDGE_REPO, JUDGE_REV, JUDGE_GGUF, JUDGE_SHA) if judge else (REPO, REV, GGUF, SHA)
    )
    _fetch(f"https://huggingface.co/{repo}/resolve/{rev}/{file}", file, checksum)
    _fetch(
        f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/{ARCHIVE}",
        ARCHIVE,
        ARCHIVE_SHA,
    )


def serve(judge: bool = False) -> None:
    file, checksum = (JUDGE_GGUF, JUDGE_SHA) if judge else (GGUF, SHA)
    verify(ROOT / file, checksum)
    verify(ROOT / ARCHIVE, ARCHIVE_SHA)
    # Only unpack runtime files from the checked archive, including the Vulkan backend.
    folder = ROOT / (BUILD + "-judge" if judge else BUILD)
    folder.mkdir(exist_ok=True)
    with zipfile.ZipFile(ROOT / ARCHIVE) as z:
        for name in z.namelist():
            if name == "llama-server.exe" or name.endswith(".dll"):
                with z.open(name) as src, (folder / Path(name).name).open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    subprocess.run(
        [
            str(folder / "llama-server.exe"),
            "-m",
            str(ROOT / file),
            "--offline",
            "--no-ui",
            "--no-agent",
            "--host",
            "127.0.0.1",
            "--port",
            "18082" if judge else "18081",
            "-a",
            "medverify-judge" if judge else ALIAS,
            "-ngl",
            "99",
            "-c",
            "8192",
            "-np",
            "1",
            "--no-cache-prompt",
            "--cache-ram",
            "0",
            "--log-disable",
        ],
        check=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["fetch", "serve"])
    parser.add_argument("--judge", action="store_true")
    args = parser.parse_args()
    if args.action == "fetch":
        fetch(args.judge)
    else:
        serve(args.judge)
