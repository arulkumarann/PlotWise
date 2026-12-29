from datetime import date
from types import SimpleNamespace as NS

import openpyxl
import io

from app.services.analytics import (apply_metrics, classify_first_sales, compute_metrics, fill_prices,
                                    parse_qlabel, qlabel, quarter_of)
from app.services.ec_parser import parse_ec_rows
from app.services.excel_export import build_workbook
from app.settings_schema import DEFAULTS

from .fixtures import sample_rows


def entries():
    doc = parse_ec_rows(sample_rows())
    return [NS(**e.as_dict(), is_first_sale=False, overridden=False, price_per_sqft=None,
               executants_en=[], claimants_en=[]) for e in doc.entries]


def test_quarters():
    assert quarter_of(date(2024, 5, 20)) == (2024, 2)
    assert quarter_of(date(2024, 5, 20), "fiscal") == (2025, 1)
    assert quarter_of(date(2024, 2, 1), "fiscal") == (2024, 4)
    assert parse_qlabel("Q3-2007") == (2007, 3) and qlabel(2007, 3) == "Q3-2007"


def test_first_sale_classification_picks_developer_sales_only():
    es = entries()
    fill_prices(es, DEFAULTS)
    assert classify_first_sales(es, DEFAULTS)["sold"] == 4
    assert [e.serial for e in es if e.is_first_sale] == [2, 3, 4, 5]  # not the land purchase, resale or mortgage
    es2 = entries()
    classify_first_sales(es2, {**DEFAULTS, "analysis.first_sale_rule": "all"})
    assert sum(e.is_first_sale for e in es2) == 5  # plus the resale


def test_manual_override_is_respected():
    es = entries()
    fill_prices(es, DEFAULTS)
    es[5].is_first_sale, es[5].overridden = True, True  # user marks the resale as a first sale
    classify_first_sales(es, DEFAULTS)
    assert es[5].is_first_sale is True


def test_metrics_and_derived_fields():
    es = entries()
    fill_prices(es, DEFAULTS)
    classify_first_sales(es, DEFAULTS)
    m = compute_metrics(es, DEFAULTS)
    assert m["total_sold"] == 4
    assert m["units"] == {"2024-Q1": 1, "2024-Q2": 2, "2024-Q3": 1}
    assert m["size_range"] == "441 - 1825"
    assert m["ppsf"]["2024-Q2"] == round((1040000 + 634800) / (1300 + 1058), 2)
    lay = NS(provenance={}, launch_date=None, launched_units=10, unsold_units=None, absorbed_pct=None,
             launched_sqft=None, unit_size_range="", launch_bsp=None, current_bsp="", metrics={})
    apply_metrics(lay, m)
    assert lay.unsold_units == 6 and lay.absorbed_pct == 40.0
    assert lay.launch_date == date(2024, 3, 1)
    # values typed by the user are never overwritten
    lay2 = NS(provenance={"launch_bsp": {"source": "user"}}, launch_date=None, launched_units=None, unsold_units=None,
              absorbed_pct=None, launched_sqft=None, unit_size_range="", launch_bsp=999, current_bsp="", metrics={})
    apply_metrics(lay2, m)
    assert lay2.launch_bsp == 999
    # the price in a deed is never shown as a selling price, and one stored by an older version goes
    assert "launch_bsp" not in m and "current_bsp" not in m and m["ppsf"] and lay.launch_bsp is None and lay.current_bsp == ""
    old = NS(provenance={"launch_bsp": {"source": "derived"}, "current_bsp": {"source": "derived"}}, launch_date=None, launched_units=None, unsold_units=None,
             absorbed_pct=None, launched_sqft=None, unit_size_range="", launch_bsp=1000.0, current_bsp="1000-1100", metrics={})
    apply_metrics(old, m)
    assert (old.launch_bsp, old.current_bsp) == (None, "") and "current_bsp" not in old.provenance


def test_workbook_matches_sample_layout():
    es = entries()
    fill_prices(es, DEFAULTS)
    classify_first_sales(es, DEFAULTS)
    lay = NS(id="L1", enabled=True, role="peer", developer="Dev", project_name="Proj", phase="-", city="Chennai", region="SW",
             micro_market="Thayur", project_type="Plots", current_status="Available", launched_sqft=None, launched_units=10,
             unsold_units=6, unit_size_range="441 - 1825", launch_bsp=960, current_bsp="1050-1600", absorbed_pct=40.0,
             launch_date=date(2024, 3, 1), completion_date=None, notes="", provenance={"developer": {"source": "rera", "confidence": 0.9}},
             metrics=compute_metrics(es, DEFAULTS))
    a = NS(subject_lat=12.5, subject_lon=80.1, radius_km=10.0)
    data = build_workbook(a, [lay], {"L1": es}, DEFAULTS, today=date(2026, 12, 11))
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb.worksheets[0]
    assert ws["B1"].value.startswith("Plotted Development Projects Details within 10km Radius of 12.500000, 80.100000")
    assert [ws.cell(2, c).value for c in (2, 3)] == ["Developer Name", "Project Name"]
    assert ws["S1"].value == "Absorption (in Units)"
    assert ws["S2"].value == "Cum. Till Q2-2007" and ws["T2"].value == "Q3-2007"
    headers = {ws.cell(2, c).value: c for c in range(1, ws.max_column + 1)}
    assert headers["Q2-2024"] and headers["Q4-2026*"]  # ongoing quarter flagged like the sample's last column
    cols = [c for c in range(1, ws.max_column + 1) if ws.cell(2, c).value == "Q2-2024"]
    abs_col, price_col = cols  # absorption block first, price-trend block second
    assert ws.cell(3, abs_col).value == 2
    assert ws.cell(3, price_col).value == round((1040000 + 634800) / (1300 + 1058))
    assert ws["T3"].value == "-"
    assert ws["C3"].value == "Proj" and ws["Q3"].value.year == 2024
    assert wb.sheetnames[1:] == ["Sold by month", "Locations", "EC entries", "Sources"]
    assert wb["EC entries"].max_row == 1 + len(es)


def test_older_sales_labelled_conveyance_count_as_sales_and_other_deeds_do_not():
    from app.services.analytics import is_candidate

    def deed(nature):
        return NS(nature=nature, property_type="Plot", consideration=500000, market_value=None, reg_date=date(2014, 5, 1))

    assert is_candidate(deed("Conveyance Non Metro/UA"), DEFAULTS)  # how the portal records older sales
    assert is_candidate(deed("Sale deed"), DEFAULTS)
    for other in ("Settlement deed", "Partition deed", "Mortgage without possession deed", "Agreement", "Gift deed"):
        assert not is_candidate(deed(other), DEFAULTS)
    assert not is_candidate(deed("Conveyance Non Metro/UA"), {**DEFAULTS, "analysis.sale_keyword": "sale"})  # still configurable
