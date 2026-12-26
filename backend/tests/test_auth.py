import time

import pytest

from app import auth
from app.config import env


@pytest.fixture()
def signed_in_app(client, monkeypatch):
    e = env()
    monkeypatch.setattr(e, "auth_user", "subham")
    monkeypatch.setattr(e, "auth_password", "correct horse")
    auth._fails.clear()
    auth._all_fails.clear()
    return client


def login(client, user="subham", password="correct horse"):
    return client.post("/api/auth/login", json={"username": user, "password": password})


def test_open_when_no_password_is_set(client):
    assert client.get("/api/auth/status").json() == {"required": False, "authenticated": True}
    assert client.get("/api/analyses").status_code == 200


def test_everything_but_health_and_login_needs_a_token(signed_in_app):
    c = signed_in_app
    assert c.get("/api/health").json() == {"ok": True}
    assert c.get("/api/auth/status").json() == {"required": True, "authenticated": False}
    for path in ("/api/analyses", "/api/meta", "/api/settings", "/api/captchas", "/api/rera/nearby?lat=1&lon=1"):
        assert c.get(path).status_code == 401, path
    assert c.get("/api/ec-files/x").status_code == 401
    assert c.get("/api/analyses/x/export.xlsx").status_code == 401


def test_login_then_header_or_query_token(signed_in_app):
    c = signed_in_app
    assert login(c, password="nope").status_code == 401
    assert login(c, user="someone").status_code == 401
    tok = login(c).json()["token"]
    assert tok
    assert c.get("/api/analyses", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    assert c.get(f"/api/analyses?token={tok}").status_code == 200  # <img>, downloads and EventSource cannot send headers
    assert c.get("/api/auth/status", headers={"Authorization": f"Bearer {tok}"}).json()["authenticated"] is True
    # a token in the address is for reading only: changing things needs the header
    assert c.post(f"/api/settings/reset?token={tok}").status_code == 401
    assert c.post("/api/settings/reset", headers={"Authorization": f"Bearer {tok}"}).status_code == 200


def test_bad_or_expired_tokens_are_refused(signed_in_app, monkeypatch):
    c = signed_in_app
    tok = login(c).json()["token"]
    body, sig = tok.rsplit(".", 1)
    assert c.get("/api/analyses", headers={"Authorization": f"Bearer {body}.{'0' * len(sig)}"}).status_code == 401
    assert c.get("/api/analyses", headers={"Authorization": "Bearer junk"}).status_code == 401
    later = time.time() + 15 * 86400  # past the 14-day life
    monkeypatch.setattr(auth.time, "time", lambda: later)
    assert c.get("/api/analyses", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_changing_the_password_signs_everyone_out(signed_in_app, monkeypatch):
    c = signed_in_app
    tok = login(c).json()["token"]
    monkeypatch.setattr(env(), "auth_password", "a new one")
    assert c.get("/api/analyses", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_guessing_is_slowed_down(signed_in_app):
    c = signed_in_app
    codes = [login(c, password=f"guess{i}").status_code for i in range(auth.PER_IP + 2)]
    assert codes[: auth.PER_IP] == [401] * auth.PER_IP
    assert codes[-1] == 429
    assert login(c).status_code == 429  # even the right password waits out the lock


def test_a_hosted_copy_refuses_to_start_without_a_login(client, monkeypatch):
    e = env()
    monkeypatch.setattr(e, "require_auth", True)
    with pytest.raises(RuntimeError, match="refusing to start"):
        auth.check_startup()
    monkeypatch.setattr(e, "auth_user", "subham")
    monkeypatch.setattr(e, "auth_password", "x")
    auth.check_startup()  # fine once a login is set
    monkeypatch.setattr(e, "require_auth", False)
    monkeypatch.setattr(e, "auth_password", "")
    auth.check_startup()  # local development stays open
