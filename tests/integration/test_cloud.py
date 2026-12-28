import base64
import json
import uuid

import httpx
import pytest
from fastapi import HTTPException

from app.cloud import Ticket, enqueue, work


def test_task_scope_and_retry(monkeypatch):
    monkeypatch.delenv("K_SERVICE", raising=False)
    with pytest.raises(HTTPException):
        work(Ticket())
    monkeypatch.setenv("WORKER_URL", "https://example.run.app")
    monkeypatch.setenv("TASK_QUEUE", "projects/test/locations/region/queues/jobs")
    monkeypatch.setenv("TASK_IDENTITY", "caller@example.invalid")
    rid = str(uuid.uuid4())

    def handler(req):
        if req.url.host == "metadata.google.internal":
            return httpx.Response(200, json={"access_token": "test"})
        assert req.url.host == "cloudtasks.googleapis.com"
        task = json.loads(req.content)["task"]
        assert task["name"].endswith(rid)
        assert json.loads(base64.b64decode(task["httpRequest"]["body"])) == {"run_id": rid}
        return httpx.Response(409)

    enqueue(rid, transport=httpx.MockTransport(handler))
    monkeypatch.setenv("WORKER_URL", "http://other.invalid")
    with pytest.raises(ValueError):
        enqueue(rid, transport=httpx.MockTransport(handler))
