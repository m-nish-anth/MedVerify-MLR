"""An explicitly separate, aggregate-only staff adapter. Never used by claim analysis."""

import os
from datetime import UTC, date, datetime
from threading import Lock
from time import monotonic, sleep

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.settings import PRODUCTS, flag

CAUTION = "Spontaneous reports cannot establish causation, frequency or comparative risk. A report may mention multiple products or reactions, and duplicates occur. Training only. No patient advice or regulatory reporting."
URL = "https://api.fda.gov/drug/event.json"
_cache: dict[tuple, tuple[float, dict]] = {}
_lock = Lock()


class Bucket(BaseModel):
    model_config = ConfigDict(strict=True)
    term: str = Field(min_length=1, max_length=200)
    count: int = Field(ge=1)


class Meta(BaseModel):
    last_updated: date


class Response(BaseModel):
    results: list[Bucket] = Field(min_length=1, max_length=5)
    meta: Meta


def count_events(
    product: str, start: date, end: date, limit: int = 5, *, refresh=False, transport=None
) -> dict:
    if (
        product not in PRODUCTS
        or not (date(2004, 1, 1) <= start <= end <= datetime.now(UTC).date())
        or (end - start).days > 365
        or not 1 <= limit <= 5
    ):
        raise ValueError("Choose a catalog product and a past window of at most 366 days")
    query = f'patient.drug.openfda.brand_name.exact:"{product}" AND receivedate:[{start:%Y%m%d} TO {end:%Y%m%d}]'
    key = ("v1", query, limit)
    with _lock:
        previous = _cache.get(key)
    base = {
        "product": product,
        "filter": query,
        "caution": CAUTION,
        "status": "unavailable",
        "last_success": previous[1]["retrieved"] if previous else None,
    }
    if not flag("ALLOW_NETWORK"):
        return {**base, "detail": "Network access is disabled"}
    if previous and not refresh and monotonic() - previous[0] < 1800:
        return {**previous[1], "cached": True}
    params = {"search": query, "count": "patient.reaction.reactionmeddrapt.exact", "limit": str(limit)}
    headers = {}
    if os.getenv("OPENFDA_KEY"):
        import base64

        headers["Authorization"] = (
            "Basic " + base64.b64encode((os.environ["OPENFDA_KEY"] + ":").encode()).decode()
        )
    with httpx.Client(
        timeout=3, transport=transport, follow_redirects=False, trust_env=False
    ) as client:
        for attempt in range(2):
            try:
                with client.stream("GET", URL, params=params, headers=headers) as r:
                    if r.status_code == 429 or r.status_code >= 500:
                        raise httpx.ReadTimeout("Unavailable")
                    data = bytearray()
                    for part in r.iter_bytes(8192):
                        data.extend(part)
                        if len(data) > 65536:
                            return base
                    if r.status_code == 404:
                        import json

                        problem = json.loads(data).get("error", {})
                        if (
                            problem.get("code") != "NOT_FOUND"
                            or "no matches" not in str(problem.get("message", "")).lower()
                        ):
                            return base
                        payload = {"status": "empty", "results": []}
                    elif r.status_code == 200:
                        counted = Response.model_validate_json(bytes(data))
                        if len(counted.results) > limit:
                            return base
                        payload = {"status": "available", **counted.model_dump(mode="json")}
                    else:
                        return base
                stamp = datetime.now(UTC).isoformat()
                result = {**base, **payload, "retrieved": stamp, "last_success": stamp, "cached": False}
                with _lock:
                    if len(_cache) >= 128:
                        _cache.pop(next(iter(_cache)))
                    _cache[key] = (monotonic(), result)
                return result
            except httpx.TransportError:
                if attempt == 0:
                    sleep(0.15)
            except (ValueError, ValidationError, AttributeError):
                break
    return base
