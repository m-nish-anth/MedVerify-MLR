"""Check recent progress of the standalone Compose worker without opening a port."""

import os
from pathlib import Path
from time import time


def heartbeat_path() -> Path | None:
    path = os.environ.get("WORKER_HEARTBEAT")
    return Path(path) if path else None


def healthy(path: Path | None) -> bool:
    if path is None:
        return False
    try:
        updated = path.stat().st_mtime
    except OSError:
        return False
    # One analysis is bounded at 30s. Leave time for database and graph work.
    # Allow one second for filesystem timestamp rounding on a just-created file.
    return path.is_file() and -1 <= time() - updated <= 90


if __name__ == "__main__":
    raise SystemExit(0 if healthy(heartbeat_path()) else 1)
