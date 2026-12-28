"""Opaque sessions held server-side. Only the loopback demo supports persona switching."""

import json
import os
from dataclasses import dataclass
from secrets import compare_digest, token_urlsafe
from threading import Lock
from time import monotonic

from fastapi import Request

from app.settings import ROLES
from review.service import Actor, Fault


@dataclass(frozen=True)
class Session:
    actor: Actor
    csrf: str
    expires: float


class Sessions:
    def __init__(self, settings):
        self.local = settings.local
        self.entries: dict[str, Session] = {}
        self.lock = Lock()
        self.tokens = {} if self.local else json.loads(os.getenv("ACCESS_TOKENS", "{}"))

    def issue(self, request: Request, response, actor: Actor):
        sid = token_urlsafe(32)
        session = Session(actor, token_urlsafe(32), monotonic() + 3600)
        with self.lock:
            self.entries = {k: v for k, v in self.entries.items() if v.expires > monotonic()}
            self.entries.pop(request.cookies.get("mv", ""), None)
            if len(self.entries) >= 1024:
                raise Fault(503, "Session capacity reached")
            self.entries[sid] = session
        response.set_cookie(
            "mv", sid, secure=not self.local, httponly=True, samesite="strict", max_age=3600
        )
        return session

    def login(self, request, response):
        actor: Actor | None
        if self.local:
            if request.client is None or request.client.host not in {"127.0.0.1", "::1", "testclient"}:
                # In Compose the published loopback port reaches the container over a Docker bridge.
                if os.getenv("LOOPBACK_PUBLISHED") != "true":
                    raise Fault(403, "Loopback only")
            actor = Actor("demo", "author", "author")
        else:
            bearer = request.headers.get("authorization", "")
            actor = None
            for user, identity in self.tokens.items():
                key = identity["token"]
                if (
                    len(key) >= 32
                    and identity["role"] in ROLES
                    and compare_digest(bearer.encode(), f"Bearer {key}".encode())
                ):
                    actor = Actor("demo", user, identity["role"])
            if actor is None:
                raise Fault(401, "Sign in with a provisioned access token")
        if actor is None:
            raise Fault(401, "No provisioned identity")
        return self.issue(request, response, actor)

    def get(self, request: Request, mutating=False):
        session = self.entries.get(request.cookies.get("mv", ""))
        if not session or session.expires <= monotonic():
            raise Fault(401, "Sign in again")
        if mutating and not compare_digest(
            session.csrf.encode(), request.headers.get("x-csrf-token", "").encode()
        ):
            raise Fault(403, "Invalid session token")
        return session
