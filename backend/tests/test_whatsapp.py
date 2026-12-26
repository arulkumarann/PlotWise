"""WhatsApp receiver tests. Every number, name and message here is made up."""
import hashlib
import hmac
import json
import time

import pytest

from app import auth
from app.config import env
from app.db import SessionLocal
from app.models import WaContact, WaMessage, WebhookEvent

KEY = "test-key-123"
TOKEN = "verify-me"
SHOP = "919000000001"   # the business number (made up)
SELLER = "919000000002"  # a seller (made up)
SELLER2 = "919000000003"
URL = f"/api/whatsapp/webhook/{KEY}"


@pytest.fixture()
def wa(client, monkeypatch):
    e = env()
    monkeypatch.setattr(e, "wa_webhook_key", KEY)
    monkeypatch.setattr(e, "wa_verify_token", TOKEN)
    monkeypatch.setattr(e, "wa_app_secret", "")
    monkeypatch.setattr(e, "wa_business_number", SHOP)
    return client


def body(field, value):
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA1", "changes": [{"field": field, "value": {"messaging_product": "whatsapp",
            "metadata": {"display_phone_number": SHOP, "phone_number_id": "PN1"}, **value}}]}]}


def post(c, payload, url=URL, headers=None):
    return c.post(url, content=json.dumps(payload) if not isinstance(payload, (str, bytes)) else payload,
                  headers={"Content-Type": "application/json", **(headers or {})})


def msgs():
    with SessionLocal() as db:
        return db.query(WaMessage).order_by(WaMessage.ts, WaMessage.key).all()


# ------------------------------------------------------------------ verification handshake
def test_verify_echoes_only_the_challenge(wa):
    r = wa.get(URL, params={"hub.mode": "subscribe", "hub.verify_token": TOKEN, "hub.challenge": "1158201444"})
    assert r.status_code == 200 and r.text == "1158201444" and r.headers["content-type"].startswith("text/plain")


def test_trailing_slash_answers_directly_without_a_redirect(wa):
    ok = {"hub.mode": "subscribe", "hub.verify_token": TOKEN, "hub.challenge": "99"}
    r = wa.get(URL + "/", params=ok, follow_redirects=False)
    assert r.status_code == 200 and r.text == "99"
    assert post(wa, body("messages", {"messages": []}), url=URL + "/").status_code == 200


def test_verify_refuses_wrong_token_mode_challenge_and_key(wa):
    ok = {"hub.mode": "subscribe", "hub.verify_token": TOKEN, "hub.challenge": "42"}
    assert wa.get(URL, params={**ok, "hub.verify_token": "nope"}).status_code == 403
    assert wa.get(URL, params={**ok, "hub.mode": "unsubscribe"}).status_code == 403
    assert wa.get(URL, params={k: v for k, v in ok.items() if k != "hub.verify_token"}).status_code == 403
    assert wa.get(URL, params={**ok, "hub.challenge": "<script>"}).status_code == 400
    assert wa.get("/api/whatsapp/webhook/wrong-key", params=ok).status_code == 404


