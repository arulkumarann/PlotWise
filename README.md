# PlotWise

Automated land-acquisition market analysis for Tamil Nadu.

PlotWise helps work out a defensible offer price for a piece of land by combining two signals:

- **Price discovery** – what nearby plots have actually sold for.
- **Sales velocity** – how many plots sell per quarter in the surrounding layouts.

## How it works (planned)

1. **Input** – the subject land (name and coordinates) and the nearby layouts to compare against.
2. **Survey numbers** – identify survey numbers for the land and each layout from public map and listing sources.
3. **Encumbrance Certificates** – retrieve ECs from TNREGINET for those survey numbers. Each search needs a CAPTCHA, which is typed by a person; everything around it is automated.
4. **Parse** – extract transactions from the EC PDFs (including Tamil-script names) and identify first-sale plots.
5. **Enrich** – add layout details such as launch date and plot count from public sources (for example TNRERA's registered-layout list).
6. **Output** – an Excel workbook with plot sales per quarter, owner names and pricing, in the agreed sample format.

## Status

**Phase 1 – design.** The workflow is being designed and agreed before any build starts. No application code yet.

## Planned stack

- Progressive web app for phone and laptop
- FastAPI backend with a Playwright worker
- Docker Compose deployment
- LLM-assisted extraction and enrichment
