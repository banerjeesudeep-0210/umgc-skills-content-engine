"""Sign in, sign out, first run, account, health checks."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import text

from ... import auth, config, rbac
from ...db import User, engine, session
from ..core import U, _r, back, page
from ..security import set_session

router = APIRouter()


def _safe_next(n: str) -> str:
    """Only same-site paths: blocks open redirects such as //evil.example."""
    return n if n.startswith("/") and not n.startswith("//") and "\\" not in n else "/"


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


@router.get("/healthz")
def healthz():
    """Liveness and database reachability (Render health check)."""
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse({"ok": False, "db": "unreachable"}, status_code=503)
    return {"ok": True, "version": config.VERSION}


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    first = not auth.has_users()
    return page(
        request,
        "login.html",
        next=_safe_next(next),
        first=first,
        bootstrap=bool(config.APP_PASSWORD),
        allow_first_run=first and not config.APP_PASSWORD and config.ENVIRONMENT != "production",
    )


@router.post("/login")
def login_post(request: Request, username: str = Form(...), password: str = Form(...), next: str = Form("/")):
    ip = _ip(request)
    if auth.throttled(username, ip):
        return back(f"/login?next={quote(_safe_next(next))}", err="Too many failed attempts. Wait 15 minutes, or ask the Administrator to reset your password.")
    u = auth.login(username, password)
    if not u:
        auth.record_failure(username, ip)
        return back(f"/login?next={quote(_safe_next(next))}", err="That username and password do not match an active account.")
    auth.clear_failures(username)
    r = _r(_safe_next(next))
    set_session(r, request, u)
    return r


@router.post("/first-run")
def first_run(request: Request, username: str = Form(...), name: str = Form(...), password: str = Form(...)):
    """Laptop installs without APP_PASSWORD: the first visitor creates the Administrator. Disabled in production,
    where the Administrator signs in once as `admin` with APP_PASSWORD."""
    if auth.has_users() or config.APP_PASSWORD or config.ENVIRONMENT == "production":
        return back("/login", err="An administrator already exists or must be created with APP_PASSWORD.")
    if len(password) < auth.MIN_PASSWORD:
        return back("/login", err=f"Use at least {auth.MIN_PASSWORD} characters.")
    uid, err = auth.create_user(username, name, "", rbac.ADMIN, password, must_change=False)
    if err:
        return back("/login", err=err)
    r = _r("/")
    set_session(r, request, auth.user_by_id(uid))
    return r


@router.get("/logout")
def logout():
    r = _r("/login?msg=Signed out")
    r.delete_cookie(auth.COOKIE, path="/")
    return r


@router.get("/account", response_class=HTMLResponse)
def account(request: Request):
    return page(request, "account.html", section="account")


@router.post("/account")
def account_post(request: Request, current: str = Form(...), new: str = Form(...), confirm: str = Form(...)):
    u = U(request)
    with session() as s:
        row = s.get(User, u.id)
        if not auth.check_pw(current, row.password_hash or ""):
            return back("/account", err="Your current password is not right.")
        if len(new) < auth.MIN_PASSWORD or new != confirm:
            return back("/account", err=f"The new password needs at least {auth.MIN_PASSWORD} characters and both entries must match.")
        row.password_hash = auth.hash_pw(new)
        row.must_change = False
        auth.bump_session(s, row)  # signs out every other browser
        s.flush()
        s.expunge(row)
    r = back("/", msg="Password changed. Other browsers were signed out.")
    set_session(r, request, row)
    return r


@router.post("/account/sign-out-everywhere")
def sign_out_everywhere(request: Request):
    with session() as s:
        auth.bump_session(s, s.get(User, U(request).id))
    r = _r("/login?msg=" + quote("Signed out of every browser"))
    r.delete_cookie(auth.COOKIE, path="/")
    return r
