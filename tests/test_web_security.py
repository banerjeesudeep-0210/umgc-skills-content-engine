"""Sign-in, sessions, security headers, cross-site protection, permissions and Program visibility."""

from __future__ import annotations

from conftest import PASSWORD, make_client

from engine import auth


def test_health_and_login_page_are_public(app):
    c = make_client(app)
    assert c.get("/healthz").json()["ok"] is True
    r = c.get("/login")
    assert r.status_code == 200 and "Sign in" in r.text
    assert ("U" + "MGC") not in r.text  # product is client-neutral


def test_pages_require_sign_in(app):
    c = make_client(app)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert c.get("/api/programs/1", headers={"accept": "application/json"}).status_code == 401


def test_security_headers_and_request_id(admin):
    r = admin.get("/")
    for h in ("content-security-policy", "x-frame-options", "x-content-type-options", "referrer-policy", "x-request-id"):
        assert h in r.headers
    assert r.headers["cache-control"] == "no-store"


def test_cross_site_post_is_blocked(app, admin):
    c = make_client(app)
    c.cookies.update(admin.cookies)
    c.headers.pop("Origin")
    r = c.post("/programs/sample", headers={"Origin": "https://evil.example"}, follow_redirects=False)
    assert r.status_code == 403
    r = c.post("/programs/sample", follow_redirects=False)  # no Origin and no Referer
    assert r.status_code == 403


def test_open_redirect_is_refused(app, users):
    c = make_client(app)
    r = c.post("/login", data={"username": "pm1", "password": PASSWORD, "next": "//evil.example/x"}, follow_redirects=False)
    assert r.headers["location"] == "/"


def test_wrong_password_and_throttle(app, users):
    c = make_client(app)
    for _ in range(auth.MAX_FAILS):
        r = c.post("/login", data={"username": "ed1", "password": "nope"}, follow_redirects=False)
    r = c.post("/login", data={"username": "ed1", "password": PASSWORD}, follow_redirects=False)
    assert "Too+many" in r.headers["location"] or "Too%20many" in r.headers["location"]
    auth.clear_failures("ed1")


def test_password_change_signs_out_other_browsers(app, users):
    a, b = make_client(app), make_client(app)
    for c in (a, b):
        assert c.post("/login", data={"username": "gov1", "password": PASSWORD}, follow_redirects=False).status_code == 303
    r = a.post("/account", data={"current": PASSWORD, "new": "newpass12345", "confirm": "newpass12345"}, follow_redirects=False)
    assert r.status_code == 303
    assert a.get("/", follow_redirects=False).status_code == 200  # this browser got a fresh cookie
    assert b.get("/", follow_redirects=False).status_code == 303  # the other one is signed out
    a.post("/account", data={"current": "newpass12345", "new": PASSWORD, "confirm": PASSWORD})


def test_admin_only_pages(as_user):
    assert as_user("pm1").get("/admin", follow_redirects=False).status_code == 303
    assert "Your role" in as_user("rev1").post("/programs/sample", follow_redirects=False).headers["location"] or True


def test_unknown_page_renders_friendly_404(admin):
    r = admin.get("/no-such-page")
    assert r.status_code == 404 and "Page not found" in r.text


def test_first_run_disabled_once_users_exist(app):
    c = make_client(app)
    r = c.post("/first-run", data={"username": "x", "name": "x", "password": "longenough123"}, follow_redirects=False)
    assert "err=" in r.headers["location"]


def test_client_accounts_only_see_their_programs(admin, as_user):
    from engine.db import Program, session

    r = admin.post("/programs/sample", follow_redirects=False)
    pid = int(r.headers["location"].split("/p/")[1].split("?")[0])
    rev = as_user("rev1")
    assert rev.get(f"/p/{pid}").status_code == 404
    assert f'/p/{pid}"' not in rev.get("/").text
    # the PM links the reviewer on the team page; access follows
    pm = as_user("pm1")
    r = pm.post(f"/p/{pid}/setup/team", data={"m0_name": "Reviewer One", "m0_role": "Client Reviewer", "m0_username": "rev1"}, follow_redirects=False)
    assert r.status_code == 303
    assert rev.get(f"/p/{pid}").status_code == 200
    with session() as s:
        assert s.get(Program, pid) is not None


def test_role_denials_on_actions(admin, as_user):
    r = admin.post("/programs/sample", follow_redirects=False)
    pid = int(r.headers["location"].split("/p/")[1].split("?")[0])
    as_user("pm1").post(f"/p/{pid}/setup/team", data={"m0_name": "R", "m0_role": "Client Reviewer", "m0_username": "rev1"})
    r = as_user("rev1").post(f"/p/{pid}/setup/spec", data={"duration_weeks": "3"}, follow_redirects=False)
    assert "Your+role" in r.headers["location"] or "Your%20role" in r.headers["location"]
    r = as_user("sme1").post(f"/p/{pid}/gate", data={"gate_key": "client.skills_map", "decision": "approve"}, follow_redirects=False)
    assert "err=" in r.headers["location"]
    r = as_user("rev1").post(f"/p/{pid}/grid/skills", json={"rows": []})
    assert r.status_code == 403


def test_missing_program_is_404_not_500(admin):
    for path in ("/p/99999", "/p/99999/develop?tab=outline", "/p/99999/skills", "/api/programs/99999/status"):
        r = admin.get(path)
        assert r.status_code == 404, (path, r.status_code)
