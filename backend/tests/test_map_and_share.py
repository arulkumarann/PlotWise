"""Layout locations (letters, map links), Excel 2 for all leads, and the public links to both Excels. Made-up data throughout."""
import io
from datetime import date, datetime

import openpyxl
import pytest

from app.config import env
from app.db import SessionLocal
from app.models import Analysis, ECEntry, Layout, Lead
from app.routers import share
from app.services import final_excel
from app.services.excel_export import mark, maps_url


@pytest.fixture(autouse=True)
def fresh_files():
    share._built.clear()
    yield
    share._built.clear()


def seed(n: int, cls: str, archived: bool = False, metrics: bool = True, name: str = "", **lead):
    aid = f"an{n}"
    m = {"units": {"2026-Q2": n + 1}, "ppsf": {"2026-Q2": 1500 + n}, "total_sold": n + 1, "last_sale": "2026-05-04"} if metrics else {}
    with SessionLocal() as db:
        db.add(Analysis(id=aid, name=f"Lead {n}", status="review" if metrics else "running", subject_lat=12.5 + n / 100, subject_lon=80.1, radius_km=10))
        db.flush()
        db.add(Layout(id=f"s{n}", analysis_id=aid, project_name="The land", role="subject", sort=0, lat=12.5, lon=80.1, metrics=m))
        db.add(Layout(id=f"x{n}", analysis_id=aid, project_name=f"Near {n}", sort=1, lat=12.51, lon=80.12, distance_km=1.4, village="Testur", metrics=m,
                      provenance={"launched_units": {"source": "rera"}}))
        db.add(Layout(id=f"o{n}", analysis_id=aid, project_name=f"Off {n}", sort=2, lat=12.52, lon=80.13, enabled=False, metrics=m))
        db.add(Layout(id=f"y{n}", analysis_id=aid, project_name=f"Typed {n}", sort=3, metrics=m))
        db.add(ECEntry(analysis_id=aid, layout_id=f"x{n}", serial=1, doc_no="1/2026", reg_date=date(2026, 5, 4), nature="Sale", claimants=["Buyer A"], is_first_sale=True))
        db.add(ECEntry(analysis_id=aid, layout_id=f"x{n}", serial=2, doc_no="2/2026", reg_date=date(2026, 5, 5), nature="Mortgage", is_first_sale=False))
        L = Lead(**{**dict(contact=f"91900000004{n}", mediator_name=name or f"Broker {n}", mobile=f"900000004{n}", deal_type="OR", land_details="Testur main road",
                           ask_per_sqft=2250, lead_class=cls, analysis_id=aid, archived=archived, last_msg_at=datetime(2026, 12, n + 1),
                           class_metrics={"bench": {"market_ppsf": 2871}}), **lead})
        db.add(L)
        db.commit()
        return L.id


def book(data: bytes):
    return openpyxl.load_workbook(io.BytesIO(data))


def test_letters_and_links():
    assert [mark(i) for i in (0, 1, 25, 26)] == ["A", "B", "Z", "AA"]
    assert maps_url(12.5, 80.1) == "https://www.google.com/maps?q=12.500000,80.100000" and maps_url(None, 80.1) == ""


def test_lead_page_gets_the_position_of_every_layout(client):
    lays = client.get(f"/api/leads/{seed(1, 'good')}").json()["analysis"]["layouts"]
    at = {l["name"]: (l["lat"], l["lon"]) for l in lays}
    assert at == {"The land": (12.5, 80.1), "Near 1": (12.51, 80.12), "Typed 1": (None, None)}


def test_one_analysis_excel_has_letters_and_locations(client):
    seed(1, "good")
    wb = book(client.get("/api/analyses/an1/export.xlsx").content)
    ws = wb.worksheets[0]
    assert [ws.cell(r, 1).value for r in (3, 4)] == ["A", "B"] and [ws.cell(r, 3).value for r in (3, 4)] == ["Near 1", "Typed 1"]
    assert ws["C3"].hyperlink.target == maps_url(12.51, 80.12) and ws["C4"].hyperlink is None
    loc = [[c.value for c in r] for r in wb["Locations"].iter_rows(min_row=2)]
    assert loc[0][:2] == ["Lead", "Subject land"] and loc[0][5] == maps_url(12.51, 80.1)
    assert loc[1] == ["A", "Near 1", 1.4, 12.51, 80.12, maps_url(12.51, 80.12)] and loc[2][0] == "B" and loc[2][5] == "No location known"
    assert wb["EC entries"].max_row == 3  # its own file keeps every EC row


