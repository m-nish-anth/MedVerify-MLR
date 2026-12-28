import json
from pathlib import Path

from app.api import app


def test_openapi_snapshot():
    expected = json.loads(Path("docs/openapi.json").read_text(encoding="utf8"))
    assert app.openapi() == expected
