"""The Skills Content Studio web app.

`app` is the ASGI entry point (uvicorn engine.web.app:app). The app is assembled in create_app(): middleware, static
files, one router per product section (engine.web.routes), and error pages. Shared helpers live in engine.web.core.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import config, logging_setup
from ..db import init_db
from . import routes
from .core import HERE
from .security import RequestContext, SameOrigin, SecurityHeaders, Session, error_response

log = logging.getLogger("studio.app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging_setup.setup()
    init_db()
    log.info(
        "%s %s starting (%s; Lightcast %s, Claude %s)",
        config.PRODUCT_NAME,
        config.VERSION,
        config.ENVIRONMENT,
        "live" if config.LIGHTCAST_LIVE else "mock",
        "live" if config.LLM_LIVE else "mock",
    )
    if config.EMBEDDED_WORKERS:
        from ..worker import start_embedded

        start_embedded()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title=config.PRODUCT_NAME, version=config.VERSION, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    # added last = runs first: RequestContext wraps everything
    app.add_middleware(Session)
    app.add_middleware(SameOrigin)
    app.add_middleware(SecurityHeaders)
    app.add_middleware(RequestContext)
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")
    for r in routes.ALL:
        app.include_router(r.router)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        titles = {404: "Page not found", 405: "Not allowed", 403: "Not allowed"}
        return error_response(request, exc.status_code, titles.get(exc.status_code, "Request failed"), str(exc.detail or ""))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        fields = ", ".join(".".join(str(x) for x in e.get("loc", [])[1:]) for e in exc.errors()) or "the form"
        return error_response(request, 422, "Some information is missing or not valid", f"Check: {fields}.")

    return app


app = create_app()
