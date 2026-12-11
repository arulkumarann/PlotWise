from datetime import date

import pytest

from app.services import ec_dates as D

TODAY = date(2026, 12, 11)


def test_start_is_launch_minus_15_years_and_end_is_yesterday():
    s, e, why = D.desired_window(date(2026, 1, 2), 15, "01-Jan-2007", "", today=TODAY)
    assert s == date(2011, 1, 2)
    assert e == date(2026, 12, 10)  # the portal treats today as a "future date"
    assert "launch 02-Jan-2026" in why and "15 years" in why


def test_unknown_launch_uses_the_fallback_start():
    s, _e, why = D.desired_window(None, 15, "01-Jan-2007", "", today=TODAY)
    assert s == date(2007, 1, 1) and "unknown" in why


def test_start_never_before_the_portal_minimum_and_end_never_after_yesterday():
    s, e, _ = D.desired_window(date(1980, 5, 1), 15, "", "31-Dec-2030", today=TODAY)
    assert s == D.PORTAL_MIN and e == date(2026, 12, 10)


def test_leap_day_and_year_math():
    assert D.add_years(date(2024, 2, 29), -15) == date(2009, 2, 28)
    assert D.fmt(date(2025, 7, 30)) == "30-Jul-2025" and D.parse("30-Jul-2025") == date(2025, 7, 30)
    assert D.parse("29.12.2017") == date(2017, 12, 29) and D.parse("nonsense") is None


AVAIL_HTML = """<table><tr><th>Sr. No.</th><th>Village Name</th><th>Start Date</th><th>End Date</th></tr>
<tr><td>1</td><td>Aamur</td><td>01-Jan-1975</td><td></td></tr>
<tr><td>20</td><td>Karanai</td><td>01-Jan-1975</td><td>30-Jul-2025</td></tr>
<tr><td>21</td><td>Thayur-B</td><td>01-Jan-1975</td><td>30-Jul-2025</td></tr></table>"""


def test_parse_portal_availability_table():
    w = D.parse_availability(AVAIL_HTML)
    assert w[D.norm_key("Aamur")] == (date(1975, 1, 1), None)  # blank end = data up to the present
    assert w[D.norm_key("Karanai")] == (date(1975, 1, 1), date(2025, 7, 30))
    assert D.parse_availability("") == {} and D.parse_availability("<p>oops</p>") == {}


def test_clamp_cuts_the_end_to_the_villages_data_and_reports_it():
    w = D.parse_availability(AVAIL_HTML)
    win = D.clamp_window(date(2011, 1, 2), date(2026, 12, 10), ["Karanai"], w)
    assert win.end == date(2025, 7, 30) and win.start == date(2011, 1, 2)
    assert any("Karanai" in n and "30-Jul-2025" in n for n in win.notes)
    free = D.clamp_window(date(2011, 1, 2), date(2026, 12, 10), ["Aamur"], w)
    assert free.end == date(2026, 12, 10) and free.notes == []
    mixed = D.clamp_window(date(2011, 1, 2), date(2026, 12, 10), ["Aamur", "Karanai"], w)
    assert mixed.end == date(2025, 7, 30)  # the earliest end among the selected villages


def test_no_overlap_is_reported_not_searched():
    w = D.parse_availability(AVAIL_HTML)
    with pytest.raises(D.NoDataWindow):
        D.clamp_window(date(2026, 1, 1), date(2026, 12, 10), ["Karanai"], w)


def test_reading_the_portals_own_corrections():
    lim = D.alert_limits("Please select date on or before 29.12.2017 Since Data availability Period for EC is till 29.12.2017")
    assert lim["before"] == date(2017, 12, 29) and lim["future"] is False
    assert D.alert_limits("Entered date is a future date")["future"] is True
    assert D.alert_limits("") == {"before": None, "after": None, "future": False}
