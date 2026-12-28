"""Pure body-integrity checks independent of the pharmaceutical evidence adapter."""

import re
from copy import deepcopy

from .db import body_hash, digest, require


def validate_text(text):
    require(
        isinstance(text, str)
        and text.strip()
        and len(text) <= 4000
        and not re.search(r"[<>\x00-\x08\x0b\x0c\x0e-\x1f]", text),
        422,
        "Enter plain text",
    )


def normalize(blocks: list[dict]):
    require(isinstance(blocks, list) and 0 < len(blocks) <= 2000)
    ids = [row["id"] for row in blocks]
    require(len(set(ids)) == len(ids), 422, "Duplicate block identifier")
    result = []
    for item in blocks:
        key = item["id"]
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key))
        validate_text(item["text"])
        refs = item.get("depends_on", [])
        require(
            isinstance(refs, list) and len(set(refs)) == len(refs) and key not in refs,
            422,
            "Invalid dependency",
        )
        require(item.get("style", "body") in {"heading", "body", "note"})
        result.append(
            {
                "id": key,
                "text": item["text"],
                "hash": body_hash(item["text"]),
                "depends_on": refs,
                "style": item.get("style", "body"),
            }
        )
    return result


def validate_manifest(blocks):
    require(normalize(blocks) == blocks, 409, "Stored body integrity failure")


def impact(blocks, target):
    ids = {b["id"] for b in blocks}
    require(target in ids)
    incomplete = any(set(b["depends_on"]) - ids for b in blocks)
    affected = {target}
    if incomplete:
        affected = ids
    else:
        while True:
            count = len(affected)
            affected.update(b["id"] for b in blocks if affected.intersection(b["depends_on"]))
            if len(affected) == count:
                break
    return [b["id"] for b in blocks if b["id"] != target and b["id"] in affected], incomplete


def etag(document_id: str, revision: int, blocks: list[dict]):
    return '"' + digest([document_id, revision, blocks]) + '"'


def replace(blocks: list[dict], target: str, old_hash: str, new_text: str):
    validate_manifest(blocks)
    validate_text(new_text)
    revised = deepcopy(blocks)
    for block in revised:
        if block["id"] == target:
            require(block["hash"] == old_hash, 412, "The old body has changed")
            require(block["text"] != new_text, 422, "Enter a changed paragraph")
            block.update(text=new_text, hash=body_hash(new_text))
    changed = [b["id"] for a, b in zip(blocks, revised, strict=True) if a != b]
    require(changed == [target], 422, "Exactly one changed body is required")
    return revised
