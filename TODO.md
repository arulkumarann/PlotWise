# PlotWise – To-Do

## Done
- [x] Backend: FastAPI, SQLite (portable to Postgres), live SSE events, settings, CAPTCHA queue
- [x] TNREGINET EC worker (form fill, CAPTCHA capture, retry on wrong code), TNRERA scraper (3 years), village geography crawl
- [x] EC parser (Tamil repair), first-sale classification, quarterly absorption and price trend
- [x] Excel export in the client's layout (+ EC entries and Sources sheets)
- [x] Web app: landing, wizard, progress tracker, plan editor, final list, EC rows, charts, CAPTCHA queue, data, settings
- [x] PWA: installable, offline shell, install button; dark mode; mobile layout
- [x] Tests (26) and clean commit history

## Next
- [ ] Run one real search end to end and confirm the result-page capture (needs a person to type the CAPTCHA)
- [ ] Record the TNGIS flow once (`python -m app.tools.tngis_probe`), then finish the adapter
- [ ] Offer-price calculator (waiting for the client's method)
- [ ] More sample ECs from different layouts to harden the parser and the developer-sale rule
- [ ] Build and test the Docker images; deploy the backend
- [ ] Move the database to Postgres/Supabase and add Alembic migrations
- [ ] Optional: login / multi-user, if more than one person will use it

## Open risks
- TNREGINET and TNGIS can change without notice and may limit automated use
- Tamil text extraction from PDFs is fragile and needs ongoing checks
- Gemini grounded search quota on the current key
