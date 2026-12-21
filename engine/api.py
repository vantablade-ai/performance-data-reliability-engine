import os
import sqlite3
from functools import lru_cache
from typing import Annotated

from fastapi import FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from engine.models import (
    Athlete,
    AuditEntry,
    CurrentRecord,
    DeliveryEvent,
    Error,
    MeasurementView,
    Outcome,
    RevisionEntry,
    Summary,
    TrainingSession,
)
from engine.repository import Repository
from engine.services.analytics import Analytics
from engine.services.ingestion import Ingestion

ID = Annotated[str, Path(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")]


class BodyLimit:
    """Bound actual received bytes, including requests without Content-Length."""

    def __init__(self, app, limit=40000):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self.limit:
                response = JSONResponse(
                    status_code=413,
                    content={"code": "body_too_large", "message": "Maximum body: 40000 bytes"},
                )
                return await response(scope, receive, send)
            if not message.get("more_body", False):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def create_app(path=None):
    app = FastAPI(
        title="Performance Data Reliability System",
        version="0.1.0",
        description="Synthetic athlete data implementation. Tenant namespacing is not authentication.",
        responses={
            400: {"model": Error},
            404: {"model": Error},
            409: {"model": Error},
            413: {"model": Error},
            422: {"model": Error},
            503: {"model": Error},
        },
    )

    # Repository initialization is lazy: importing the module creates no database.
    @lru_cache(maxsize=1)
    def repository():
        return Repository(path or os.getenv("DATABASE_PATH", "performance.db"))

    app.add_middleware(BodyLimit)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc):
        return JSONResponse(
            status_code=422,
            content={"code": "invalid_request", "message": "Request does not match the schema"},
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc):
        return JSONResponse(
            status_code=exc.status_code, content={"code": "http_error", "message": str(exc.detail)}
        )

    @app.exception_handler(LookupError)
    async def missing(request: Request, exc):
        return JSONResponse(
            status_code=404, content={"code": str(exc), "message": "Resource not found"}
        )

    @app.exception_handler(ValueError)
    async def invalid(request: Request, exc):
        code = str(exc)
        if code == "payload_too_large":
            return JSONResponse(
                status_code=413,
                content={"code": code, "message": "Canonical payload exceeds 32768 bytes"},
            )
        return JSONResponse(
            status_code=400,
            content={"code": "invalid_input", "message": "Unsupported provider or invalid JSON"},
        )

    @app.exception_handler(sqlite3.Error)
    async def unavailable(request: Request, exc):
        return JSONResponse(
            status_code=503,
            content={
                "code": "storage_unavailable",
                "message": "No partial write committed; retry later",
            },
        )

    @app.get("/health", response_model=dict[str, str])
    def health():
        with repository().connection() as db:
            db.execute("SELECT 1 FROM tenants").fetchone()
        return {"status": "ok"}

    @app.post(
        "/tenants/{tenant}/ingest/{provider}",
        response_model=Outcome,
        status_code=201,
        responses={200: {"model": Outcome}, 202: {"model": Outcome}},
    )
    def ingest(tenant: ID, provider: ID, event: DeliveryEvent):
        try:
            outcome = Ingestion(repository()).ingest(tenant, provider, event)
        except (RecursionError, ValidationError, OverflowError) as exc:
            raise ValueError("invalid_payload") from exc
        code = {
            "accepted": 201,
            "deleted": 201,
            "duplicate": 200,
            "stale": 200,
            "conflict": 409,
            "review": 202,
            "rejected": 422,
        }[outcome.status]
        if code >= 400:
            return JSONResponse(
                status_code=code,
                content=Error(
                    code=outcome.reason,
                    message="Delivery requires correction or review",
                    outcome=outcome,
                ).model_dump(),
            )
        return JSONResponse(status_code=code, content=outcome.model_dump())

    @app.get("/tenants/{tenant}/athletes", response_model=list[Athlete])
    def athletes(tenant: ID):
        return repository().athletes(tenant)

    @app.get("/tenants/{tenant}/athletes/{athlete}", response_model=Athlete)
    def athlete_get(tenant: ID, athlete: ID):
        for item in repository().athletes(tenant):
            if item["athlete"] == athlete:
                return item
        raise LookupError("unknown_athlete")

    @app.get("/tenants/{tenant}/athletes/{athlete}/sessions", response_model=list[TrainingSession])
    def sessions(tenant: ID, athlete: ID):
        return repository().sessions(tenant, athlete)

    @app.get("/tenants/{tenant}/sessions/{session}", response_model=TrainingSession)
    def session_get(tenant: ID, session: ID):
        metadata, _, _ = Analytics(repository()).snapshot(tenant, session)
        return metadata

    @app.get("/tenants/{tenant}/sessions/{session}/records", response_model=list[CurrentRecord])
    def records(tenant: ID, session: ID):
        _, current, _ = Analytics(repository()).snapshot(tenant, session)
        return current

    @app.get(
        "/tenants/{tenant}/sessions/{session}/measurements", response_model=list[MeasurementView]
    )
    def measurements(tenant: ID, session: ID):
        return Analytics(repository()).measurements(tenant, session)

    @app.get("/tenants/{tenant}/sessions/{session}/summary", response_model=Summary)
    def summary(tenant: ID, session: ID):
        return Analytics(repository()).summary(tenant, session)

    @app.get(
        "/tenants/{tenant}/records/{provider}/{record}/revisions",
        response_model=list[RevisionEntry],
    )
    def revisions(tenant: ID, provider: ID, record: ID):
        result = repository().history(tenant, provider, record)
        if not result:
            raise LookupError("unknown_source_record")
        return result

    @app.get("/tenants/{tenant}/audit", response_model=list[AuditEntry])
    def audit(
        tenant: ID,
        limit: int = Query(100, ge=1, le=500),
        after: int = Query(0, ge=0),
        reviews: bool = False,
    ):
        return repository().audit(tenant, limit, after, reviews)

    return app


app = create_app()
