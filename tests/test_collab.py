"""Live co-editing over the WebSocket relay: edits reach other people in the room, read-only users cannot write,
and outsiders cannot connect."""

from __future__ import annotations

import time

import pytest
from conftest import BASE
from pycrdt import Doc, Text, create_update_message, handle_sync_message
from starlette.websockets import WebSocketDisconnect


def _connect(client, room):
    return client.websocket_connect(f"/collab/{room}", headers={"origin": BASE, "cookie": f"sce_session={client.cookies.get('sce_session')}"})


def _sync(ws, doc):
    msg = ws.receive_bytes()  # server's sync step 1
    reply = handle_sync_message(msg[1:], doc)
    if reply:
        ws.send_bytes(reply)


@pytest.fixture(scope="module")
def pid(admin, as_user):
    r = admin.post("/programs/sample", follow_redirects=False)
    p = int(r.headers["location"].split("/p/")[1].split("?")[0])
    as_user("pm1").post(f"/p/{p}/setup/team", data={"m0_name": "Reviewer", "m0_role": "Client Reviewer", "m0_username": "rev1"})
    return p


def test_edit_reaches_the_other_editor(as_user, pid):
    room = f"p{pid}/skills/test-{time.time_ns()}"
    with _connect(as_user("sme1"), room) as a, _connect(as_user("id1"), room) as b:
        da, db = Doc(), Doc()
        _sync(a, da)
        _sync(b, db)
        ta = da.get("t", type=Text)
        before = da.get_state()
        ta += "hello from the SME"
        a.send_bytes(create_update_message(da.get_update(before)))
        for _ in range(5):  # the relay may send a sync reply first
            msg = b.receive_bytes()
            handle_sync_message(msg[1:], db)
            if str(db.get("t", type=Text)) == "hello from the SME":
                break
        assert str(db.get("t", type=Text)) == "hello from the SME"


def test_read_only_member_cannot_write(as_user, pid):
    from engine import collab

    room = f"p{pid}/skills/ro-{time.time_ns()}"
    with _connect(as_user("rev1"), room) as r:
        d = Doc()
        _sync(r, d)
        before = d.get_state()
        d.get("t", type=Text).insert(0, "reviewer edit")
        r.send_bytes(create_update_message(d.get_update(before)))
        time.sleep(0.3)
    assert str(collab.ROOMS[room].doc.get("t", type=Text)) == ""


def test_cross_site_and_signed_out_connections_are_refused(app, as_user, pid):
    from conftest import make_client

    c = as_user("sme1")
    with (
        pytest.raises(WebSocketDisconnect),
        c.websocket_connect(f"/collab/p{pid}/skills/x", headers={"origin": "https://evil.example", "cookie": f"sce_session={c.cookies.get('sce_session')}"}) as ws,
    ):
        ws.receive_bytes()
    with pytest.raises(WebSocketDisconnect), make_client(app).websocket_connect(f"/collab/p{pid}/skills/x", headers={"origin": BASE}) as ws:
        ws.receive_bytes()
