# PlotWise

Land-acquisition market analysis for Tamil Nadu. Give it a subject land and the layouts around it; it pulls their
Encumbrance Certificates (ECs) from TNREGINET, works out **plots sold per quarter** and **the price per sqft each quarter**,
and hands you an Excel workbook in the client's format. A person types the CAPTCHAs; everything else is automatic.

- **Web app / PWA** (React): live progress bar and stage tracker, one CAPTCHA queue, editable plan and final list, charts, install button.
- **API** (FastAPI): analyses, SSE live events, CAPTCHA queue, settings, Excel export.
- **Workers** (Playwright): TNREGINET EC search, TNRERA layout list, TNREGINET geography.
- **Gemini**: grounded layout lookups, nearby-layout suggestions, Tamil → English names.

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

### What counts as a sale
By default a document is an absorbed unit when it is a **sale deed of a plot** whose seller is the layout's developer
(identified as the people who appear as sellers across the plot sales). Resales between individuals, mortgages and gifts are excluded.
Change the rule, price basis, minimum price and more under **Settings**; override single documents in *EC rows*.

## Configuration
Everything user-tunable is in **Settings** (schema in `backend/app/settings_schema.py`). Secrets are only in `.env`:

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Gemini lookups. A key in `.env` overrides any stale one in your OS environment. |
| `TNGIS_USER`, `TNGIS_PASSWORD` | Optional TNGIS survey lookup (see Limitations). |
| `DATABASE_URL` | Defaults to local SQLite (`data/plotwise.db`). |
| `CORS_ORIGINS` | Allowed web origins when the frontend is hosted elsewhere. |

## Tests
```powershell
cd backend; python -m pytest        # 26 tests: parsing, analytics, Excel, API, CAPTCHA flow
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
- **TNREGINET result page**: the form fill, CAPTCHA capture and submit are verified live; reading the *result* has only been exercised
  with a real EC PDF (upload path) and fakes. The first real search may need a small selector tweak; debug screenshots and HTML are saved to `data/ec/`.
- **TNGIS** has no public parcel API and needs your login. The adapter stays inert until you record the flow once:
  `cd backend; python -m app.tools.tngis_probe` (you sign in and click a parcel; passwords and cookies are never saved).
- **Gemini web search** is quota-limited on some keys; PlotWise then falls back to the model's own knowledge for low-risk place labels and marks them low-confidence.
- ECs contain personal data: they stay on your machine/server and are git-ignored.
