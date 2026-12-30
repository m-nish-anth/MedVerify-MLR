"""HTTP entry point. The browser and API exercise the same authenticated commands."""

import os
import uuid
from contextlib import asynccontextmanager
from datetime import date
from time import monotonic
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import contracts as c
from app import insights
from app.audit_export import export_chain
from app.auth import Sessions
from app.seed import bootstrap
from app.settings import PRODUCTS, QUESTIONS, ROLES, ROOT, Settings
from app.worker import process
from engine.telemetry import span
from review.service import Actor, Fault, Store
from sources.event_counts import count_events
from sources.manifest import load

templates = Jinja2Templates(directory=ROOT / "templates")
MAX_BODY = 196608


def create_app(config: Settings | None = None, db=None, seed=False):
    settings = config or Settings()
    store = db or Store(settings.url)
    auth = Sessions(settings)

    @asynccontextmanager
    async def lifespan(app):
        if seed:
            bootstrap(store, settings)
        yield
        store.engine.dispose()

    app = FastAPI(
        title="MedVerify MLR",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.local else None,
        swagger_ui_oauth2_redirect_url="/docs/oauth2-redirect" if settings.local else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.local else None,
    )
    app.state.store = store
    hosts = (
        ["localhost", "127.0.0.1", "testserver", "[::1]"] if settings.local else [settings.public_host]
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    async def dispatch(request: Request, call_next):
        if request.method not in {"GET", "HEAD"}:
            # Private sessions use Secure cookies, including behind TLS termination.
            scheme = request.scope["scheme"] if settings.local else "https"
            origins = request.headers.getlist("origin")
            if origins and origins != [f"{scheme}://{request.headers.get('host')}"]:
                return JSONResponse({"detail": "Origin denied"}, 403)
            total = 0
            async for part in request.stream():
                total += len(part)
                if total > MAX_BODY:
                    return JSONResponse({"detail": "Body too large"}, 413)
                if not hasattr(request, "_body"):
                    request._body = b""
                request._body += part
        return await call_next(request)

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        trace = uuid.uuid4().hex
        request.state.request_id = trace
        start = monotonic()
        try:
            resp = await dispatch(request, call_next)
        except Exception as exc:
            import logging

            logging.getLogger(__name__).error("request=%s error=%s", trace, type(exc).__name__)
            resp = JSONResponse({"detail": "Service unavailable", "trace_id": trace}, 503)
        resp.headers.update(
            {
                "X-Request-ID": trace,
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
                "Server-Timing": f"api;dur={(monotonic() - start) * 1000:.1f}",
            }
        )
        # Only the loopback Swagger UI needs its inline and CDN resources.
        if not (settings.local and request.url.path == app.docs_url and resp.status_code == 200):
            resp.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
            )
        return resp

    @app.exception_handler(Fault)
    async def on_error(request, exc):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse(
            {"detail": "Invalid request. Check the required fields and allowed values."}, 422
        )

    @app.get("/health/live")
    def live():
        return {"alive": True}

    @app.get("/health/ready")
    def ready(response: Response):
        from app.operations import preflight

        checks = preflight(store, settings)
        if not checks["ready"]:
            response.status_code = 503
        return checks

    @app.get("/v1/session")
    def login(request: Request, response: Response):
        try:
            s = auth.get(request)
        except Fault:
            s = auth.login(request, response)
        return {"role": s.actor.role, "csrf": s.csrf, "local": settings.local}

    def actor(request: Request):
        return auth.get(request).actor

    def command(
        request: Request,
        key: str = Header(
            alias="Idempotency-Key", min_length=1, max_length=120, pattern=r"^[a-zA-Z0-9._:-]+$"
        ),
    ):
        with span("session.authorize", request_id=request.state.request_id):
            session = auth.get(request, True)
        if settings.readonly:
            raise Fault(503, "Read-only maintenance window")
        return session.actor, key, request.headers.get("if-match")

    @app.post("/v1/session/role", include_in_schema=False)
    def switch(body: c.Role, request: Request, response: Response, cmd=Depends(command)):
        if not settings.local:
            raise Fault(404, "Unavailable")
        s = auth.issue(request, response, Actor(cmd[0].tenant, body.role, body.role))
        return {"role": s.actor.role, "csrf": s.csrf}

    @app.post("/v1/session/reset", include_in_schema=False)
    def reset(request: Request, response: Response, cmd=Depends(command)):
        if not (settings.local and settings.embedded and settings.url.startswith("sqlite")):
            raise Fault(404, "Unavailable")
        tenant = "lab" + uuid.uuid4().hex
        bootstrap(store, settings, tenant)
        s = auth.issue(request, response, Actor(tenant, "author", "author"))
        return {"role": "author", "csrf": s.csrf}

    def getter(resource):
        def get(response: Response, id: str = "", user=Depends(actor)):
            result = store.read(user, resource, id)
            if "etag" in result:
                response.headers["ETag"] = result["etag"]
            return result

        get.__name__ = "read_" + resource
        return get

    for resource, path in {
        "documents": "documents",
        "document": "documents/{id}",
        "run": "runs/{id}",
        "runs": "runs",
        "evidence": "evidence/{id}",
        "review": "reviews/{id}",
        "queue": "reviews",
        "history": "history/{id}",
        "sources": "sources",
        "safety": "safety",
    }.items():
        app.add_api_route("/v1/" + path, getter(resource), methods=["GET"])

    def mutate(cmd, action, data, ident="", response=None, tasks=None):
        user, key, etag = cmd
        with span("command." + action) as tags:
            result = store.mutate(user, action, ident, data, key, etag)
            tags.update(run_id=result.get("run_id"), request_id=result.get("trace_id"))
        if response is not None and result.get("etag"):
            response.headers["ETag"] = result["etag"]
        if tasks is not None and settings.embedded:
            tasks.add_task(process, store, settings, user.tenant)
        elif (
            tasks is not None
            and not settings.local
            and os.getenv("TASK_QUEUE")
            and os.getenv("ALLOW_NETWORK") == "true"
        ):
            from app.cloud import enqueue as send_task

            ids = [result.get("run_id"), *result.get("recheck_run_ids", [])]
            for rid in set(ids) - {None}:
                try:
                    send_task(str(rid))
                except Exception:
                    # A periodic private sweep recovers outstanding jobs and durable review resumes.
                    import logging

                    logging.getLogger(__name__).warning("Task dispatch deferred for %s", rid)
        return result

    def check(texts):
        from engine.pipeline import screen

        states = {screen(t) for t in texts}
        if "REJECT" in states:
            raise Fault(422, "Only synthetic, de-identified training text is permitted")
        return "RESTRICTED" in states

    @app.post("/v1/documents", status_code=201)
    def document(body: c.Document, response: Response, cmd=Depends(command)):
        if check([b.text for b in body.blocks]):
            # Store only an opaque case reference. No text or draft reaches ordinary storage.
            ref = uuid.uuid5(uuid.NAMESPACE_URL, "/".join([cmd[0].tenant, cmd[0].user, cmd[1]])).hex
            receipt = mutate(cmd, "restricted", {"reference": ref})
            return {"restricted": True, "reference": receipt["reference"]}
        return mutate(
            cmd,
            "document",
            body.model_dump(exclude={"synthetic"}, exclude_none=True),
            response=response,
        )

    @app.post("/v1/runs", status_code=202)
    def enqueue(body: c.Run, tasks: BackgroundTasks, cmd=Depends(command)):
        return mutate(cmd, "run", body.model_dump(), tasks=tasks)

    @app.post("/v1/reviews/{id}/claim")
    def claim(id: str, response: Response, cmd=Depends(command)):
        return mutate(cmd, "claim", {}, id, response)

    @app.post("/v1/reviews/{id}/decision")
    def decision(
        id: str, body: c.Decision, tasks: BackgroundTasks, response: Response, cmd=Depends(command)
    ):
        if check([body.reason]):
            raise Fault(422, "Sensitive commentary is prohibited")
        return mutate(cmd, "decision", body.model_dump(), id, response, tasks)

    @app.post("/v1/patches", status_code=201)
    def patch(body: c.Patch, response: Response, cmd=Depends(command)):
        if body.new_text and check([body.new_text]):
            raise Fault(422, "Use the restricted intake for simulated incidents")
        return mutate(cmd, "patch", body.model_dump(exclude_none=True), response=response)

    @app.post("/v1/patches/{id}/apply")
    def apply(id: str, body: c.Apply, tasks: BackgroundTasks, response: Response, cmd=Depends(command)):
        return mutate(cmd, "apply", body.model_dump(), id, response, tasks)

    @app.post("/v1/sources/refresh")
    def refresh(body: c.Refresh, cmd=Depends(command)):
        if check([body.reason]):
            raise Fault(422, "Sensitive commentary is prohibited")
        return mutate(cmd, "refresh", body.model_dump())

    @app.get("/v1/events")
    def events(
        product: c.Brand,
        start: date,
        end: date,
        limit: int = Query(default=5, ge=1, le=5),
        refresh: bool = False,
        user=Depends(actor),
    ):
        if not settings.events or user.role != "medical":
            raise Fault(403, "Staff access required")
        try:
            return count_events(product, start, end, limit, refresh=refresh)
        except ValueError as exc:
            raise Fault(422, str(exc)) from exc

    @app.get("/v1/history/{id}/export")
    def audit_download(id: str, format: Literal["json", "csv"] = "json", user=Depends(actor)):
        return export_chain(store.read(user, "history", id), format)

    @app.get("/v1/metrics")
    def metrics(user=Depends(actor)):
        return insights.operational(store, user)

    @app.get("/v1/export/{id}")
    def export(
        id: str, revision: int, format: str = Query(pattern="^(docx|pdf)$"), user=Depends(actor)
    ):
        if not settings.exports:
            raise Fault(404, "Export disabled")
        from app.export import render

        asset = store.read(user, "document", f"{id}@{revision}")
        data, mime = render(asset, format)
        return Response(
            data,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="training-r{revision}.{format}"'},
        )

    @app.get("/", include_in_schema=False)
    def index(
        request: Request,
        view: str = "workbench",
        run: str = "",
        doc: str = "A20",
        block: str = "",
        revision: int | None = None,
    ):
        provisional = Response()
        try:
            s = auth.get(request)
        except Fault:
            if not settings.local:
                return templates.TemplateResponse(request=request, name="signin.html", context={})
            s = auth.login(request, provisional)
        user = s.actor

        def read(name, key=""):
            return store.read(user, name, key)

        ctx: dict = {
            "session": s,
            "role": user.role,
            "settings": settings,
            "roles": ROLES,
            "questions": QUESTIONS,
            "products": PRODUCTS,
            "view": view,
        }
        if user.role == "safety":
            if view == "performance":
                raise Fault(403, "Unavailable")
            ctx.update(view="safety", cases=read("safety")["items"])
        else:
            catalog = read("sources")["items"]
            ctx["catalog"] = catalog
            if view == "queue" or (
                view == "workbench" and not run and user.role == "medical" and doc == "A20"
            ):
                ctx.update(view="queue", queue=read("queue")["items"])
            elif view == "history":
                ctx.update(
                    history=read("history", doc),
                    asset=read("document", doc),
                    documents=read("documents")["items"],
                )
            elif view == "performance":
                cohort = request.query_params.get("cohort", "locked")
                if cohort not in {"challenge", "locked"}:
                    raise Fault(422, "Invalid cohort")
                ctx.update(
                    operations=insights.operational(store, user),
                    report=insights.benchmarks(),
                    cohort=cohort,
                )
            elif view == "library":
                pass
            elif view == "events" and user.role == "medical" and settings.events:
                pass
            elif view == "workbench":
                current = read("run", run) if run else None
                if current:
                    doc = current["document_id"]
                    revision = current["revision"]
                asset = read("document", doc + (f"@{revision}" if revision else ""))
                focus = block or (
                    current["blocks"][0]
                    if current
                    else ("p07" if doc == "A20" else asset["blocks"][0]["id"])
                )
                target = next((b for b in asset["blocks"] if b["id"] == focus), None)
                if not target:
                    raise Fault(404, "Block not found")
                if not current:
                    current = next(
                        (
                            r
                            for r in read("runs", doc)["items"]
                            if r["revision"] == asset["revision"] and focus in r["blocks"]
                        ),
                        None,
                    )
                snapshot = next(
                    (source for source in catalog if source["product"] == asset["product"]), None
                )
                if current and current.get("source"):
                    snapshot = current["source"]
                ctx.update(
                    asset=asset,
                    target=target,
                    current=current,
                    snapshot=snapshot,
                    documents=read("documents")["items"],
                )
                if current and current.get("evidence"):
                    label = load(asset["product"])
                    ids = {e["block_id"] for e in current["evidence"]}
                    ctx["pairs"] = sorted(
                        [p for p in label.packs if p.block_id in ids],
                        key=lambda p: p.ndc not in target["text"],
                    )
            else:
                return RedirectResponse("/")
        page = templates.TemplateResponse(request=request, name="index.html", context=ctx)
        if "set-cookie" in provisional.headers:
            page.headers.append("Set-Cookie", provisional.headers["set-cookie"])
        return page

    return app


app = create_app()
