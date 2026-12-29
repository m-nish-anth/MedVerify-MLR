"""Download a verified, scoped decision chain. No free-form notes or draft bodies."""

import csv
import io
import json
import re
import unicodedata
from typing import Literal

from fastapi import Response

from review.service import Fault

COLUMNS = (
    "seq",
    "id",
    "at",
    "action",
    "role",
    "actor",
    "revision",
    "run_id",
    "source_version",
    "generation",
    "source_digest",
    "manifest",
    "policy",
    "prompt",
    "model",
    "outcome",
    "reason",
    "prev",
    "digest",
)


# CSV quoting protects column boundaries. Also force text for spreadsheet
# triggers after compatibility folding, whitespace, quotes or separators.
_FORMULA = re.compile(r'[\s\ufeff",;]*[=+@\-\t\r\n]')


def cell(value):
    if isinstance(value, str) and _FORMULA.match(unicodedata.normalize("NFKC", value)):
        return "'" + value
    return value


def export_chain(chain: dict, fmt: Literal["csv", "json"]):
    if not chain["verified"]:
        raise Fault(409, "Resolve the audit integrity failure before exporting")
    if fmt == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(COLUMNS)
        for row in chain["items"]:
            writer.writerow([cell(row.get(k)) for k in COLUMNS])
        content = output.getvalue()
        mime = "text/csv"
    else:
        content = json.dumps(chain, ensure_ascii=False, indent=2, allow_nan=False)
        mime = "application/json"
    return Response(
        content,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="audit-{chain["head"]["seq"]}.{fmt}"'},
    )
