# PlotWise – To-Do

## Phase 1 – Design (current)

### Decisions to settle
- [ ] Confirm CAPTCHA handling: a person types each CAPTCHA, everything else automated
- [ ] Confirm how nearby layouts are chosen (currently named manually)
- [ ] Confirm "owner details" scope (owner name only)
- [ ] Confirm the final Excel format against the client's sample
- [ ] Decide which sources feed survey numbers (TNGIS, Google, listing sites, TNRERA)
- [ ] Decide how the offer price is derived from price discovery and sales velocity

### Research
- [x] Read how the TNREGINET EC search request works
- [x] Run a test EC search and compare it with the client's sample
- [x] Check TNRERA's registered-layout list as a data source
- [ ] Check what a TNGIS account needs and whether survey-number lookup can be automated
- [ ] Find where launch dates and plot counts come from for layouts not on TNRERA
- [ ] Test EC searches across more than one SRO and several villages

### Parsing
- [x] Extract EC tables from PDF (25 entries, 17 first-sale plots on the test EC)
- [x] Fix Tamil name extraction (vowel-sign order, NFC normalisation)
- [ ] Validate the parser on several more ECs
- [ ] Define the rule for what counts as a first-sale plot
- [ ] Extract price per plot / per sq ft reliably

### Deliverables
- [x] Draft proposal for the client
- [ ] Draft workflow diagram for review
- [ ] Review call with the client
- [ ] Incorporate client feedback and agree the design

## Phase 2 – Build (not started, waits for agreed design)

- [ ] Backend: FastAPI service and Playwright worker
- [ ] CAPTCHA relay screen so a person can type each CAPTCHA
- [ ] EC retrieval pipeline
- [ ] EC PDF parser with Tamil text handling
- [ ] Layout enrichment from public sources
- [ ] Quarterly sales aggregation
- [ ] Excel export in the agreed format
- [ ] Progressive web app for phone and laptop
- [ ] Docker Compose deployment
- [ ] Testing on real layouts end to end

## Open risks
- TNREGINET and TNGIS can change without notice and may limit automated use
- TNGIS requires a registered account
- Tamil text extraction from PDFs is fragile and needs ongoing checks
