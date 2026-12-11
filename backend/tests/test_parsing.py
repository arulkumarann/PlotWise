from datetime import date

from app.services.ec_parser import extent_to_sqft, parse_ec_rows, parse_money
from app.services.tamil import clean_name, fix_tamil, split_names
from app.services.tnrera import base_surveys, dms_to_deg, norm_name, parse_rera_row, similarity
from app.services.tnreginet import best_option, parse_options

from .fixtures import sample_rows


def test_fix_tamil_vowel_order():
    assert fix_tamil("ெசன்ைன") == "சென்னை"
    assert fix_tamil("ேடானி") == "டோனி"
    assert fix_tamil("ெதாைக") == "தொகை"
    assert fix_tamil("முகமது தாஹர்ீ") == "முகமது தாஹீர்"
    assert fix_tamil("") == ""


def test_split_and_clean_names():
    assert split_names("1. A B\n2. C D") == ["A B", "C D"]
    assert split_names("1. ேடானி பிரான்சிஸ்\nெசல்வராஜ் ப") == ["ேடானி பிரான்சிஸ் ெசல்வராஜ் ப"]
    assert clean_name("துைர ராஜ் த") == "துரை ராஜ்"  # trailing relation marker removed


def test_money_and_extent():
    assert parse_money("ரூ. 5,30,60,000/-") == 53060000
    assert parse_money("-") is None
    assert extent_to_sqft("996/1 - 10.0 CENTS; 996/2 - 5 CENTS") == round(15 * 435.6, 2)
    assert extent_to_sqft("996/1C1 - 441.0 SQUARE FEET") == 441
    assert abs(extent_to_sqft("5307.05 SQUARE METRE") - 57124.6) < 1
    assert extent_to_sqft("nothing here") is None


def test_parse_ec_rows():
    doc = parse_ec_rows(sample_rows())
    assert doc.sro == "Thiruporur" and doc.village == "Thayur-B" and doc.survey_details == "996,1007"
    assert len(doc.entries) == 7
    e = doc.entries[1]
    assert e.doc_no == "200/2024" and e.doc_year == 2024
    assert e.reg_date == date(2024, 3, 2)
    assert e.consideration == 220500 and e.area_sqft == 441
    assert e.plot_nos == ["37"] and e.property_type == "Plot"
    assert e.executants == ["Mohamed Thahir", "Durai Raj"]
    assert doc.entries[0].property_type == "Agricultural Land"
    assert doc.entries[0].area_sqft == round(2.5 * 43560, 2)
    assert doc.entries[6].consideration is None


def test_rera_row_parsing():
    cells = [
        "3", "TNRERA/35/LO/0003/2026\ndated 02-01-2026", "A PADMANABAN, Door No.22/9, V.P. KOIL STREET, THIRUMAZHISAI",
        "Project Name: MAGIZHCHI NAGAR\nRegistration for layout of house sites with 48 Plots comprised in S.Nos.199/1A2, 199/1B2 and 199/3B2 "
        "of Karanai Panchayat/Village, Thiruporur Taluk/ Panchayat Union, Chengalpattu District.",
        "approved", "Completed", "Promoter Details\nProject Details\nLocation of Site: Latitude-123730.5;\nLongitude-800824.0;", "", "Completed",
    ]
    r = parse_rera_row(cells)
    assert r["reg_no"] == "TNRERA/35/LO/0003/2026" and r["reg_date"] == date(2026, 1, 2)
    assert r["project_name"] == "MAGIZHCHI NAGAR" and r["plots"] == 48
    assert r["survey_numbers"] == ["199/1A2", "199/1B2", "199/3B2"]
    assert (r["village"], r["taluk"], r["district"]) == ("Karanai", "Thiruporur", "Chengalpattu")
    assert abs(r["lat"] - 12.625139) < 1e-5 and abs(r["lon"] - 80.14) < 1e-5


