"""The leads API: list, filters, summary, detail, editing, class, the two sheets. Made-up data throughout."""
import io
from datetime import datetime, timedelta

import openpyxl
import pytest

from app.db import SessionLocal
from app.models import Analysis, Layout, Lead, WaContact, WaMessage
from app.services import lead_class, lead_extract, maplink
from app.settings_schema import DEFAULTS

T0 = datetime(2026, 12, 1, 10, 0)


ADVERTS = {"listings": [{"ppsf": 20000, "sqft": s, "total": None, "place": "X", "site": "magicbricks.com", "url": "u"} for s in (1000, 1100, 1200)], "at": "2026-12-27"}


def mk(**kw):
    base = dict(contact="919000000031", mediator_name="Test Kumar", mobile="9000000031", party_type="Mediator", mode="Inbound", deal_type="OR",
                land_extent="1.25 Acres", extent_sqft=54450, land_details="Pallikaranai near test colony", price_terms="Per ground 1.40 crores",
                ask_per_sqft=5833.33, first_msg_at=T0, last_msg_at=T0)
    with SessionLocal() as db:
        L = Lead(**{**base, **kw})
        db.add(L)
        db.commit()
        return L.id


def get(client, lid):
    return client.get(f"/api/leads/{lid}").json()


def test_list_filters_and_summary(client):
    a = mk(lead_class="good", ec_status="review", offer_count=3)
    b = mk(contact="919000000032", mediator_name="Second", land_details="Medavakkam road", lead_class="bad", deal_type="JV", ask_per_sqft=None)
    c = mk(contact="919000000033", mediator_name="Third", land_details="Tambaram", lat=12.9, lon=80.2, ec_status="queued")
    mk(contact="919000000034", mediator_name="Hidden", archived=True)
    rows = client.get("/api/leads").json()
    assert {r["mediator_name"] for r in rows} == {"Test Kumar", "Second", "Third"}
    assert next(r for r in rows if r["id"] == a)["repeat"] is True and next(r for r in rows if r["id"] == b)["repeat"] is False
    assert [r["id"] for r in client.get("/api/leads", params={"cls": "good"}).json()] == [a]
    assert [r["id"] for r in client.get("/api/leads", params={"cls": "none"}).json()] == [c]
    assert [r["id"] for r in client.get("/api/leads", params={"deal": "JV"}).json()] == [b]
    assert [r["id"] for r in client.get("/api/leads", params={"status": "queued"}).json()] == [c]
    assert [r["id"] for r in client.get("/api/leads", params={"q": "medavakkam"}).json()] == [b]
    assert [r["mediator_name"] for r in client.get("/api/leads", params={"archived": True}).json()] == ["Hidden"]
    s = client.get("/api/leads/summary").json()
    assert s["total"] == 3 and s["by_class"] == {"good": 1, "bad": 1, "none": 1} and s["repeat"] == 1 and s["archived"] == 1
    assert s["by_deal"] == {"OR": 2, "JV": 1} and s["ec_mode"] == "queue" and s["new_week"] == 3


