"""One explicit public aggregate query. No user text or API key is used."""

import argparse
import json
import os
from datetime import date
from pathlib import Path
from unittest.mock import patch

from sources.event_counts import count_events


def smoke():
    with patch.dict(os.environ, {"ALLOW_NETWORK": "true", "OPENFDA_KEY": ""}):
        data = count_events("LIPITOR", date(2024, 1, 1), date(2024, 3, 31), refresh=True)
    if data["status"] != "available":
        raise RuntimeError("Public aggregate service unavailable or query empty")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = smoke()
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8", newline="\n")
    print("Term buckets", len(report["results"]), "data update", report["meta"]["last_updated"])
