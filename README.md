# PlotWise

Land-acquisition market analysis for Tamil Nadu. Give it a subject land and the layouts around it; it pulls their
Encumbrance Certificates (ECs) from TNREGINET, works out **plots sold per quarter** and **the price per sqft each quarter**,
and hands you an Excel workbook in the client's format. A person types the CAPTCHAs; everything else is automatic.

- **Web app / PWA** (React): live progress bar and stage tracker, one CAPTCHA queue, editable plan and final list, charts, install button.
- **API** (FastAPI): analyses, SSE live events, CAPTCHA queue, settings, Excel export.
- **Workers** (Playwright): TNREGINET EC search, TNRERA layout list, TNREGINET geography.
- **Web research** (Jina search + reader): finds each layout on verified.realestate, MagicBricks and others and reads the pages.
- **Gemini**: extracts total plots, launch date, survey numbers, area and prices *from those pages* (with the link), suggests nearby layouts, Tamil → English names.

## Run it (Windows / PowerShell)

Prerequisites: Python 3.10+, Node 20+. Put your keys in `.env` (copy `.env.example`); `.env` is git-ignored.

```powershell
# one time
pip install -r backend/requirements.txt
playwright install chromium
cd frontend; npm install; cd ..

# every time (opens two windows)
.\scripts\dev.ps1
```

Open <http://127.0.0.1:5173> (frontend) · API docs at <http://127.0.0.1:8000/docs>.

Single-process alternative: `cd frontend; npm run build`, then `cd ../backend; python -m uvicorn app.main:app` and open <http://127.0.0.1:8000>
(the API serves the built app).

## Using it

1. **New analysis** – subject land (name, coordinates, radius) and layouts. Type names (TNRERA autocompletes), or pull
   suggestions from TNRERA within the radius or from Gemini.
2. **Prepare** – each layout is matched with TNRERA and Gemini; survey numbers, village, SRO are resolved into an **EC search plan**.
   First use downloads the TNRERA list (~12k layouts) and the TNREGINET village list (~30k) once; both are cached.
3. **Review the plan** (Plan tab) – edit village / SRO / survey numbers, or upload an EC PDF you already have.
4. **Run** – searches run in parallel. Each reaches the portal's CAPTCHA and waits in the **CAPTCHA queue** (nav badge, floating dock,
   tab title, optional desktop notification). Type the code, press Enter, the next appears. Wrong code → a fresh one is queued.
5. **Review & download** – *Final list* (click any cell to edit; your values are never overwritten), *EC rows* (toggle which
   documents count as developer sales), *Charts*, then **Download Excel**.

Excel layout matches the client sample: details (B–R), *Absorption (in Units)* per quarter, *Price Trend (INR/sqft)* per quarter;
plus an *EC entries* audit sheet and a *Sources* sheet showing where every value came from.

### What the portal does (observed live)
Search → a *Data Availability Period* dialog (the worker presses **Ok** immediately) → either **"No Documents registered during the Search Period."**
or an **Acknowledgement page with "Click here to download PDF"**. That link serves the portal's own PDF through the browser session; the worker downloads it
and the parser reads it (including price blocks that the PDF splits across pages). Deleting an analysis also deletes its downloaded PDFs.

### How the EC search period is chosen
- **Start** = the layout's **launch date − 15 years** (setting *Years before launch date*), so the land's earlier history is included.
  Launch date = what you typed › a launch date found on the web (with link) › the TNRERA registration date › the fallback start date.
- **End** = **yesterday** (the portal treats today as a "future date"), cut back to the data the portal holds for each selected village
  (it publishes a per-village window; e.g. Karanai's free data ends 30-Jul-2025). The period actually used is shown on each search.
- The form is checked *before* a CAPTCHA is requested, so you never type a code for an invalid form.

### Where layout facts come from
TNRERA list (plots, survey numbers, village, coordinates) › **web research** (verified.realestate = RERA mirror with plots, survey numbers,
extent and plottable area; listing sites for prices) › Gemini's own knowledge (city / micro-market only, low confidence) › you.
Your edits always win. If sources disagree (e.g. 48 vs 50 plots) both are kept in the layout notes. Guideline values are never used as prices.
Web research costs Jina tokens (~10k per search plus pages read); results are cached for 6 hours.

**Layouts that are not in TNRERA** (`services/others.py`, leads only): CMDA's approved plans (read by itself, about 1,600 since 2020, with survey
numbers, so an EC) and the developments that property websites name in the nearest villages (price only, unless a page gives a survey number).
Each one is checked against TNRERA's list by survey number, plots and name; in doubt it counts as registered. They have no exact map point: the
place comes from the village and the nearest survey numbers, so the distance is "about". Settings, Nearby layouts: how many join (0 = none).

