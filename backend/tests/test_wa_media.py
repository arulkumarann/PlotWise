"""Downloading received WhatsApp media into the private bucket. No network: Dualhook is a fake, the bucket is in memory."""
import hashlib
from datetime import timedelta

import httpx
import pytest

from app.config import env
from app.db import SessionLocal
from app.models import WaMessage, now
from app.services import media_store, wa_media
from app.services.media_store import MemoryStore

PHOTO = b"\xff\xd8\xfftest-photo-bytes"


@pytest.fixture()
def cfg(client, monkeypatch):
    monkeypatch.setattr(env(), "dualhook_api_key", "dh_test_key")
    return client


def add(media_id="MID1", age_days=0.0, type="image", mime="image/jpeg", text="", status="pending"):
    with SessionLocal() as db:
        m = WaMessage(key=f"k-{media_id}", contact="919000000041", type=type, media_id=media_id, media_mime=mime, media_status=status, text=text,
                      ts=now() - timedelta(days=age_days), created_at=now() - timedelta(days=age_days))
        db.add(m)
        db.commit()
        return m.id


def state(mid):
    with SessionLocal() as db:
        m = db.get(WaMessage, mid)
        return m.media_status, m.media_key, m.media_error, m.media_tries, m.media_bytes, m.media_sha256


def dualhook(routes, seen=None):
    def handler(req: httpx.Request):
        if seen is not None:
            seen.append((req.method, str(req.url), req.headers.get("authorization")))
        return routes(req)
    return httpx.Client(transport=httpx.MockTransport(handler), headers={"Authorization": "Bearer dh_test_key"})


def ok_routes(req):
    if req.url.path.endswith("/content"):
        return httpx.Response(200, content=PHOTO, headers={"content-type": "image/jpeg"})
    return httpx.Response(200, json={"mime_type": "image/jpeg", "file_size": len(PHOTO), "sha256": hashlib.sha256(PHOTO).hexdigest()})


def test_a_photo_is_fetched_with_two_gets_and_stored_in_the_bucket(cfg):
    mid, seen, store = add(), [], MemoryStore()
    out = wa_media.download_pending(client=dualhook(ok_routes, seen), store=store)
    assert out == {"ok": 1, "expired": 0, "failed": 0, "retry": 0}
    assert [(m, u) for m, u, _ in seen] == [("GET", "https://api.dualhook.com/v25.0/MID1"), ("GET", "https://api.dualhook.com/v25.0/MID1/content")]
    assert all(a == "Bearer dh_test_key" for _, _, a in seen)
    status, key, err, _, size, sha = state(mid)
    assert status == "ok" and err == "" and size == len(PHOTO) and sha == hashlib.sha256(PHOTO).hexdigest()
    assert key.startswith("wa/919000000041/") and key.endswith(f"{mid}.jpg") and store.files[key] == (PHOTO, "image/jpeg")
    assert wa_media.download_pending(client=dualhook(ok_routes, seen), store=store)["ok"] == 0 and len(seen) == 2  # never fetched twice


def test_nothing_but_get_is_ever_sent_even_for_every_media_kind(cfg):
    seen = []
    add("A", type="audio", mime="audio/ogg; codecs=opus"), add("B", type="document", mime="application/pdf", text="plan.pdf"), add("C")
    wa_media.download_pending(client=dualhook(ok_routes, seen), store=MemoryStore())
    assert len(seen) == 6 and {m for m, _, _ in seen} == {"GET"} and all(u.startswith("https://api.dualhook.com/v25.0/") for _, u, _ in seen)
    assert not any("messages" in u or "send" in u for _, u, _ in seen)


def test_file_names_follow_the_type(cfg):
    store = MemoryStore()
    add("A", type="audio", mime="audio/ogg; codecs=opus"), add("B", type="document", mime="application/pdf", text="plan.pdf")
    wa_media.download_pending(client=dualhook(ok_routes), store=store)
    assert sorted(k.rsplit(".", 1)[1] for k in store.files) == ["ogg", "pdf"]
    assert {c for _, c in store.files.values()} == {"audio/ogg", "application/pdf"}


def test_a_refused_key_stops_the_run_and_leaves_everything_pending(cfg):
    a, b = add("A"), add("B")
    seen = []
    out = wa_media.download_pending(client=dualhook(lambda r: httpx.Response(401, json={"error": "bad key"}), seen), store=MemoryStore())
    assert out["ok"] == 0 and len(seen) == 1  # it did not try every file with a key that is refused
    assert state(a)[0] == "pending" and "refused the key" in state(a)[2] and state(b)[0] == "pending"


