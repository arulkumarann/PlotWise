from datetime import date

import pytest

from app.db import SessionLocal
from app.models import ReraProject
from app.services import tnrera as T

PIN = (12.6251, 80.1403)


@pytest.fixture()
def db(client):
    with SessionLocal() as s:
        yield s


def add(db, reg, lat, lon, village="Karanai", taluk="Thiruporur", district="Chengalpattu"):
    db.add(ReraProject(reg_no=reg, reg_date=date(2020, 1, 1), project_name=f"LAYOUT {reg}", name_norm=reg.lower(), plots=20, lat=lat, lon=lon,
                       village=village, taluk=taluk, district=district))


@pytest.fixture()
def village(db):
    for i in range(6):
        add(db, f"K{i}", 12.6212 + i * 0.0031, 80.1387 + i * 0.0017)
    db.commit()
    return db


def test_locations_that_cannot_be_right_are_found(village):
    db = village
    add(db, "ZERO", 1.0, 1.0), add(db, "ROUGH", 12.6, 80.1), add(db, "SWAPPED", 80.1391, 12.6233)
    add(db, "OTHER-TOWN", 11.203502, 77.724444)  # says Karanai, but the point is 300 km away
    add(db, "NEAR", 12.6643, 80.1512, village="Karanai Village", taluk="THIRUPORUR TALUK")  # 5 km away: a big village, spelled differently
    db.commit()
    assert T.wrong_locations(db) == {"ZERO", "ROUGH", "SWAPPED", "OTHER-TOWN"}


def test_without_enough_layouts_in_the_village_the_taluk_and_then_the_district_decide(village):
    db = village
    add(db, "T1", 12.7011, 80.1822, village="Kelambakkam"), add(db, "T2", 12.5512, 80.1033, village="Manamathi")
    add(db, "T-BAD", 12.2311, 79.9112, village="Paiyanur")  # its taluk is 50 km away
    add(db, "D-OK", 12.4231, 79.8112, village="X", taluk="Madurantakam")  # another taluk of the district
    add(db, "D-BAD", 10.7311, 79.1112, village="Y", taluk="Cheyyur")
    db.commit()
    assert T.wrong_locations(db) == {"T-BAD", "D-BAD"}


def test_a_village_whose_layouts_disagree_proves_nothing_and_its_taluk_decides(village):
    db = village
    # half of this village was typed as 12.54 for 12 deg 54 min: the correct half must not be blamed for it
    add(db, "R1", 12.7091, 80.2352, village="Karapakkam"), add(db, "R2", 12.7101, 80.2345, village="Karapakkam")
    add(db, "W1", 12.2541, 80.1412, village="Karapakkam"), add(db, "W2", 12.2551, 80.1413, village="Karapakkam")
    db.commit()
    assert T.wrong_locations(db) == {"W1", "W2"}


def test_a_layout_with_nothing_to_compare_it_with_is_kept(village):
    add(village, "BLANK", 10.1234, 78.4321, village="", taluk="", district=""), add(village, "ALONE", 9.1234, 77.4321, "Z", "Zt", "Zd")
    village.commit()
    assert T.wrong_locations(village) == set()


def test_the_next_nearest_layout_takes_the_place_of_a_wrong_one(village):
    db = village
    for i in range(6):
        add(db, f"E{i}", 11.3412 + i * 0.002, 77.7171 + i * 0.001, village="Thindal", taluk="Erode", district="Erode")
    add(db, "INTRUDER", 12.6252, 80.1404, village="Thindal", taluk="Erode", district="Erode")  # right beside the pin, but it is an Erode layout
    db.commit()
    rules = dict(min_age_months=0, min_plots=0, max_layouts=3, one_per_location=True)
    before = T.suggest(T.nearby(db, *PIN, 10), **rules)
    after = T.suggest(T.nearby(db, *PIN, 10, skip=T.wrong_locations(db)), **rules)
    assert "INTRUDER" in before and "INTRUDER" not in after and len(before) == len(after) == 3


def test_the_site_and_the_leads_both_skip_them_and_it_can_be_switched_off(client, village):
    db = village
    add(db, "FAR", 12.6253, 80.1405, village="Thindal", taluk="Erode", district="Erode")
    for i in range(6):
        add(db, f"E{i}", 11.3412 + i * 0.002, 77.7171 + i * 0.001, village="Thindal", taluk="Erode", district="Erode")
    db.commit()
    names = lambda: {r["reg_no"] for r in client.get("/api/rera/nearby", params={"lat": PIN[0], "lon": PIN[1], "radius": 10}).json()}
    assert "FAR" not in names() and "K0" in names()
    client.put("/api/settings", json={"nearby.skip_wrong_location": False})
    assert "FAR" in names()