### What counts as a sale
By default a document is an absorbed unit when it is a **sale deed of a plot** whose seller is the layout's developer
(identified as the people who appear as sellers across the plot sales). Resales between individuals, mortgages and gifts are excluded.
Change the rule, price basis, minimum price and more under **Settings**; override single documents in *EC rows*.

## Configuration
Everything user-tunable is in **Settings** (schema in `backend/app/settings_schema.py`). Secrets are only in `.env`:

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Gemini extraction. A key in `.env` overrides any stale one in your OS environment. |
| `JINA_API_KEY`, `JINA_API_KEY_1`, `JINA_API_KEY_2` ... | Web research (search + page reader). Numbered keys are used in order: the next one only when the one before has no credit left; the one without a number comes last. The Data page shows the tokens left. `TAVILY_API_KEY`, `SERPER_API_KEY` or `BRAVE_API_KEY` also work. Without any key, [our own search](search/README.md) can do the same work. |
| `TNGIS_USER`, `TNGIS_PASSWORD` | Optional TNGIS survey lookup (see Limitations). |
| `DATABASE_URL` | Defaults to local SQLite (`data/plotwise.db`). |
| `CORS_ORIGINS` | Allowed web origins when the frontend is hosted elsewhere. |

## Tests
```powershell
cd backend; python -m pytest        # parsing, dates, web search, analytics, Excel, API, CAPTCHA flow
cd frontend; npm run build          # typecheck + production build
```

## Deploying
- **Backend** needs Chromium (Playwright). `backend/Dockerfile` + `docker-compose.yml` are provided (`docker compose up --build`, app on :8080).
  *These were written but not built in this environment (Docker daemon was not running); build once and fix anything that surfaces.*
- **Frontend** is static. For a separately hosted backend build with `VITE_API_URL=https://api.example.com` and set the backend's `CORS_ORIGINS`.
  Serve over HTTPS so the service worker and install prompt work.
- **Move from SQLite to Postgres/Supabase**: `pip install "psycopg[binary]"`, set
  `DATABASE_URL=postgresql+psycopg://user:pass@host:5432/db`, start the app (tables are created). All columns use portable types.
  For ongoing schema changes on a hosted database use Alembic (the built-in column sync is meant for local SQLite).

## Project layout
```
backend/app/        main.py · routers/ (API) · services/ (pipeline, tnreginet, tnrera, geo, gemini, ec_parser, analytics, excel_export, captcha)
backend/tests/      pytest suite (offline: browsers and Gemini are faked)
frontend/src/       pages/ · components/ · lib/ (api, hooks, theme, pwa)
misc/               private working files (git-ignored): sample ECs, client Excel, proposals
data/               local database, downloaded ECs (git-ignored)
```

## Limitations (read before relying on it)
- **CAPTCHAs are always typed by a person.** PlotWise never solves or bypasses them.
- **TNREGINET** is fully verified end to end with real CAPTCHAs: form fill, dates, CAPTCHA, Ok on the data-period dialog, the portal's own
  EC PDF download, parsing (Thayur-B, surveys 996 + 1007: 15 plots sold, ₹1,301/sqft, identical for a 2-year and a 15-year period).
  If a search ever fails, debug screenshots and the portal's own message are saved to `data/ec/`.
  A search for a single survey number sometimes returns "No Documents registered" even when another survey of the same layout has documents
  (seen with Thayur-B 996 alone); always list every survey number of a layout. Brand-new layouts may have no sales yet in the portal's free data.
- **TNGIS** has no public parcel API and needs your login. The adapter stays inert until you record the flow once:
  `cd backend; python -m app.tools.tngis_probe` (you sign in and click a parcel; passwords and cookies are never saved).
- **Gemini's own Google Search** is out of quota on some keys (it was on this one). It is not needed: Jina does the searching and Gemini only reads the pages.
  Without a search key, only TNRERA data and Gemini's low-confidence place labels are available.
- ECs contain personal data: they stay on your machine/server and are git-ignored.

## Leads, Excel sheets and deploying
- WhatsApp land offers become **leads** with a Best / Economical / Average / Not feasible class (by expected profit) and an EC analysis: see [docs/leads.md](docs/leads.md).
- Receiving WhatsApp messages: [docs/whatsapp-webhook.md](docs/whatsapp-webhook.md). Updating the server and the website, backups, the media bucket: [docs/deploying.md](docs/deploying.md).