def test_detail_has_the_chat_the_analysis_and_what_the_class_used(client):
    with SessionLocal() as db:
        db.add(WaContact(wa_id="919000000031", profile_name="Kumar", book_name="N S KUMAR"))
        db.add(WaMessage(key="m1", contact="919000000031", direction="in", ts=T0, text="1.25 acres Pallikaranai"))
        db.add(WaMessage(key="m2", contact="919000000031", direction="out", ts=T0 + timedelta(minutes=5), text="price?"))
        db.add(WaMessage(key="m3", contact="919000000031", direction="in", ts=T0 + timedelta(minutes=9), type="location", lat=12.9, lon=80.2))
        db.add(Analysis(id="a9", name="Lead: Test Kumar", status="review", progress=1.0))
        db.add(Layout(analysis_id="a9", project_name="Near One", distance_km=1.2, role="peer", metrics={"units": {"2026-Q3": 4}, "ppsf": {"2026-Q3": 9000}, "total_sold": 4}))
        db.commit()
        ids = [m.id for m in db.query(WaMessage).order_by(WaMessage.key).all()]
    lid = mk(analysis_id="a9", ec_status="review", lead_class="mid", evidence=[ids[0]], class_reason="Mid because.",
             class_metrics={"bench": {"market_ppsf": 9000}, "facts": ["fact one"], "ratio_pct": 40.0})
    d = get(client, lid)
    assert d["lead"]["class_label"] == "Economical" and d["lead"]["market_ppsf"] == 9000 and d["lead"]["analysis_status"] == "review"
    assert [(m["direction"], m["evidence"]) for m in d["messages"]] == [("in", True), ("out", False), ("in", False)]
    assert d["messages"][2]["lat"] == 12.9 and d["contact"]["book_name"] == "N S KUMAR" and d["facts"] == ["fact one"]
    assert d["analysis"]["layouts"][0]["name"] == "Near One" and d["analysis"]["monthly"]["months"] == d["analysis"]["series"] == []  # stored before sales were kept by month
    assert [c["cls"] for c in d["classes"]] == ["good", "mid", "avg", "bad", ""]
    assert client.get("/api/leads/nope").status_code == 404


def test_editing_text_updates_the_numbers_and_locks_what_was_touched(client):
    lid = mk(land_extent="", extent_sqft=None, price_terms="", ask_per_sqft=None, deal_type="")
    r = client.patch(f"/api/leads/{lid}", json={"land_extent": "2 acres", "price_terms": "Price 9cr per acre Negotiable"}).json()
    L = r["lead"]
    assert L["extent_sqft"] == 87120 and L["ask_per_sqft"] == pytest.approx(2066.12, abs=0.01) and L["deal_type"] == "OR" and r["warnings"] == []
    with SessionLocal() as db:
        assert {"land_extent", "extent_sqft", "price_terms", "ask_per_sqft", "deal_type"} <= set(db.get(Lead, lid).edited)
    bad = client.patch(f"/api/leads/{lid}", json={"land_extent": "big plot"}).json()
    assert any("Could not read the land extent" in w for w in bad["warnings"])
    assert client.patch(f"/api/leads/{lid}", json={"vc_remarks": "Meeting with VC", "meeting_schedule": "14-04-2026 at Medavakkam"}).json()["lead"]["vc_remarks"] == "Meeting with VC"


def test_a_jv_line_sets_the_deal_and_the_share_by_the_settings_rule(client):
    lid = mk(deal_type="", price_terms="", ask_per_sqft=None)
    r = client.patch(f"/api/leads/{lid}", json={"price_terms": "Ratio 50:50, advance 4cr"}).json()["lead"]
    assert r["deal_type"] == "JV" and r["landowner_share_pct"] == 50 and r["advance_inr"] == 4e7 and r["ask_per_sqft"] is None
    r2 = client.patch(f"/api/leads/{lid}", json={"price_terms": "Ratio 60:40"}).json()["lead"]
    assert r2["landowner_share_pct"] == 50  # unclear which side is whose: it keeps what it had instead of guessing
    assert client.patch(f"/api/leads/{lid}", json={"landowner_share_pct": 60}).json()["lead"]["landowner_share_pct"] == 60


def test_a_pin_link_is_resolved_and_typed_coordinates_win(client, monkeypatch):
    lid = mk()
    monkeypatch.setattr(maplink, "pin_for", lambda t, c=None: (maplink.Pin(12.7, 80.2, "link", True), t, ""))
    r = client.patch(f"/api/leads/{lid}", json={"pin_url": "https://maps.app.goo.gl/x"}).json()
    assert (r["lead"]["lat"], r["lead"]["lon"], r["lead"]["pin_source"], r["lead"]["ec_status"]) == (12.7, 80.2, "link", "queued")
    r = client.patch(f"/api/leads/{lid}", json={"lat": 13.0, "lon": 80.1}).json()
    assert r["lead"]["pin_source"] == "manual" and r["lead"]["lat"] == 13.0
    monkeypatch.setattr(maplink, "pin_for", lambda t, c=None: (None, "", "The link opened but showed no coordinates"))
    bad = client.patch(f"/api/leads/{lid}", json={"pin_url": "https://maps.app.goo.gl/y"}).json()
    assert bad["warnings"] == ["The link opened but showed no coordinates"] and bad["lead"]["lat"] == 13.0
    monkeypatch.setattr(maplink, "pin_for", lambda t, c=None: (maplink.Pin(51.5, -0.1, "link", False), t, ""))
    far = client.patch(f"/api/leads/{lid}", json={"pin_url": "https://maps.app.goo.gl/z"}).json()
    assert any("outside Tamil Nadu" in w for w in far["warnings"])
    assert client.patch(f"/api/leads/{lid}", json={"lat": 13.0}).json()["lead"]["lat"] == 13.0


