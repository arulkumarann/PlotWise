"""Every user-tunable parameter lives here. The UI renders its settings form from this schema."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .config import env
from .models import AppSetting

SCHEMA: list[dict[str, Any]] = [
    # --- EC search ---
    {"key": "ec.years_before_launch", "group": "EC search", "label": "Years before launch date", "type": "number",
     "default": 15, "min": 0, "max": 50,
     "help": "EC search starts this many years before the layout's launch date, to include the land's earlier history."},
    {"key": "ec.start_date", "group": "EC search", "label": "Fallback start date", "type": "text",
     "default": "01-Jan-2007", "help": "Used only when a layout's launch date is unknown. Format dd-Mon-yyyy (portal minimum 01-Jan-1975)."},
    {"key": "ec.end_date", "group": "EC search", "label": "EC end date", "type": "text",
     "default": "", "help": "Leave empty for yesterday (the portal rejects today). It is always cut back to each village's available data."},
    {"key": "ec.village_type", "group": "EC search", "label": "Village type", "type": "select",
     "options": ["registration", "revenue"], "default": "registration",
     "help": "Which village list the portal search should use."},
    {"key": "ec.concurrency", "group": "EC search", "label": "Parallel searches", "type": "number",
     "default": 3, "min": 1, "max": 6, "help": "Searches prepared at the same time, so CAPTCHAs queue up for you."},
    {"key": "ec.captcha_retries", "group": "EC search", "label": "CAPTCHA attempts per search", "type": "number",
     "default": 3, "min": 1, "max": 8, "help": "New CAPTCHA is queued automatically after a wrong answer."},
    {"key": "ec.captcha_wait_min", "group": "EC search", "label": "CAPTCHA wait (minutes)", "type": "number",
     "default": 30, "min": 1, "max": 240, "help": "How long a search waits for you to type its CAPTCHA."},
    {"key": "ec.captcha_renew_min", "group": "EC search", "label": "New CAPTCHA after (minutes)", "type": "number",
     "default": 6, "min": 0, "max": 60,
     "help": "The portal's page goes stale while a CAPTCHA waits. After this long it is opened again and you get a new image. 0 = never."},
    {"key": "ec.captcha_auto_solve", "group": "EC search", "label": "Solve CAPTCHAs automatically", "type": "bool", "default": False,
     "help": "On = Gemini Helium reads the CAPTCHA and types it for you (needs CAPTCHA_GEMINI_API_KEY in .env, separate from the main Gemini key). If it fails, the CAPTCHA still waits for you. Off = manual only."},
    {"key": "ec.timeout_s", "group": "EC search", "label": "Page timeout (seconds)", "type": "number",
     "default": 90, "min": 20, "max": 300},
    {"key": "ec.max_parts", "group": "EC search", "label": "Most parts per big search", "type": "number", "default": 8, "min": 2, "max": 32,
     "help": "The portal refuses to show more than 200 entries. Such a search is split into shorter periods, and each part needs its own CAPTCHA."},
    {"key": "ec.split_history", "group": "EC search", "label": "Big searches: also fetch the old land history", "type": "bool", "default": True,
     "help": "When a search is split, one part holds the sales since about the launch and the other only what happened to the land before. Off = skip that older part and save its CAPTCHAs; prices and recent sales are not affected."},
    {"key": "ec.reuse_days", "group": "EC search", "label": "Reuse a finished search for (days)", "type": "number", "default": 30, "min": 0, "max": 365,
     "help": "Running an analysis again only repeats the searches that failed. Finished ones younger than this are kept, so no CAPTCHA is wasted. 0 = always search again."},
    {"key": "ec.max_villages", "group": "EC search", "label": "Max villages per search", "type": "number",
     "default": 3, "min": 1, "max": 3, "help": "The portal allows at most 3 villages per EC search."},
    # --- Analysis ---
    {"key": "analysis.first_sale_rule", "group": "Analysis", "label": "Which sales count as absorption", "type": "select",
     "options": ["developer", "all"], "default": "developer",
     "help": "developer = first sales by the layout developer only. all = every plot sale (includes resales)."},
    {"key": "analysis.price_basis", "group": "Analysis", "label": "Price basis", "type": "select",
     "options": ["consideration", "market_value", "higher"], "default": "consideration"},
    {"key": "analysis.sale_keyword", "group": "Analysis", "label": "Sale nature keywords", "type": "text",
     "default": "sale, conveyance", "help": "Comma-separated. A document counts as a sale if its nature contains any of these words (the portal labels older sales 'Conveyance')."},
    {"key": "analysis.min_price", "group": "Analysis", "label": "Ignore sales below (INR)", "type": "number",
     "default": 10000, "min": 0, "max": 100000000, "help": "Skips nominal-value documents."},
    {"key": "analysis.same_phase_only", "group": "Analysis", "label": "Count only the layout's own phase", "type": "bool", "default": True,
     "help": "Several phases can share one survey number, so one EC lists them all. A deed that names another phase is not counted for this one."},
    {"key": "analysis.plot_only", "group": "Analysis", "label": "Plots only", "type": "bool", "default": True,
     "help": "Only count documents whose property type is Plot."},
    # --- Sources ---
    {"key": "sources.rera", "group": "Sources", "label": "Use TNRERA registered layouts", "type": "bool", "default": True},
    {"key": "sources.web_search", "group": "Sources", "label": "Search real-estate sites for plots and launch date", "type": "bool", "default": True,
     "help": "Needs JINA_API_KEY in .env or our own search on the server. Facts are extracted only from the pages found, with links."},
    {"key": "sources.area_prices", "group": "Sources", "label": "Read website asking prices around the land", "type": "bool", "default": True,
     "help": "Plots advertised in the nearest villages (99acres, MagicBricks, NoBroker and others), each with its link. Used for a lead's class."},
    {"key": "web.provider", "group": "Sources", "label": "Main web search", "type": "select",
     "options": ["auto", "jina", "own", "tavily", "serper", "brave"], "default": "auto",
     "help": "jina = paid by tokens, also reads Housing.com. own = SearXNG + Crawl4AI on our server: free, slower. auto = Jina when it has a key, else our own."},
    {"key": "web.backup", "group": "Sources", "label": "Backup web search", "type": "select",
     "options": ["auto", "none", "jina", "own", "tavily", "serper", "brave"], "default": "auto",
     "help": "Used by itself when the main one fails, for example when Jina's tokens are used up. auto = the other one that is ready."},
    {"key": "web.domains", "group": "Sources", "label": "Preferred real-estate sites", "type": "text",
     "default": "verified.realestate, magicbricks.com, 99acres.com, housing.com, squareyards.com, nobroker.in, commonfloor.com, makaan.com, rera.tn.gov.in",
     "help": "Searched first; if they list nothing, the whole web is searched."},
    {"key": "web.max_results", "group": "Sources", "label": "Pages kept per layout", "type": "number", "default": 10, "min": 2, "max": 12},
    {"key": "web.read_pages", "group": "Sources", "label": "Pages opened and read in full", "type": "number", "default": 4, "min": 0, "max": 6,
     "help": "Jina Reader opens the best pages (e.g. verified.realestate) in parallel. 0 = search snippets only (fastest, least data)."},
    {"key": "sources.gemini", "group": "Sources", "label": "Use Gemini for lookups", "type": "bool", "default": True},
    {"key": "sources.gemini_search", "group": "Sources", "label": "Gemini may search the web", "type": "bool", "default": False,
     "help": "Off by default: web search is done by Jina. Turn on to let Gemini also ground its lookups with Google Search (needs Gemini search quota on your key)."},
    {"key": "sources.gemini_translate", "group": "Sources", "label": "Gemini transliterates owner names", "type": "bool", "default": True},
    {"key": "sources.tngis", "group": "Sources", "label": "Use TNGIS for survey numbers", "type": "bool", "default": True,
     "help": "Needs TNGIS_USER and TNGIS_PASSWORD in .env."},
    {"key": "gemini.model", "group": "Sources", "label": "Gemini model", "type": "text", "default": ""},
    # --- Nearby layouts (New analysis form) ---
    {"key": "layouts.default_radius_km", "group": "Nearby layouts", "label": "Default radius (km)", "type": "number",
     "default": 10, "min": 1, "max": 50},
    {"key": "nearby.auto", "group": "Nearby layouts", "label": "Find nearby layouts automatically", "type": "bool", "default": True,
     "help": "Default for the New analysis form. Off = you type each layout's name and coordinates yourself. The form has its own switch too."},
    {"key": "nearby.from_year", "group": "Nearby layouts", "label": "Use layouts registered from this year", "type": "number",
     "default": 2020, "min": 2020, "max": 2100,
     "help": "Every layout registered since then counts, however new. TNRERA's list is read back to 2020."},
    {"key": "nearby.min_plots", "group": "Nearby layouts", "label": "Suggest layouts with at least this many plots", "type": "number",
     "default": 8, "min": 0, "max": 5000, "help": "Skips tiny layouts. 0 = no minimum. A layout whose plot count TNRERA does not state is kept."},
    {"key": "nearby.max_layouts", "group": "Nearby layouts", "label": "Most layouts to pick automatically", "type": "number",
     "default": 10, "min": 1, "max": 50, "help": "Nearest first. Each layout costs at least one CAPTCHA."},
    {"key": "nearby.max_other", "group": "Nearby layouts", "label": "Most layouts that are not in TNRERA", "type": "number",
     "default": 3, "min": 0, "max": 20,
     "help": "Added to a lead's analysis besides the TNRERA ones, nearest first: layouts that property websites name (they give a price) and layouts approved by CMDA (they have survey numbers, so an EC). 0 = only TNRERA."},
    {"key": "nearby.other_days", "group": "Nearby layouts", "label": "Search the websites for layouts of a village again after (days)", "type": "number",
     "default": 30, "min": 1, "max": 365, "help": "What was found in a village is kept and used for every lead there."},
    {"key": "nearby.one_per_location", "group": "Nearby layouts", "label": "One layout per location", "type": "bool", "default": True,
     "help": "Phases and sectors of one development share a spot; only the biggest is picked, so CAPTCHAs are not spent twice on one place."},
    {"key": "nearby.skip_wrong_location", "group": "Nearby layouts", "label": "Skip layouts with a wrong map location", "type": "bool", "default": True,
     "help": "TNRERA has a wrong location for some layouts (outside Tamil Nadu, a rough number, or far from their own village). They are left out and the next nearest is used."},
    {"key": "nearby.sync_hours", "group": "Nearby layouts", "label": "Read new TNRERA registrations every (hours)", "type": "number",
     "default": 24, "min": 0, "max": 720, "help": "Keeps the layout list current by itself. 0 = only when you press Sync on the Data page."},
    # --- Leads (WhatsApp messages -> lead sheet) ---
    {"key": "leads.auto_extract", "group": "Leads", "label": "Read new WhatsApp messages automatically", "type": "bool", "default": True,
     "help": "Off = leads are only built when you press 'Read new messages' on the Leads page."},
    {"key": "leads.ec_mode", "group": "Leads", "label": "EC analysis for a lead with a pin", "type": "select",
     "options": ["queue", "auto"], "default": "queue",
     "help": "queue = the lead waits and you press 'Run EC'. auto = it starts by itself and waits for your CAPTCHAs."},
    {"key": "leads.max_parallel_ec", "group": "Leads", "label": "Lead analyses running at once", "type": "number", "default": 2, "min": 1, "max": 10,
     "help": "In auto mode: more leads wait in line, so you are not flooded with CAPTCHAs."},
    {"key": "leads.context_messages", "group": "Leads", "label": "Messages read per sender", "type": "number", "default": 80, "min": 10, "max": 300,
     "help": "The latest this many messages of a conversation are sent to Gemini to find land offers."},
    {"key": "leads.read_parallel", "group": "Leads", "label": "Senders read at the same time", "type": "number", "default": 2, "min": 1, "max": 6,
     "help": "Gemini's free plan allows only a few requests a minute. If the Activity log keeps showing 'asked too fast', lower this to 1."},
    {"key": "leads.repeat_min", "group": "Leads", "label": "Flag as repeat offer from this many times", "type": "number", "default": 2, "min": 2, "max": 20,
     "help": "The same land offered again by the same sender counts as one more time."},
    {"key": "leads.repeat_gap_hours", "group": "Leads", "label": "Same land sent again counts after (hours)", "type": "number", "default": 24, "min": 1, "max": 720,
     "help": "Follow-up details sent within this time of the first message are one offer, not a repeat."},
    # Subham's rule for outright lands (his numbers, December 2026)
    {"key": "leads.saleable_per_acre", "group": "Profit rule", "label": "Saleable plots from 1 acre (sqft)", "type": "number", "default": 26000, "min": 1000, "max": 43560,
     "help": "Land cost per sqft of plot = price per acre divided by this. Roads and parks take the rest of the acre."},
    {"key": "leads.dev_cost", "group": "Profit rule", "label": "Development cost (Rs per sqft of plot)", "type": "number", "default": 500, "min": 0, "max": 20000,
     "help": "One flat cost with everything included, added to the land cost."},
    {"key": "leads.profit_best", "group": "Profit rule", "label": "Best: profit from (%)", "type": "number", "default": 50, "min": -100, "max": 1000,
     "help": "Profit on what is spent: spend 100 and sell for 150 is 50%."},
    {"key": "leads.profit_economical", "group": "Profit rule", "label": "Economical: profit from (%)", "type": "number", "default": 30, "min": -100, "max": 1000},
    {"key": "leads.profit_average", "group": "Profit rule", "label": "Average: profit from (%)", "type": "number", "default": 20, "min": -100, "max": 1000,
     "help": "Below this the land is Not feasible."},
    {"key": "leads.sell_pct", "group": "Profit rule", "label": "Our selling price, as % of the nearby plot price", "type": "number", "default": 100, "min": 10, "max": 300,
     "help": "100 = we sell at the nearby plot price. Lower it to be careful, for example 90, because websites show asking prices."},
    {"key": "leads.pace_months", "group": "Profit rule", "label": "Selling speed: a layout's first months after registration", "type": "number", "default": 12, "min": 3, "max": 36,
     "help": "Plots sold per month by the average nearby layout while it was new. This land's plots divided by it = the months to sell them all."},
    {"key": "leads.sell_within_months", "group": "Profit rule", "label": "Sell all plots within (months)", "type": "number", "default": 12, "min": 1, "max": 60,
     "help": "The lead says when its plots would sell sooner or later than this. It does not change the class."},
    {"key": "leads.web_min_listings", "group": "Profit rule", "label": "Website prices needed for a class", "type": "number", "default": 3, "min": 1, "max": 30,
     "help": "The nearby plot price is the middle one of the asking prices on property websites. EC prices are never used for it. With fewer than this, the next villages up to 10 km away are read too; if that is still too few, the lead says Not sure and the price its plots must sell at."},
    {"key": "leads.good_max_pct", "group": "JV lands (older rule)", "label": "JV: Best up to (%)", "type": "number",
     "default": 30, "min": 1, "max": 200, "help": "There is no profit rule for JV yet. Until then: landowner's share x the saleable part of the land. Lower is better."},
    {"key": "leads.mid_max_pct", "group": "JV lands (older rule)", "label": "JV: Economical up to (%)", "type": "number",
     "default": 45, "min": 1, "max": 300, "help": "Above this a JV is Not feasible."},
    {"key": "leads.jv_ratio_order", "group": "JV lands (older rule)", "label": "JV ratio 'A:B' (when A and B differ): which side is the landowner", "type": "select",
     "options": ["ask", "first_is_landowner", "second_is_landowner"], "default": "ask",
     "help": "ask = leave the lead grey until you type the landowner share on the lead page (the chat rarely says which side is whose). An even split like 50:50 needs no rule."},
    {"key": "leads.slow_check", "group": "Other checks", "label": "Lower the class when nearby sales are slow", "type": "bool", "default": True},
    {"key": "leads.slow_min_units", "group": "Other checks", "label": "Slow if fewer plots than this sold in the window", "type": "number", "default": 4, "min": 1, "max": 500},
    {"key": "leads.slow_window_quarters", "group": "Other checks", "label": "Sales window (quarters)", "type": "number", "default": 4, "min": 1, "max": 12,
     "help": "All nearby layouts together, counted over this many latest quarters."},
    {"key": "leads.road_check", "group": "Other checks", "label": "Lower the class for a narrow road", "type": "bool", "default": False},
    {"key": "leads.min_road_ft", "group": "Other checks", "label": "Narrow if the road is below (ft)", "type": "number", "default": 30, "min": 0, "max": 200},
    # --- Excel ---
    {"key": "excel.start_quarter", "group": "Excel", "label": "First quarter column", "type": "text", "default": "Q3-2007",
     "help": "Everything before it is rolled into the 'Cum. Till' column."},
    {"key": "excel.quarter_basis", "group": "Excel", "label": "Quarter basis", "type": "select",
     "options": ["calendar", "fiscal"], "default": "calendar", "help": "Fiscal = April to March."},
    {"key": "excel.title", "group": "Excel", "label": "Sheet title", "type": "text",
     "default": "Plotted Development Projects Details within {radius}km Radius of {lat}, {lon}"},
    {"key": "excel.sheet_name", "group": "Excel", "label": "Sheet name", "type": "text", "default": "PlotWise data - Plotted"},
    {"key": "excel.font", "group": "Excel", "label": "Font", "type": "text", "default": "Century Gothic"},
    {"key": "excel.empty_marker", "group": "Excel", "label": "Marker for empty quarters", "type": "text", "default": "-"},
    {"key": "excel.include_subject", "group": "Excel", "label": "Include subject land row", "type": "bool", "default": False},
    # --- Browser ---
    {"key": "browser.headless", "group": "Browser", "label": "Run browser hidden", "type": "bool", "default": True,
     "help": "Turn off to watch the automated browser (local debugging)."},
]

DEFAULTS: dict[str, Any] = {s["key"]: s["default"] for s in SCHEMA}
_BY_KEY = {s["key"]: s for s in SCHEMA}


def _coerce(key: str, value: Any) -> Any:
    spec = _BY_KEY[key]
    t = spec["type"]
    if t == "bool":
        return value if isinstance(value, bool) else str(value).lower() in ("1", "true", "yes", "on")
    if t == "number":
        n = float(value)
        if "min" in spec:
            n = max(spec["min"], n)
        if "max" in spec:
            n = min(spec["max"], n)
        return int(n) if float(n).is_integer() else n
    if t == "select":
        return value if value in spec["options"] else spec["default"]
    return "" if value is None else str(value)


def stored_values(db: Session) -> dict[str, Any]:
    rows = db.query(AppSetting).all()
    return {r.key: r.value for r in rows if r.key in _BY_KEY}


def effective(db: Session, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """defaults < saved global settings < per-analysis overrides (+ env fallbacks)."""
    out = dict(DEFAULTS)
    out.update(stored_values(db))
    for k, v in (overrides or {}).items():
        if k in _BY_KEY:
            out[k] = v
    if not out.get("gemini.model"):
        out["gemini.model"] = env().gemini_model
    if "browser.headless" not in stored_values(db) and not (overrides or {}).get("browser.headless"):
        out["browser.headless"] = env().headless
    return out


def save_values(db: Session, values: dict[str, Any]) -> dict[str, Any]:
    for k, v in values.items():
        if k not in _BY_KEY:
            continue
        v = _coerce(k, v)
        row = db.get(AppSetting, k)
        if row is None:
            db.add(AppSetting(key=k, value=v))
        else:
            row.value = v
    db.commit()
    return effective(db)


def reset_values(db: Session) -> None:
    db.query(AppSetting).delete()
    db.commit()


CLASS_GROUPS = ("Profit rule", "JV lands (older rule)", "Other checks")


def class_numbers(values: dict[str, Any]) -> dict[str, Any]:
    """The settings a lead's class depends on: when one changes, every analysed lead is worked out again."""
    return {k: values.get(k) for k, spec in _BY_KEY.items() if spec["group"] in CLASS_GROUPS}