def test_nothing_is_open_until_configured(client, monkeypatch):
    e = env()
    monkeypatch.setattr(e, "wa_webhook_key", "")
    monkeypatch.setattr(e, "wa_verify_token", "")
    assert client.get("/api/whatsapp/webhook/x", params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"}).status_code == 503
    assert post(client, {"entry": []}, url="/api/whatsapp/webhook/x").status_code == 503
    assert not SessionLocal().query(WebhookEvent).count()


# ------------------------------------------------------------------ receiving
def test_post_stores_raw_body_and_answers_200(wa):
    payload = body("messages", {"contacts": [{"wa_id": SELLER, "profile": {"name": "Test Seller"}}],
                                "messages": [{"from": SELLER, "id": "wamid.A1", "timestamp": "1766000000", "type": "text",
                                              "text": {"body": "2 acre land near test village, 40 lakh per acre"}}]})
    raw = json.dumps(payload)
    assert post(wa, raw).json() == {"ok": True}
    with SessionLocal() as db:
        ev = db.query(WebhookEvent).one()
        assert ev.raw == raw and ev.fields == "messages" and ev.parsed and ev.error == ""
        m = db.query(WaMessage).one()
        assert (m.contact, m.direction, m.type, m.source) == (SELLER, "in", "text", "webhook")
        assert "2 acre" in m.text and m.contact_name == "Test Seller"
        assert db.get(WaContact, SELLER).profile_name == "Test Seller"


def test_redelivery_does_not_duplicate(wa):
    p = body("messages", {"messages": [{"from": SELLER, "id": "wamid.R1", "timestamp": "1766000000", "type": "text", "text": {"body": "hi"}}]})
    post(wa, p)
    post(wa, p)
    assert len(msgs()) == 1
    assert SessionLocal().query(WebhookEvent).count() == 2  # both bodies are kept; only one message


def test_duplicate_inside_one_body_is_caught(wa):
    one = {"from": SELLER, "id": "wamid.D1", "timestamp": "1766000000", "type": "text", "text": {"body": "x"}}
    post(wa, body("messages", {"messages": [one, one]}))
    assert len(msgs()) == 1


def test_message_types_text_media_location_statuses_reactions(wa):
    ts = str(int(time.time()))
    post(wa, body("messages", {
        "messages": [
            {"from": SELLER, "id": "w.img", "timestamp": ts, "type": "image", "image": {"id": "MEDIA1", "mime_type": "image/jpeg", "caption": "patta copy"}},
            {"from": SELLER, "id": "w.aud", "timestamp": ts, "type": "audio", "audio": {"id": "MEDIA2", "mime_type": "audio/ogg; codecs=opus", "voice": True}},
            {"from": SELLER, "id": "w.loc", "timestamp": ts, "type": "location", "location": {"latitude": 12.5, "longitude": 80.1, "name": "Test plot"}},
            {"from": SELLER, "id": "w.rx", "timestamp": ts, "type": "reaction", "reaction": {"emoji": "x", "message_id": "w.img"}},
            {"from": SELLER, "id": "w.vid", "timestamp": ts, "type": "video", "video": {"id": "MEDIA3", "mime_type": "video/mp4"}},
        ],
        "statuses": [{"id": "w.img", "status": "delivered"}],
    }))
    by = {m.key: m for m in msgs()}
    assert set(by) == {"w.img", "w.aud", "w.loc", "w.vid"}  # reaction ignored, statuses are not messages
    assert by["w.img"].media_status == "pending" and by["w.img"].text == "patta copy" and by["w.img"].media_id == "MEDIA1"
    assert by["w.aud"].media_status == "pending" and by["w.aud"].media_mime.startswith("audio/ogg")
    assert (by["w.loc"].lat, by["w.loc"].lon) == (12.5, 80.1)
    assert by["w.vid"].media_status == "none"  # videos are not fetched


# ------------------------------------------------------------------ coexistence fields
def test_history_threads_direction_media_placeholder_and_old_media(wa):
    old = str(int(time.time()) - 40 * 86400)
    new = str(int(time.time()) - 3 * 86400)
    post(wa, body("history", {"history": [{"metadata": {"phase": 1, "chunk_order": 2, "progress": 55}, "threads": [{"id": SELLER, "messages": [
        {"from": SELLER, "id": "h.1", "timestamp": old, "type": "text", "text": {"body": "land available"}, "history_context": {"status": "READ"}},
        {"from": SHOP, "id": "h.2", "timestamp": old, "type": "text", "text": {"body": "send location"}, "history_context": {"status": "READ"}},
        {"from": SELLER, "id": "h.3", "timestamp": old, "type": "media_placeholder"},
        {"from": SELLER, "id": "h.4", "timestamp": old, "type": "image", "image": {"id": "OLDMEDIA", "mime_type": "image/jpeg"}},
        {"from": SELLER, "id": "h.5", "timestamp": new, "type": "image", "image": {"id": "NEWMEDIA", "mime_type": "image/jpeg"}},
    ]}]}]}))
    by = {m.key: m for m in msgs()}
    assert [by[k].direction for k in ("h.1", "h.2")] == ["in", "out"]
    assert all(m.contact == SELLER and m.source == "history" for m in by.values())
    assert by["h.3"].media_status == "placeholder" and by["h.3"].extract_status == "skipped"
    assert by["h.4"].media_status == "expired"  # older than 14 days: never fetched
    assert by["h.5"].media_status == "pending"


def test_history_declined_is_noted_and_shown_in_status(wa, monkeypatch):
    post(wa, body("history", {"history": [{"errors": [{"code": 2593109, "title": "x", "message": "History sync is turned off by the business"}]}]}))
    h = _status(wa, monkeypatch)["history"]
    assert h["declined"] is True and h["latest_progress"] is None


def test_history_direction_follows_whatsapps_own_from_me_flag(wa):
    ts = "1766000000"
    post(wa, body("history", {"history": [{"metadata": {"phase": 0, "chunk_order": 1, "progress": 10}, "threads": [{"id": SELLER, "messages": [
        # sender number equals the thread, but WhatsApp says it was sent from our phone: the flag wins
        {"from": SELLER, "id": "d.1", "timestamp": ts, "type": "media_placeholder", "history_context": {"status": "sent", "from_me": True}},
        # sender number is not the thread, but the flag says it was received
        {"from": SHOP, "id": "d.2", "timestamp": ts, "type": "text", "text": {"body": "x"}, "history_context": {"status": "read", "from_me": False}},
        # no flag: fall back to comparing numbers
        {"from": SELLER, "id": "d.3", "timestamp": ts, "type": "text", "text": {"body": "y"}, "history_context": {"status": "read"}},
        {"from": SHOP, "id": "d.4", "timestamp": ts, "type": "text", "text": {"body": "z"}, "history_context": {"status": "read"}},
    ]}]}]}))
    assert {m.key: m.direction for m in msgs()} == {"d.1": "out", "d.2": "in", "d.3": "in", "d.4": "out"}


def history_edit(mid, orig, text, ts="1766000100"):
    return {"from": SELLER, "id": mid, "timestamp": ts, "type": "edit", "history_context": {"status": "read"},
            "edit": {"original_message_id": orig, "message": {"type": "text", "text": {"body": text}}}}


def test_history_edit_without_its_original_is_kept_as_the_message(wa):
    post(wa, body("history", {"history": [{"metadata": {"phase": 1, "chunk_order": 1, "progress": 50},
                                           "threads": [{"id": SELLER, "messages": [history_edit("ed.1", "gone.1", "2 acres, 35 lakh per acre")]}]}]}))
    (m,) = msgs()
    assert (m.key, m.type, m.text, m.direction, m.source, m.extract_status) == ("ed.1", "text", "2 acres, 35 lakh per acre", "in", "history", "pending")


def test_history_edit_with_its_original_updates_it_without_a_second_row(wa):
    first = {"from": SELLER, "id": "o.1", "timestamp": "1766000000", "type": "text", "text": {"body": "land 30 lakh"}, "history_context": {"status": "read"}}
    post(wa, body("history", {"history": [{"metadata": {"phase": 1, "chunk_order": 1, "progress": 50},
                                           "threads": [{"id": SELLER, "messages": [first, history_edit("ed.2", "o.1", "land 35 lakh")]}]}]}))
    assert [(m.key, m.text) for m in msgs()] == [("o.1", "land 35 lakh")]


def test_echo_edit_without_its_original_is_kept_too(wa):
    post(wa, body("smb_message_echoes", {"message_echoes": [{"from": SHOP, "to": SELLER, "id": "ee.1", "timestamp": "1766000200", "type": "edit",
                                                            "edit": {"original_message_id": "unknown", "message": {"type": "text", "text": {"body": "call me"}}}}]}))
    (m,) = msgs()
    assert (m.key, m.text, m.direction, m.source) == ("ee.1", "call me", "out", "echo")


def test_replay_repairs_rows_an_older_parser_stored_wrongly(wa, monkeypatch):
    ts = "1766000000"
    post(wa, body("history", {"history": [{"metadata": {"phase": 0, "chunk_order": 1, "progress": 10}, "threads": [{"id": SELLER, "messages": [
        {"from": SELLER, "id": "r.1", "timestamp": ts, "type": "media_placeholder", "history_context": {"status": "sent", "from_me": True}},
        history_edit("r.2", "gone", "plot 40 lakh"),
        {"from": SELLER, "id": "r.3", "timestamp": ts, "type": "text", "text": {"body": "fine"}, "history_context": {"status": "read"}},
    ]}]}]}))
    with SessionLocal() as db:  # put the rows back the way the old parser stored them
        db.query(WaMessage).filter_by(key="r.1").one().direction = "in"
        old = db.query(WaMessage).filter_by(key="r.2").one()
        old.type, old.text, old.extract_status = "edit", "", "skipped"
        db.commit()
    _login(wa, monkeypatch)
    res = wa.post("/api/whatsapp/reprocess").json()
    assert res == {"events": 1, "errors": 0, "repaired": 2}
    by = {m.key: m for m in msgs()}
    assert by["r.1"].direction == "out"
    assert (by["r.2"].type, by["r.2"].text, by["r.2"].extract_status) == ("text", "plot 40 lakh", "pending")
    assert by["r.3"].text == "fine" and len(by) == 3
    assert wa.post("/api/whatsapp/reprocess").json()["repaired"] == 0  # nothing left to fix: idempotent


def test_echoes_are_outgoing_and_revoke_and_edit_apply(wa):
    ts = "1766000000"
    post(wa, body("smb_message_echoes", {"message_echoes": [{"from": SHOP, "to": SELLER, "id": "e.1", "timestamp": ts, "type": "text", "text": {"body": "price?"}}]}))
    m = msgs()[0]
    assert (m.contact, m.direction, m.source, m.text) == (SELLER, "out", "echo", "price?")
    post(wa, body("smb_message_echoes", {"message_echoes": [{"from": SHOP, "to": SELLER, "id": "e.2", "timestamp": ts, "type": "edit",
                                                            "edit": {"original_message_id": "e.1", "message": {"type": "text", "text": {"body": "price per cent?"}}}}]}))
    assert {x.key: x.text for x in msgs()} == {"e.1": "price per cent?"}
    post(wa, body("smb_message_echoes", {"message_echoes": [{"from": SHOP, "to": SELLER, "id": "e.3", "timestamp": ts, "type": "revoke",
                                                            "revoke": {"original_message_id": "e.1"}}]}))
    m = msgs()[0]
    assert m.text == "" and m.type == "revoked"


def test_contact_sync_stores_address_book_names(wa):
    sync = lambda action, name=None: body("smb_app_state_sync", {"state_sync": [{"type": "contact", "action": action,  # noqa: E731
                                                                                 "contact": {"phone_number": "+91 90000 00002", **({"full_name": name} if name else {})},
                                                                                 "metadata": {"timestamp": "1766000000"}}]})
    post(wa, sync("add", "Murugan Broker"))
    with SessionLocal() as db:
        assert db.get(WaContact, SELLER).book_name == "Murugan Broker"
    post(wa, sync("remove"))
    with SessionLocal() as db:
        assert db.get(WaContact, SELLER).book_name == ""


def test_account_update_is_recorded(wa, monkeypatch):
    post(wa, body("account_update", {"event": "PARTNER_REMOVED", "disconnection_info": {"reason": "PRIMARY_INACTIVITY", "initiated_by": "SYSTEM"}}))
    last = _status(wa, monkeypatch)["last_account_update"]
    assert "PARTNER_REMOVED" in last["note"] and "PRIMARY_INACTIVITY" in last["note"]


def test_bad_json_is_stored_and_still_answers_200(wa):
    assert post(wa, "this is not json").json() == {"ok": True}
    with SessionLocal() as db:
        ev = db.query(WebhookEvent).one()
        assert ev.raw == "this is not json" and ev.parsed is False and ev.error


def test_oversize_body_is_refused(wa, monkeypatch):
    import app.routers.whatsapp as r
    monkeypatch.setattr(r, "MAX_BODY", 100)
    assert post(wa, "x" * 500).status_code == 413
    assert not SessionLocal().query(WebhookEvent).count()


def test_replay_rebuilds_messages_from_stored_bodies(wa, monkeypatch):
    post(wa, body("messages", {"messages": [{"from": SELLER, "id": "rp.1", "timestamp": "1766000000", "type": "text", "text": {"body": "hello"}}]}))
    with SessionLocal() as db:
        db.query(WaMessage).delete()
        db.commit()
    assert not msgs()
    _login(wa, monkeypatch)
    res = wa.post("/api/whatsapp/reprocess").json()
    assert res == {"events": 1, "errors": 0, "repaired": 0} and [m.key for m in msgs()] == ["rp.1"]
    assert wa.post("/api/whatsapp/reprocess").json()["errors"] == 0 and len(msgs()) == 1  # idempotent


# ------------------------------------------------------------------ signatures (optional)
def test_signature_is_enforced_only_when_an_app_secret_is_set(wa, monkeypatch):
    monkeypatch.setattr(env(), "wa_app_secret", "shh")
    raw = json.dumps(body("messages", {"messages": [{"from": SELLER, "id": "s.1", "timestamp": "1766000000", "type": "text", "text": {"body": "hi"}}]}))
    assert post(wa, raw).status_code == 403
    assert post(wa, raw, headers={"X-Hub-Signature-256": "sha256=" + "0" * 64}).status_code == 403
    good = "sha256=" + hmac.new(b"shh", raw.encode(), hashlib.sha256).hexdigest()
    assert post(wa, raw, headers={"X-Hub-Signature-256": good}).status_code == 200
    assert len(msgs()) == 1


# ------------------------------------------------------------------ interaction with the shared login
def _login(c, monkeypatch):
    e = env()
    monkeypatch.setattr(e, "auth_user", "subham")
    monkeypatch.setattr(e, "auth_password", "correct horse")
    auth._fails.clear()
    auth._all_fails.clear()
    tok = c.post("/api/auth/login", json={"username": "subham", "password": "correct horse"}).json()["token"]
    c.headers["Authorization"] = f"Bearer {tok}"


def _status(c, monkeypatch):
    if "Authorization" not in c.headers:
        _login(c, monkeypatch)
    return c.get("/api/whatsapp/status").json()


def test_webhook_stays_open_while_login_is_required_but_status_does_not(wa, monkeypatch):
    e = env()
    monkeypatch.setattr(e, "auth_user", "subham")
    monkeypatch.setattr(e, "auth_password", "correct horse")
    assert wa.get("/api/analyses").status_code == 401
    ok = {"hub.mode": "subscribe", "hub.verify_token": TOKEN, "hub.challenge": "7"}
    assert wa.get(URL, params=ok).text == "7"  # no token needed: Meta cannot sign in
    assert post(wa, body("messages", {"messages": []})).status_code == 200
    assert wa.get("/api/whatsapp/status").status_code == 401
    assert wa.post("/api/whatsapp/reprocess").status_code == 401


def test_status_reports_progress_and_never_leaks_secrets(wa, monkeypatch):
    for n, prog in enumerate((10, 55, 100), 1):
        post(wa, body("history", {"history": [{"metadata": {"phase": n - 1, "chunk_order": n, "progress": prog},
                                               "threads": [{"id": SELLER, "messages": [{"from": SELLER, "id": f"p.{n}", "timestamp": "1766000000", "type": "text", "text": {"body": "x"}}]}]}]}))
    s = _status(wa, monkeypatch)
    assert s["history"] == {"chunks": 3, "latest_progress": 100, "complete": True, "declined": False}
    assert s["events"]["total"] == 3 and s["events"]["by_field"] == {"history": 3} and s["events"]["errors"] == 0
    assert s["messages"] == {"total": 3, "by_source": {"history": 3}}
    assert s["configured"] == {"verify_token": True, "webhook_key": True, "app_secret": False, "business_number": True}
    text = json.dumps(s)
    assert KEY not in text and TOKEN not in text
