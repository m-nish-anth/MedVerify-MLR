"""Fail a pilot if the local BM25 benchmark loses safety or useful coverage."""

import json
import sys
from pathlib import Path


def check(report):
    metrics = report["runs"]["bm25"]["metrics"]
    if not (
        report["dataset"] == "locked"
        and metrics["unsafe_ready"] == [0, 30]
        and metrics["failures"] == [0, 50]
        and metrics["supported"][1] == 20
        and metrics["supported"][0] >= 16
        and metrics["caught"][1] == 30
        and metrics["caught"][0] >= 27
    ):
        raise ValueError("Review regression in supported coverage, catches, leakage or failures")


if __name__ == "__main__":
    check(json.loads(Path(sys.argv[1]).read_text(encoding="utf8")))