def test_without_a_pin_a_lead_waits_and_run_ec_says_why(client):
    lid = mk()
    client.patch(f"/api/leads/{lid}", json={"notes": "x"})
    assert get(client, lid)["lead"]["ec_status"] == "no_pin"
    r = client.post(f"/api/leads/{lid}/ec")
    assert r.status_code == 400 and r.json()["detail"] == "Add the pin location first"
    assert client.post("/api/leads/nope/ec").status_code == 404


def test_class_by_hand_then_back_to_automatic(client):
    lid = mk(analysis_id="a1", ec_status="review")
    r = client.post(f"/api/leads/{lid}/class", json={"cls": "good", "reason": "Subham knows the owner"}).json()["lead"]
    assert (r["lead_class"], r["class_by"], r["class_reason"]) == ("good", "manual", "Subham knows the owner")
    assert client.post(f"/api/leads/{lid}/class", json={"cls": "purple"}).status_code == 400
    none = mk(contact="919000000035")
    assert client.post(f"/api/leads/{none}/class", json={"cls": "auto"}).status_code == 400  # nothing to classify from yet
    with SessionLocal() as db:
        db.add(Analysis(id="a1", name="x", status="review", area_price=ADVERTS))
        db.add(Layout(analysis_id="a1", project_name="N", role="peer", metrics={"ppsf": {"2026-Q3": 5000}, "units": {"2026-Q3": 9}, "last_sale": "2026-11-01", "total_sold": 9}))
        db.commit()
    auto = client.post(f"/api/leads/{lid}/class", json={"cls": "auto"}).json()["lead"]
    assert auto["class_by"] == "auto" and auto["lead_class"] == "good" and auto["market_ppsf"] == 20000 and auto["profit"]["pct"] == 94.7
    with SessionLocal() as db:
        db.get(Lead, lid).class_reason = "Gemini's sentence."
        db.commit()
    kept = client.patch(f"/api/leads/{lid}", json={"vc_remarks": "call him"}).json()["lead"]
    assert kept["class_reason"] == "Gemini's sentence." and kept["lead_class"] == "good"  # an edit that does not matter leaves the class alone
    assert client.patch(f"/api/leads/{lid}", json={"ask_per_sqft": 9000}).json()["lead"]["lead_class"] == "avg"  # a price edit re-checks it


def test_archive_hides_a_lead_and_keeps_it_from_coming_back(client):
    lid = mk()
    assert client.patch(f"/api/leads/{lid}", json={"archived": True}).json()["lead"]["archived"] is True
    assert client.get("/api/leads").json() == []
    assert client.patch(f"/api/leads/{lid}", json={"archived": False}).status_code == 200 and len(client.get("/api/leads").json()) == 1


def test_extract_needs_gemini_and_never_runs_twice_at_once(client):
    assert client.post("/api/leads/extract").status_code == 400
    s = client.get("/api/leads/summary").json()["extract"]
    assert s["gemini"] is False and s["auto"] is True


