"""HTTP middleware: request IDs and access logs, security headers, cross-site request protection, sign-in gate and
Program visibility.

Order matters (outermost first): RequestContext -> SecurityHeaders -> SameOrigin -> Session.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from urllib.parse import quote, urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

from .. import auth, config
from .core import T, program_visible

log = logging.getLogger("studio.http")

PUBLIC = ("/login", "/healthz", "/readyz", "/static/", "/first-run", "/favicon.ico")
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
PROGRAM_PATH = re.compile(r"^/(?:p|api/programs)/(\d+)(?:/|$)")

CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob: https:; connect-src 'self' ws: wss:; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def is_https(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https"


def set_session(response: Response, request: Request, user) -> None:
    response.set_cookie(
        auth.COOKIE,
        auth.make_cookie(user.id, user.session_version or 0),
        max_age=auth.TTL,
        httponly=True,
        samesite="lax",
        secure=config.COOKIE_SECURE or is_https(request),
        path="/",
    )


def wants_json(request: Request) -> bool:
    return request.url.path.startswith("/api/") or "application/json" in request.headers.get("content-type", "") or "application/json" in request.headers.get("accept", "")


def error_response(request: Request, status: int, title: str, detail: str = "") -> Response:
    rid = getattr(request.state, "request_id", "")
    if wants_json(request):
        return JSONResponse({"error": title, "detail": detail, "request_id": rid}, status_code=status)
    return T.TemplateResponse(
        request,
        "error.html",
        {"request": request, "status": status, "title": title, "detail": detail, "request_id": rid, "user": getattr(request.state, "user", None), "can": lambda perm: False},
        status_code=status,
    )


class RequestContext(BaseHTTPMiddleware):
    """Request ID (echoed as X-Request-ID), one access-log line per request, and a friendly 500 page with the ID."""

    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        request.state.request_id = rid
        t0 = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error", extra={"request_id": rid, "path": request.url.path, "method": request.method})
            response = error_response(request, 500, "Something went wrong", "The error was logged. Quote this reference if you report it.")
        ms = round((time.perf_counter() - t0) * 1000, 1)
        response.headers["X-Request-ID"] = rid
        if not request.url.path.startswith("/static/"):
            u = getattr(request.state, "user", None)
            log.info(
                "%s %s %s %sms",
                request.method,
                request.url.path,
                response.status_code,
                ms,
                extra={"request_id": rid, "status": response.status_code, "ms": ms, "user": u.username if u else ""},
            )
        return response


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        h.setdefault("Content-Security-Policy", CSP)
        if is_https(request):
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.url.path.startswith("/static/"):
            h.setdefault("Cache-Control", "public, max-age=3600")
        else:
            h.setdefault("Cache-Control", "no-store")
        return response


class SameOrigin(BaseHTTPMiddleware):
    """Cross-site request forgery protection: a state-changing request must come from this site (Origin, or Referer
    when Origin is absent). Together with SameSite=Lax session cookies this blocks forged form posts."""

    async def dispatch(self, request: Request, call_next):
        if request.method in UNSAFE:
            host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
            src = request.headers.get("origin") or request.headers.get("referer") or ""
            if not src or urlsplit(src).netloc != host:
                log.warning("blocked cross-site %s %s from %r", request.method, request.url.path, src, extra={"request_id": getattr(request.state, "request_id", "")})
                return error_response(request, 403, "Request blocked", "This action must be submitted from the studio itself.")
        return await call_next(request)


class Session(BaseHTTPMiddleware):
    """Every page needs a signed session. Client accounts only reach Programs they are members of."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        u = auth.user_from_cookie(request.cookies.get(auth.COOKIE))
        request.state.user = u
        if path.startswith(PUBLIC):
            return await call_next(request)
        if not u:
            if wants_json(request):
                return JSONResponse({"error": "Sign in first"}, status_code=401)
            return RedirectResponse(f"/login?next={quote(path)}", status_code=303)
        if u.must_change and path not in ("/account", "/logout"):
            return RedirectResponse("/account?err=" + quote("Set a new password before you continue"), status_code=303)
        m = PROGRAM_PATH.match(path)
        if m and not program_visible(u, int(m.group(1))):
            return error_response(request, 404, "Program not found", "It does not exist or your account is not a member of it.")
        return await call_next(request)
