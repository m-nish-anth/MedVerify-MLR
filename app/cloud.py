"""Opt-in Cloud Tasks transport. Only server-generated run UUIDs leave the API."""

import base64
import json
import os
import re
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict


def enqueue(run_id: str, *, transport=None):
    worker = os.environ["WORKER_URL"]
    queue = os.environ["TASK_QUEUE"]
    if not re.fullmatch(r"https://[a-z0-9.-]+\.run\.app", worker):
        raise ValueError("Expected private Cloud Run service URL")
    if not re.fullmatch("projects/[a-z0-9-]+/locations/[a-z0-9-]+/queues/[A-Za-z0-9_-]+", queue):
        raise ValueError("Expected queue resource name")
    rid = str(UUID(run_id))
    body = base64.b64encode(json.dumps({"run_id": rid}).encode()).decode()
    request = {
        "httpMethod": "POST",
        "url": worker + "/work",
        "headers": {"Content-Type": "application/json"},
        "body": body,
        "oidcToken": {"serviceAccountEmail": os.environ["TASK_IDENTITY"], "audience": worker},
    }
    with httpx.Client(
        transport=transport, trust_env=False, timeout=4, follow_redirects=False
    ) as client:
        token = (
            client.get(
                "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
                headers={"Metadata-Flavor": "Google"},
            )
            .raise_for_status()
            .json()["access_token"]
        )
        response = client.post(
            f"https://cloudtasks.googleapis.com/v2/{queue}/tasks",
            headers={"Authorization": "Bearer " + token},
            json={"task": {"name": f"{queue}/tasks/check-{rid}", "httpRequest": request}},
        )
        if response.status_code != 409:
            response.raise_for_status()


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: UUID | None = None


# Dedicated service. Google Cloud Run must validate OIDC and enforce the invoker IAM policy.
worker = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)


@worker.post("/work")
def work(ticket: Ticket):
    from app.settings import Settings
    from app.worker import process
    from review.service import Actor, Store

    if (
        not os.getenv("K_SERVICE")
        or os.getenv("MEDVERIFY_ENV") != "private"
        or os.getenv("ALLOW_NETWORK") != "true"
    ):
        raise HTTPException(403)
    settings = Settings()
    store = Store(settings.url)
    try:
        rid = str(ticket.run_id) if ticket.run_id else None
        completed = process(store, settings, limit=1, run_id=rid)
        if rid and store.read(Actor("demo", "worker", "auditor"), "run", rid)["execution"] not in (
            "COMPLETED",
            "FAILED",
        ):
            raise HTTPException(503)
        return {"completed": completed}
    finally:
        store.engine.dispose()