def test_an_id_that_is_gone_is_marked_expired_and_a_big_file_fails_for_good(cfg):
    gone, big = add("GONE"), add("BIG")

    def routes(req):
        if "GONE" in req.url.path:
            return httpx.Response(404, json={})
        return httpx.Response(200, json={"mime_type": "application/pdf", "file_size": 90 * 1024 * 1024})

    out = wa_media.download_pending(client=dualhook(routes), store=MemoryStore())
    assert (out["expired"], out["failed"]) == (1, 1)
    assert state(gone)[0] == "expired" and state(big)[0] == "failed" and "25 MB limit" in state(big)[2]


def test_a_server_error_is_retried_until_it_gives_up(cfg):
    mid = add()
    broken = dualhook(lambda r: httpx.Response(503, text="busy"))
    for i in range(1, wa_media.GIVE_UP_AFTER_TRIES):
        assert wa_media.download_pending(client=broken, store=MemoryStore())["retry"] == 1
        assert state(mid)[0] == "pending" and state(mid)[3] == i
    assert wa_media.download_pending(client=broken, store=MemoryStore())["failed"] == 1
    assert state(mid)[0] == "failed"


def test_a_wrong_checksum_is_not_stored(cfg):
    mid, store = add(), MemoryStore()

    def routes(req):
        if req.url.path.endswith("/content"):
            return httpx.Response(200, content=b"different bytes")
        return httpx.Response(200, json={"mime_type": "image/jpeg", "sha256": hashlib.sha256(PHOTO).hexdigest()})

    out = wa_media.download_pending(client=dualhook(routes), store=store)
    assert out["retry"] == 1 and not store.files and "checksum" in state(mid)[2]


def test_media_older_than_seven_days_is_marked_expired_without_calling_anyone(cfg):
    mid, seen = add(age_days=8), []
    out = wa_media.download_pending(client=dualhook(ok_routes, seen), store=MemoryStore())
    assert out["expired"] == 1 and seen == [] and state(mid)[0] == "expired"


def test_without_a_bucket_or_a_key_nothing_happens(client, monkeypatch):
    add()
    seen = []
    monkeypatch.setattr(env(), "dualhook_api_key", "")
    assert wa_media.download_pending(client=dualhook(ok_routes, seen), store=MemoryStore())["ok"] == 0
    monkeypatch.setattr(env(), "dualhook_api_key", "k")
    assert wa_media.download_pending(client=dualhook(ok_routes, seen)) == {"ok": 0, "expired": 0, "failed": 0, "retry": 0} and seen == []
    assert wa_media.counts()["configured"] is False and wa_media.counts()["pending"] == 1


# ------------------------------------------------------------------ opening a stored file
def test_a_stored_file_opens_through_a_short_signed_link_and_needs_the_login(client, monkeypatch):
    mid = add()
    with SessionLocal() as db:
        m = db.get(WaMessage, mid)
        m.media_status, m.media_key, m.media_mime = "ok", "wa/919000000041/2026/12/x.jpg", "image/jpeg"
        db.commit()
    assert client.get(f"/api/whatsapp/media/{mid}").status_code == 503  # no bucket configured
    store = MemoryStore()
    monkeypatch.setattr("app.routers.whatsapp.get_store", lambda: store)
    r = client.get(f"/api/whatsapp/media/{mid}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://store.test/wa/919000000041/2026/12/x.jpg?exp=300" and r.headers["cache-control"] == "no-store"
    pend = add("OTHER")
    assert client.get(f"/api/whatsapp/media/{pend}").status_code == 404 and client.get("/api/whatsapp/media/nope").status_code == 404


def test_the_signed_link_points_at_a_private_bucket(monkeypatch):
    s = media_store.R2Store("acct123", "AKIDTEST", "secret", "plotwise-media")
    u = s.url("wa/1/2026/12/x.pdf", 300, filename="plan.pdf", content_type="application/pdf")
    assert u.startswith("https://acct123.r2.cloudflarestorage.com/plotwise-media/wa/1/2026/12/x.pdf?")
    assert "X-Amz-Expires=300" in u and "X-Amz-Signature=" in u and "response-content-disposition" in u
    assert "secret" not in u
    custom = media_store.R2Store("a", "k", "s", "b", endpoint="https://example.test")
    assert custom.url("k1").startswith("https://example.test/b/k1?")


def test_the_store_is_only_built_when_everything_is_set(monkeypatch):
    e = env()
    for k in ("r2_account_id", "r2_access_key_id", "r2_secret_access_key", "r2_bucket", "r2_endpoint"):
        monkeypatch.setattr(e, k, "")
    assert media_store.get_store() is None
    for k in ("r2_account_id", "r2_access_key_id", "r2_secret_access_key"):
        monkeypatch.setattr(e, k, "x")
    assert media_store.get_store() is None  # still no bucket
    monkeypatch.setattr(e, "r2_bucket", "b")
    assert isinstance(media_store.get_store(), media_store.R2Store)
