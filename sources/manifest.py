"""Catalog of pinned, read-only snapshots. No brand search or online fallback at runtime."""

import gzip
import json
import zlib
from functools import lru_cache
from pathlib import Path

from .parse_spl import MAX_XML_BYTES, REQUIRED_SECTIONS, Label, digest, parse_spl

DATA = Path(__file__).with_name("data")
_RECORDS = {item["product"]: item for item in json.loads((DATA / "manifest.json").read_bytes())}
PRODUCTS = tuple(_RECORDS)


def record(product: str) -> dict:
    if product not in _RECORDS:
        raise ValueError("NO_ELIGIBLE_SOURCE")
    return _RECORDS[product].copy()


def raw_xml(product: str) -> bytes:
    item = record(product)
    path = DATA / f"{product}-v{item['version']}.xml.gz"
    try:
        with gzip.open(path, "rb") as archive:
            raw = archive.read(MAX_XML_BYTES + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise ValueError("SOURCE_ARCHIVE_INVALID") from exc
    if len(raw) > MAX_XML_BYTES or digest(raw) != item["raw_hash"]:
        raise ValueError("SOURCE_HASH_MISMATCH")
    return raw


@lru_cache(maxsize=len(PRODUCTS))
def load(product: str) -> Label:
    """Verify bytes and identity once per immutable snapshot in this process."""
    label = parse_spl(raw_xml(product), record(product))
    if not set(REQUIRED_SECTIONS).issubset({b.section for b in label.blocks}):
        raise ValueError("SOURCE_MISSING_SECTION")
    if len(label.by_id) != len(label.blocks) or len({p.ndc for p in label.packs}) != len(label.packs):
        raise ValueError("AMBIGUOUS_SOURCE")
    return label