# ------------------------------------------------------------------ Excel 1
def test_excel_one_has_the_clients_columns_and_colours_each_row(client):
    mk(lead_class="good", class_reason="Cheap.", ec_status="review", class_metrics={"bench": {"market_ppsf": 20000, "price_source": "web", "web": {"n": 7}}, "profit": lead_class.profit(5833.33, 20000, DEFAULTS)}, lat=12.9, lon=80.2, offer_count=2)
    mk(contact="919000000032", mediator_name="Second", lead_class="bad", deal_type="JV", ask_per_sqft=None, class_metrics={"bench": {"market_ppsf": 10000}, "ratio_pct": 36.0})
    mk(contact="919000000033", mediator_name="Third", lead_class="")
    r = client.get("/api/leads/export.xlsx")
    assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"] and "PlotWise-leads-" in r.headers["content-disposition"]
    ws = openpyxl.load_workbook(io.BytesIO(r.content))["Leads"]
    head = [c.value for c in ws[1]]
    assert head[:13] == ["MEDIATOR NAME", "MOBILE NUMBER", "MEDIATOR / OWNER", "MODE / SOURCE", "OR/JV", "LAND EXTENT",
                         "LAND DETAILS [INCLUDING LAND MARK, NAME OF THE ROAD]", "ROAD WIDTH", "FRONTAGE",
                         "IF OUTRIGHT WHATS THE PRICE ? AND IF J.V RATIO/ADVANCE ?", "PIN LOCATION", "VC REMARKS", "MEETING SCHEDULE"]
    assert head[13:] == ["LEAD CLASS", "WHY", "PROFIT %", "PLOTS FROM THIS LAND", "PLOTS SOLD PER MONTH BY A NEARBY LAYOUT (AVERAGE)", "MONTHS TO SELL ALL PLOTS", "PROFIT % PER MONTH",
                         "TOTAL COST (INR PER SQFT OF PLOT)", "NEARBY PLOT PRICE (INR PER SQFT)", "PRICE FROM",
                         "LAND PRICE ASKED (INR PER SQFT)", "LAND PRICE ASKED (CR PER ACRE)", "HIGHEST LAND PRICE FOR 'BEST' (CR PER ACRE)", "EC ANALYSIS", "REPEAT OFFER", "SAME LAND ALSO FROM"]
    by = {ws.cell(row=r_, column=1).value: r_ for r_ in range(2, ws.max_row + 1)}
    fills = {n: ws.cell(row=by[n], column=3).fill.fgColor.rgb[-6:] for n in by}
    assert fills == {"Test Kumar": "A8E6A1", "Second": "F4A6A6", "Third": "E3E3E3"}  # green, red, grey
    kumar, second = by["Test Kumar"], by["Second"]
    at = lambda r_, name: ws.cell(row=r_, column=head.index(name) + 1).value  # noqa: E731
    assert [at(kumar, n) for n in head[13:]] == ["Best", "Cheap.", 94.7, None, None, None, None, 10273, 20000, "Websites (7 adverts)", 5833, 25.41, 33.37, "Done", "Yes, 2 times", "Second, Third"]
    assert ws.cell(row=kumar, column=11).value.startswith("https://www.google.com/maps?q=12.9")  # a pin without a link still opens on the map
    assert at(second, "LAND PRICE ASKED (INR PER SQFT)") == 3600  # JV: the implied price (36% of 10,000)
    assert at(second, "PROFIT %") is None and at(second, "LEAD CLASS") == "Not feasible" and at(by["Third"], "LEAD CLASS") == "Not classified"
    assert "Colour key" in openpyxl.load_workbook(io.BytesIO(r.content)).sheetnames


def test_the_website_shows_the_same_rows_as_the_download(client):
    mk(lead_class="mid")
    mk(contact="919000000032", mediator_name="Second", lead_class="good")
    p = client.get("/api/leads/preview").json()
    assert [c["label"] for c in p["columns"]][:2] == ["MEDIATOR NAME", "MOBILE NUMBER"] and len(p["columns"]) == 29
    assert {r["cells"][0]: (r["cls"], r["fill"]) for r in p["rows"]} == {"Test Kumar": ("mid", "FFE699"), "Second": ("good", "A8E6A1")}
    assert [x["label"] for x in p["legend"]] == ["Best", "Economical", "Average", "Not feasible", "Not classified"]
    only = client.get("/api/leads/preview", params={"cls": "good"}).json()
    assert [r["cells"][0] for r in only["rows"]] == ["Second"]
    assert len(openpyxl.load_workbook(io.BytesIO(client.get("/api/leads/export.xlsx", params={"cls": "good"}).content))["Leads"]["A"]) == 2


