"""Land extents, prices, JV shares and map links as people write them. All examples are made up but shaped like real chat."""
import httpx
import pytest

from app.services import lead_fields as F
from app.services import maplink as M


@pytest.mark.parametrize("text,sqft", [
    ("1.25 Acres", 54450), ("8 grounds", 19200), ("11 ACER DRY LAND", 479160), ("2 acres 50 cents", 108900),
    ("10.5 acres", 457380), ("13 ACRES", 566280), ("30 cents", 13068), ("2400 sqft", 2400), ("nothing here", None), ("", None),
])
def test_extent_text_to_sqft(text, sqft):
    got = F.parse_extent(text)
    assert (got is None) if sqft is None else got == pytest.approx(sqft, abs=1)


def test_extent_from_a_value_and_a_unit():
    assert F.extent_to_sqft(1.25, "acre") == 54450.0
    assert F.extent_to_sqft("8", "grounds") == 19200.0
    assert F.extent_to_sqft(0, "acre") is None and F.extent_to_sqft("x", "acre") is None and F.extent_to_sqft(1, "furlong") is None


@pytest.mark.parametrize("text,per_sqft", [
    ("Per ground 1.40 crores", 1.4e7 / 2400), ("Price 9cr per acre Negotiable", 9e7 / 43560), ("13 lacs per cent", 13e5 / 435.6),
    ("PRICE QUOTING RS 3 CRORES PER ACRE RATE", 3e7 / 43560), ("1 cr. per ground", 1e7 / 2400), ("Rs 4500 per sqft", 4500),
    ("Total rate 37 crore", 3.7e8 / 62290.8),
])
def test_price_lines(text, per_sqft):
    assert F.parse_price(text, 62290.8)[0] == pytest.approx(per_sqft, rel=1e-3)


def test_ratio_lines_are_not_prices_and_advance_is_read():
    assert F.parse_price("Ratio - 60:40 6 cr advance", 1000) == (None, 6e7)
    assert F.parse_price("Advance 4cr Ratio 50/50 Negotiable", 1000) == (None, 4e7)
    assert F.parse_price("Advance - 10% 50:50", 1000) == (None, None)
    assert F.parse_price("negotiable", 1000) == (None, None) and F.parse_price("Rs 4500", None) == (None, None)


def test_ask_per_sqft_needs_what_it_needs():
    assert F.ask_per_sqft(9e7, "per_acre", None) == pytest.approx(2066.12, abs=0.01)
    assert F.ask_per_sqft(3.7e8, "total", None) is None  # a total price needs the extent
    assert F.ask_per_sqft(3.7e8, "total", 62290.8) == pytest.approx(5939.88, abs=0.01)
    assert F.ask_per_sqft(None, "per_acre", 1) is None and F.ask_per_sqft(5, "per_furlong", 1) is None


def test_ratio_and_share():
    assert F.parse_ratio("Ratio - 60:40 6 cr advance") == (60, 40) and F.parse_ratio("50/50") == (50, 50)
    assert F.parse_ratio("3:2") is None and F.parse_ratio("at 10:30 am") is None  # not a ratio that adds to 100
    assert F.landowner_share((60, 40), "ask") is None and F.landowner_share(None, "first_is_landowner") is None
    assert F.landowner_share((60, 40), "second_is_landowner") == 40


def test_small_helpers():
    assert F.mobile_of("919884844879") == "9884844879" and F.mobile_of("+91 98848 44879") == "9884844879"
    assert F.road_feet("Road width 50 feet road") == 50 and F.road_feet("80 ft road") == 80 and F.road_feet("tar road") is None


# ------------------------------------------------------------------ map links
LONG = "https://www.google.com/maps/place/X/@12.6251,80.14,17z/data=!3m1!4b1!4m6!3m5!1s0x3a5:0x1!8m2!3d12.62511!4d80.14012"


def test_the_dropped_pin_beats_the_map_centre():
    p = M.coords_in(LONG)
    assert (p.lat, p.lon, p.in_tn) == (12.62511, 80.14012, True)
    assert M.coords_in("https://maps.google.com/?q=13.0416,80.0393").lat == 13.0416
    assert M.coords_in("https://www.google.com/maps?q=13.0416%2C80.0393").lon == 80.0393
    assert M.coords_in("https://www.google.com/maps/search/") is None
    assert M.coords_in("https://www.google.com/maps/@51.5,-0.12,10z") is None  # outside India: not usable


def test_typed_coordinates_and_links_in_text():
    assert M.coords_typed("plot at 12.9876, 80.1234 near road").lat == 12.9876
    assert M.coords_typed("80.1234, 12.9876").lat == 12.9876  # typed the wrong way round
    assert M.coords_typed("price 9.5 cr, 3.25 acres") is None
    assert M.find_links("see https://maps.app.goo.gl/3B63ZjQYPz6iBBx96. thanks") == ["https://maps.app.goo.gl/3B63ZjQYPz6iBBx96"]


def test_short_link_is_followed_but_only_inside_google():
    hit = []

    def handler(req: httpx.Request):
        hit.append(req.url.host)
        if req.url.host == "maps.app.goo.gl":
            return httpx.Response(302, headers={"location": LONG})
        return httpx.Response(200, text="x")

    c = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    pin, why = M.resolve("https://maps.app.goo.gl/abc", c)
    assert pin.lat == 12.62511 and why == ""

    away = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "https://evil.example/x"})), follow_redirects=False)
    assert M.resolve("https://maps.app.goo.gl/abc", away) == (None, "The link leads away from Google Maps")
    for bad in ("https://evil.example/x", "http://127.0.0.1:8000/x", "ftp://maps.app.goo.gl/x", "https://google.com.evil.example/x", "not a url"):
        assert M.resolve(bad)[0] is None
    assert "evil.example" not in hit


