"""Explicit online verification only. A changed snapshot never auto-activates."""

from datetime import UTC, datetime

import httpx

from .manifest import PRODUCTS, record
from .parse_spl import MAX_XML_BYTES, digest, parse_spl


def verify_remote(client: httpx.Client, product: str) -> str:
    info = record(product)

    def read(suffix: str) -> bytes:
        url = "https://dailymed.nlm.nih.gov/dailymed/services/v2/spls" + suffix
        with client.stream("GET", url, timeout=15, follow_redirects=False) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes(chunk_size=65536):
                data.extend(chunk)
                if len(data) > MAX_XML_BYTES:
                    raise ValueError("SOURCE_TOO_LARGE")
            return bytes(data)

    import json

    series = info["setid"]
    discovery = json.loads(read(f".json?drug_name={product}&name_type=brand"))["data"]
    history = json.loads(read(f"/{series}/history.json"))["data"]
    date = datetime.fromisoformat(info["published_date"]).strftime("%b %d, %Y")
    identity = dict(setid=series, title=info["title"])
    current = dict(spl_version=info["version"], published_date=date)
    if (
        identity | current not in discovery
        or history["spl"] != identity
        or current not in history["history"]
    ):
        raise ValueError("CATALOG_MISMATCH")
    raw = read(f"/{series}.xml")
    if digest(raw) != info["raw_hash"]:
        raise ValueError("QUARANTINED_SOURCE_CHANGE")
    return parse_spl(raw, info).manifest_hash


if __name__ == "__main__":
    with httpx.Client() as client:
        for product in PRODUCTS:
            print(product, verify_remote(client, product), datetime.now(UTC).isoformat())
