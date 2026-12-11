import pytest

from app.services.tnrera import clean_name

REAL = [  # straight from the TNRERA list
    ("PARIMAL GARDEN Registration of Layout for House sites with 11 Plots comprised in S.No. 233/1A1, 235/1,2A & 235/3A, Thaiyur A Village", "PARIMAL GARDEN"),
    ("NAMMAZHVAR THOTTAM - II Layout of house sites with 70 Plots including EWS Plots + Owners use plot comprised in Survey Nos.995/1", "NAMMAZHVAR THOTTAM - II"),
    ("NAMMAZHVAR THOTTAM - II ( PHASE - 2 ) Layout of house sites comprised in Survey No. S.F.No.1005/1B", "NAMMAZHVAR THOTTAM - II ( PHASE - 2 )"),
    ("AMAAYA GREENSIDE Registration of Layout for house sites with 9 Plots comprised in Survey No. 505/2", "AMAAYA GREENSIDE"),
    ("GEETHA ENCLAVE changed to AKB THE PAVILION Registratin for layout of house sites with 8 Plots", "GEETHA ENCLAVE changed to AKB THE PAVILION"),
    ("Vista Garden Registration of layout of house sites with 139 Plots including EWS plots comprised in Survey No. 14/5", "Vista Garden"),
    ("Hub 6 Sector - J", "Hub 6 Sector - J"),
    ("ADITYARAM GOLDEN GATE", "ADITYARAM GOLDEN GATE"),
    ("Sai Krishna Avenue Phase III", "Sai Krishna Avenue Phase III"),
]


@pytest.mark.parametrize("raw,expected", REAL)
def test_clean_name_keeps_the_layout_name_and_drops_the_registration_wording(raw, expected):
    assert clean_name(raw) == expected


def test_clean_name_never_returns_empty_or_huge():
    assert clean_name("") == ""
    assert clean_name("Layout of house sites comprised in Survey No. 1/1") != ""  # nothing before the wording: keep the text
    assert len(clean_name("X " * 400)) <= 150
