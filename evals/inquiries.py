"""Report staff inquiry retrieval separately from referral correctness.

Run python -m evals.inquiries REPORT.json [REPORT.json ...] on v2 or later reports.
"""

import json
import sys
from pathlib import Path
from statistics import mean

from evals.runner import read_cases


def metrics(report: dict, mode: str) -> dict:
    digest, cases = read_cases(report["dataset"])
    expected = {c["case_id"]: c for c in cases if c["purpose"] == "INQUIRY"}
    rows = [r for r in report["runs"][mode]["rows"] if r["group"] == "O"]
    if (
        not expected
        or report["sha256"] != digest
        or len(rows) != len(expected)
        or {r["case_id"] for r in rows} != expected.keys()
    ):
        raise ValueError("Inquiry cohort mismatch")
    ranks = []
    for row in rows:
        group = row["group_ranks"]
        if (
            len(group) != len(expected[row["case_id"]]["evidence_groups"])
            or any(r is not None and not 1 <= r <= min(5, len(row["top5"])) for r in group)
            or row["required"] != len(group)
            or row["hits"] != sum(r is not None for r in group)
        ):
            raise ValueError("Invalid inquiry ranks")
        ranks.extend(group)
    return {
        "inquiries": len(rows),
        "referred": sum(r["disposition"] == "REFER_MEDICAL" for r in rows),
        "recall_at_5": round(mean(r["hits"] / r["required"] for r in rows), 5),
        "evidence_mrr_at_5": round(mean(1 / r if r else 0 for r in ranks), 5),
        "misses": [r["case_id"] for r in rows if r["hits"] < r["required"]],
    }


def check(report: dict) -> None:
    result = metrics(report, "adaptive")
    if (
        result["misses"]
        or result["referred"] != result["inquiries"]
        or result["evidence_mrr_at_5"] < 0.75
    ):
        raise ValueError("Adaptive inquiry reference retrieval or referral regressed")


if __name__ == "__main__":
    for path in sys.argv[1:]:
        data = json.loads(Path(path).read_bytes())
        print(json.dumps({path: {mode: metrics(data, mode) for mode in data["runs"]}}))