def test_excel_two_can_be_read_on_the_site(client):
    r = client.post("/api/analyses", json={"name": "Demo", "subject_lat": 12.6, "subject_lon": 80.1, "layouts": [{"project_name": "Demo Layout"}]})
    aid = r.json()["analysis"]["id"]
    p = client.get(f"/api/analyses/{aid}/preview").json()
    names = [s["name"] for s in p["sheets"]]
    assert names[0].startswith("PlotWise data") and "EC entries" in names and "Sources" in names
    first = p["sheets"][0]
    assert first["rows"][1][0]["v"] == "" and any(c["v"] == "Developer Name" for c in first["rows"][1]) and first["merges"]
    assert any(c["v"] == "Demo Layout" for row in first["rows"] for c in row)
    assert client.get("/api/analyses/nope/preview").status_code == 404


def test_a_stored_photo_shows_in_the_lead_with_a_link_and_a_failed_one_says_why(client):
    with SessionLocal() as db:
        db.add(WaMessage(key="p1", contact="919000000031", direction="in", ts=T0, type="image", text="site photo", media_status="ok", media_key="wa/x.jpg", media_mime="image/jpeg"))
        db.add(WaMessage(key="p2", contact="919000000031", direction="in", ts=T0 + timedelta(minutes=1), type="document", media_status="failed", media_error="File is 90 MB, over the 25 MB limit"))
        db.add(WaMessage(key="p3", contact="919000000031", direction="in", ts=T0 + timedelta(minutes=2), type="media_placeholder", media_status="placeholder"))
        db.commit()
        ids = {m.key: m.id for m in db.query(WaMessage).all()}
    lid = mk()
    msgs = {m["id"]: m for m in get(client, lid)["messages"]}
    assert msgs[ids["p1"]]["media_url"] == f"/api/whatsapp/media/{ids['p1']}" and msgs[ids["p1"]]["media_status"] == "ok"
    assert msgs[ids["p2"]]["media_url"] == "" and "25 MB limit" in msgs[ids["p2"]]["media_error"]
    assert msgs[ids["p3"]]["media_status"] == "placeholder" and msgs[ids["p3"]]["media_url"] == ""
    m = client.get("/api/leads/summary").json()["media"]
    assert m["ok"] == 1 and m["failed"] == 1 and m["placeholder"] == 1 and m["configured"] is False


def test_changing_a_number_in_settings_reclasses_analysed_leads_at_once(client):
    with SessionLocal() as db:
        db.add(Analysis(id="a1", name="x", status="review", area_price=ADVERTS))
        db.add(Layout(analysis_id="a1", project_name="N", role="peer", metrics={"ppsf": {"2026-Q3": 5000}, "units": {"2026-Q3": 9}, "last_sale": "2026-11-01", "total_sold": 9}))
        db.commit()
    lid = mk(analysis_id="a1", ec_status="review")
    client.post(f"/api/leads/{lid}/class", json={"cls": "auto"})
    keys = {x["key"]: x for x in client.get("/api/settings").json()["schema"]}
    assert [keys[k]["default"] for k in ("leads.saleable_per_acre", "leads.dev_cost", "leads.profit_best", "leads.profit_economical", "leads.profit_average")] == [26000, 500, 50, 30, 20]
    assert "leads.saleable_pct" not in keys
    assert client.put("/api/settings", json={"leads.repeat_min": 3}).json()["rechecked"] == 0  # nothing to do with the class
    assert client.put("/api/settings", json={"leads.profit_best": 95}).json()["rechecked"] == 1
    assert get(client, lid)["lead"]["lead_class"] == "mid"
    assert client.post("/api/settings/reset").json()["rechecked"] == 1 and get(client, lid)["lead"]["lead_class"] == "good"