def test_coordinates_and_surveys():
    assert dms_to_deg("12.774072") == 12.774072  # already decimal
    assert dms_to_deg("123730.5") == 12.625139
    assert dms_to_deg("junk") is None
    assert base_surveys(["192/1A", "2", "4", "193/1", "200/12A"]) == ["192", "193", "200"]
    assert base_surveys(["312", "313"]) == ["312", "313"]
    assert base_surveys(["996/1A", "2", "1007"]) == ["996", "1007"]


def test_name_similarity():
    assert norm_name("Magizhchi Nagar Phase-2") == "magizhchi nagar"
    assert similarity("Magizhchi Nagar", "MAGIZHCHI NAGAR") == 1.0
    assert similarity("Magizhchi Nagar", "Totally Other") < 0.5


def test_portal_option_matching():
    html = "<select><option value='-1'>- Select -</option><option value='1'>Thayur-A</option><option value='2'>Thayur-B</option></select>"
    opts = parse_options(html.replace('"', "'"))
    assert best_option(opts, "Thayur-B") == ("2", "Thayur-B")
    assert best_option(opts, "thayur b") == ("2", "Thayur-B")
    assert best_option(opts, "Nowhere") is None


def test_rera_row_dash_style_and_old_registration_numbers():
    cells = ["9", "TN/20/Layout/0001/2025\ndated 02-01-2025", "B.Sasikumar, Door 4", 
             "Project Name: GOLDEN AURA Registration for layout of house sites with 46 Plots comprised in S.F.Nos: 12/1E, 12/1F2, 13/2A "
             "\u2013 Nerkundram Village,Anambakkam Panchayat \u2013 Uthiramerur Panchayat Union/Taluk, Kancheepuram District.",
             "x", "Completed", "Location of Site: Latitude-12.690751; Longitude-80.0;", "", "Completed"]
    r = parse_rera_row(cells)
    assert r["reg_no"] == "TN/20/Layout/0001/2025" and r["reg_date"].year == 2025
    assert r["survey_numbers"] == ["12/1E", "12/1F2", "13/2A"]
    assert (r["village"], r["taluk"], r["district"]) == ("Nerkundram", "Uthiramerur", "Kancheepuram")
    assert r["plots"] == 46 and r["lat"] == 12.690751


def test_price_block_split_across_a_page_break():
    """Seen in the portal's own PDF: the 'Consideration Value' labels end one page, their values open the next."""
    from .fixtures import HEADER

    rows = list(HEADER)
    rows += [
        ["13", "12032/2024", "10-Jun-2024\n10-Jun-2024\n10-Jun-2024", "Sale deed", "1. Dev One\n2. Dev Two", "1. Buyer", "-"],
        ["", "Consideration Value/ைகமாற்றுத் ெதாைக:", "", "Market Value/சந்ைத மதிப்பு:", "", "PR Number/முந்ைதய ஆவண எண்:", ""],
        # --- page break: the values come first on the next page, without labels
        ["", "Rs. 20,80,000/-", "", "Rs. 20,60,000/-", "", "14056/2023, 30861/2023", ""],
        ["", "Schedule 1 Details:\nProperty Type/ெசாத்தின் வைகப்பாடு: Plot", "", "", "Survey No-Extent/புல எண்-விஸ்தர்ீ ணம்: 996/1C2 - 1300.0 SQUARE FEET", "", ""],
        ["", "", "", "", "Plot No./மைன எண் : 58", "", ""],
        ["14", "13000/2024", "11-Jun-2024", "Sale deed", "1. Dev One", "1. Other Buyer", "-"],
        ["", "Consideration Value/x:\nRs. 5,00,000/-", "", "Market Value/y:\nRs. 5,00,000/-", "", "PR Number/z:\n1/2020", ""],
    ]
    doc = parse_ec_rows(rows)
    e, nxt = doc.entries
    assert (e.consideration, e.market_value) == (2080000, 2060000)
    assert e.pr_numbers == ["14056/2023", "30861/2023"]
    assert e.property_type == "Plot" and e.area_sqft == 1300 and e.plot_nos == ["58"]
    assert nxt.consideration == 500000  # the carry-over does not leak into the next entry