def test_the_map_view_inside_a_page_is_not_a_pin():  # Google's page starts at its own default view (the middle of Chennai), not at the place
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text='<meta content="https://maps.google.com/maps/api/staticmap?center=12.7%2C80.2&zoom=15">')),
                     follow_redirects=False)
    assert M.resolve("https://maps.app.goo.gl/abc", c) == (None, "The link opened but showed no exact location")


def test_square_yards_are_read():
    assert F.parse_extent("Sir 4000 sq yard Commercial land for JV") == 36000
    assert F.parse_extent("200 yards plot") == 1800 and F.parse_extent("500 sqyd") == 4500
    assert F.extent_to_sqft(4000, "sqyd") == 36000.0 and F.extent_to_sqft(4000, "sq yard") == 36000.0
    assert F.parse_extent("2400 sq.ft") == 2400 and F.parse_extent("2400 sq ft plot") == 2400 and F.parse_extent("1000 sq m") == pytest.approx(10763.9, abs=1)


def test_a_dropped_connection_is_retried_then_reported():
    calls = []

    def flaky(req: httpx.Request):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ConnectError("boom")
        return httpx.Response(302, headers={"location": LONG}) if req.url.host == "maps.app.goo.gl" else httpx.Response(200, text="x")

    c = httpx.Client(transport=httpx.MockTransport(flaky), follow_redirects=False)
    pin, why = M.resolve("https://maps.app.goo.gl/abc", c, tries=3, wait=0)
    assert pin is not None and pin.lat == 12.62511 and len(calls) == 3
    calls.clear()
    dead = httpx.Client(transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("slow"))), follow_redirects=False)
    assert M.resolve("https://maps.app.goo.gl/abc", dead, tries=2, wait=0) == (None, "Could not open the link (ConnectTimeout)")


# ------------------------------------------------------------------ goo.gl blocked by an ISP, and links that are not map pins
def test_goo_gl_is_fetched_by_the_address_googles_dns_gives(monkeypatch):
    seen = []
    monkeypatch.setattr(M, "doh_lookup", lambda host: "142.250.66.14")

    def handler(req: httpx.Request):
        seen.append((req.url.host, req.headers.get("host"), req.extensions.get("sni_hostname")))
        return httpx.Response(302, headers={"location": LONG})

    c = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    pin, why = M.resolve("https://goo.gl/maps/5PoB1A5cdtZpo6oG7?g_st=aw", c)
    assert pin is not None and pin.lat == 12.62511 and why == ""
    assert seen == [("142.250.66.14", "goo.gl", "goo.gl")]  # connected by address, but spoke to (and was checked as) goo.gl


def test_if_googles_dns_cannot_be_reached_the_normal_way_is_tried(monkeypatch):
    monkeypatch.setattr(M, "doh_lookup", lambda host: None)
    seen = []

    def handler(req: httpx.Request):
        seen.append(req.url.host)
        return httpx.Response(302, headers={"location": LONG})

    c = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    assert M.resolve("https://goo.gl/maps/abc", c)[0] is not None and seen == ["goo.gl"]


def test_other_hosts_never_go_through_the_dns_fallback(monkeypatch):
    def boom(host):
        raise AssertionError("must not be asked")

    monkeypatch.setattr(M, "doh_lookup", boom)
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": LONG})), follow_redirects=False)
    assert M.resolve("https://maps.app.goo.gl/abc", c)[0] is not None


def test_the_dns_answer_is_read_cached_and_only_an_address_is_accepted(monkeypatch):
    calls = []

    class R:
        def __init__(self, data):
            self.data = data

        def json(self):
            return self.data

    answers = iter([R({"Answer": [{"type": 5, "data": "alias.example."}, {"type": 1, "data": "142.250.66.14"}]}), R({"Answer": [{"type": 1, "data": "not-an-ip"}]})])
    monkeypatch.setattr(M.httpx, "get", lambda *a, **k: (calls.append(k["params"]), next(answers))[1])
    M._doh_cache.clear()
    assert M.doh_lookup("goo.gl") == "142.250.66.14" and M.doh_lookup("goo.gl") == "142.250.66.14" and len(calls) == 1  # asked once, then remembered
    M._doh_cache.clear()
    assert M.doh_lookup("goo.gl") is None  # a junk answer is refused
    monkeypatch.setattr(M.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    M._doh_cache.clear()
    assert M.doh_lookup("goo.gl") is None


def test_a_share_or_business_page_link_is_not_a_pin_and_is_said_so_without_any_network():
    c = httpx.Client(transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(AssertionError("no network for these"))))
    for u in ("https://share.google/rvNmguRQ0agLfEGps", "https://g.page/some-business"):
        pin, why = M.resolve(u, c)
        assert pin is None and why.startswith(M.NOT_A_PIN) and "location pin" in why
    assert M.find_links("see https://share.google/abc123 thanks") == ["https://share.google/abc123"]
    assert M.pin_for("pin https://share.google/abc123", c)[2].startswith(M.NOT_A_PIN)
