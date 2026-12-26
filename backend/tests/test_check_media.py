"""The media setup check: it must report problems clearly and never print a secret."""
import httpx

from app.services.media_store import MemoryStore
from app.tools import check_media as C

ALL = {"DUALHOOK_API_KEY": True, "R2_BUCKET": True}


class Private(MemoryStore):
    """A store whose signed links work and whose plain URLs are refused, like a private R2 bucket."""


def http(answer_signed=200, answer_plain=403, body=C.BODY):
    def h(req: httpx.Request):
        return httpx.Response(answer_signed if "exp=" in str(req.url) else answer_plain, content=body)
    return httpx.Client(transport=httpx.MockTransport(h))


def test_a_good_setup_passes_every_step():
    res = C.run(Private(), http(), ALL, "https://store.test/")
    assert all(ok for _, ok, _ in res), res
    assert [l for l, _, _ in res][-3:] == ["a test file can be written to the bucket", "it can be read back through a signed link", "the storage address refuses a request with no signature"]
    assert all(ok for _, ok, _ in C.run(Private(), http(answer_plain=400), ALL, "https://store.test/"))  # Cloudflare answers an unsigned request with 400


def test_a_public_bucket_is_reported():
    res = dict((l, ok) for l, ok, _ in C.run(Private(), http(answer_plain=200), ALL, "https://store.test/"))
    assert res["the storage address refuses a request with no signature"] is False


def test_a_wrong_download_or_a_missing_setting_is_reported():
    assert dict((l, ok) for l, ok, _ in C.run(Private(), http(answer_signed=403), ALL))["it can be read back through a signed link"] is False
    res = C.run(None, http(), {"R2_BUCKET": False})
    assert ("R2_BUCKET is set", False, "add it to .env") in res and res[-1][0] == "storage can be opened" and res[-1][1] is False


def test_a_failing_write_is_explained_without_secrets():
    class Broken(MemoryStore):
        def put(self, key, data, content_type):
            raise PermissionError("Access Denied")

    res = C.run(Broken(), http(), ALL)
    assert res[-1][0] == "a test file can be written to the bucket" and res[-1][1] is False and "PermissionError" in res[-1][2]