def test_final_excel_has_every_analysed_lead_best_first(client):
    seed(1, "bad")
    seed(2, "good")
    seed(3, "")
    seed(4, "good", archived=True)
    seed(5, "mid", metrics=False)  # still running for the first time: nothing to show
    r = client.get("/api/leads/final.xlsx")
    assert r.status_code == 200 and "PlotWise-final-" in r.headers["content-disposition"]
    wb = book(r.content)
    ws = wb.worksheets[0]
    b = [ws.cell(i, 2).value for i in range(3, ws.max_row + 1)]
    bands = [v for v in b if v and "|" in v]
    assert [v.split(" | ")[0] for v in bands] == ["1. Broker 2", "2. Broker 1", "3. Broker 3"]
    assert "9000000042" in bands[0] and "asks INR 2,250 per sqft" in bands[0] and "plots nearby INR 2,871 per sqft" in bands[0] and bands[0].endswith("Good")
    assert ws["B3"].fill.fgColor.rgb.endswith("A8E6A1") and ws["B3"].hyperlink.target == maps_url(12.52, 80.1)
    assert [(ws.cell(i, 1).value, ws.cell(i, 3).value) for i in (4, 5)] == [("A", "Near 2"), ("B", "Typed 2")]
    q = next(c for c in range(1, ws.max_column + 1) if ws.cell(2, c).value == "Q2-2026")
    assert ws.cell(4, q).value == 3 and ws.cell(7, q).value == 2
    sold = [[c.value for c in row] for row in wb["Plots sold (EC)"].iter_rows(min_row=2)]
    assert len(sold) == 3 and sold[0][1] == "Near 2" and sold[0][8] == "Buyer A"  # counted sales only, with the names
    assert {row[2].value for row in wb["Locations"].iter_rows(min_row=2)} == {"Near 1", "Near 2", "Near 3", "Typed 1", "Typed 2", "Typed 3"} | set(bands)


def test_final_excel_without_any_analysis_still_opens(client):
    ws = book(client.get("/api/leads/final.xlsx").content).worksheets[0]
    assert ws["B3"].value == "No lead has been analysed yet"


def test_text_from_a_chat_is_never_a_formula(client):
    seed(1, "good", name="=HYPERLINK(\"http://x\")", land_details="=> 2 acres\x07")
    for path in ("/api/leads/export.xlsx", "/api/leads/final.xlsx"):
        if path.endswith("export.xlsx"):
            with SessionLocal() as db:  # control characters are a different matter: the lead sheet never gets them from the reader
                L = db.query(Lead).one()
                L.land_details = "=> 2 acres"
                db.commit()
        for ws in book(client.get(path).content).worksheets:
            assert not [c.coordinate for row in ws.iter_rows() for c in row if c.data_type == "f"], path


def test_public_links_open_without_login_and_can_be_renewed_or_turned_off(client, monkeypatch):
    seed(1, "good")
    monkeypatch.setattr(env(), "auth_user", "tester")
    monkeypatch.setattr(env(), "auth_password", "made-up-pass")
    assert client.get("/api/share").status_code == 401 and client.get("/api/leads/final.xlsx").status_code == 401
    assert client.post("/api/share/leads").status_code == 401 and client.delete("/api/share/leads").status_code == 401
    tok = client.post("/api/auth/login", json={"username": "tester", "password": "made-up-pass"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    d = client.get("/api/share", headers=h).json()
    assert [x["kind"] for x in d["links"]] == ["leads", "final"] and d["leads"] == 1 and d["analysed"] == 1
    paths = {x["kind"]: x["path"] for x in d["links"]}
    assert client.get("/api/share", headers=h).json()["links"] == d["links"]  # asking again does not change them

    r = client.get(paths["leads"])
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store" and "noindex" in r.headers["x-robots-tag"]
    assert "PlotWise-leads.xlsx" in r.headers["content-disposition"] and book(r.content)["Leads"]["B2"].value == "9000000041"
    assert book(client.get(paths["final"]).content).worksheets[0]["C4"].value == "Near 1"

    # a link opens its own file and nothing else
    lt = paths["leads"].split("/")[3]
    assert len(lt) >= 32
    for bad in (f"/api/public/{lt}/PlotWise-final.xlsx", f"/api/public/{lt[:-1]}x/PlotWise-leads.xlsx", "/api/public/x/PlotWise-leads.xlsx"):
        assert client.get(bad).status_code == 404
    assert client.get("/api/leads", params={"token": lt}).status_code == 401

    new = client.post("/api/share/leads", headers=h).json()
    assert new["path"] != paths["leads"] and client.get(paths["leads"]).status_code == 404 and client.get(new["path"]).status_code == 200
    off = client.delete("/api/share/leads", headers=h).json()
    assert off["enabled"] is False and off["path"] == "" and client.get(new["path"]).status_code == 404
    empty = client.get("/api/public//PlotWise-leads.xlsx")  # a link that is off has an empty address: that must never open the file
    assert "spreadsheet" not in empty.headers["content-type"]
    assert client.get("/api/share", headers=h).json()["links"][0]["enabled"] is False  # stays off
    assert client.get(paths["final"]).status_code == 200  # the other link is untouched
    assert client.post("/api/share/other", headers=h).status_code == 404


def test_reset_settings_keeps_the_links(client):
    before = client.get("/api/share").json()["links"]
    client.post("/api/settings/reset")
    assert client.get("/api/share").json()["links"] == before


def test_a_public_link_does_not_rebuild_the_file_on_every_hit(client, monkeypatch):
    seed(1, "good")
    path = next(x["path"] for x in client.get("/api/share").json()["links"] if x["kind"] == "final")
    n = []
    real = final_excel.build
    monkeypatch.setattr(final_excel, "build", lambda: n.append(1) or real())
    assert [client.get(path).status_code for _ in range(4)] == [200] * 4 and len(n) == 1
    share._built["final"] = (share._built["final"][0] - share.KEEP_S - 1, share._built["final"][1])
    client.get(path)
    assert len(n) == 2
