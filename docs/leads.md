# Leads: WhatsApp messages to a lead sheet, an EC analysis and a class

```
Subham's phone -> Meta -> Dualhook -> /api/whatsapp/webhook/<key>   (stored raw, then parsed into messages)
   -> Gemini reads each sender's chat and lists the land offers in it            (services/lead_extract.py)
   -> code works out sqft, price per sqft, JV share, the map pin and matches repeats   (lead_fields.py, maplink.py)
   -> a lead row in the client's sheet layout                                    (table `leads`)
   -> pin -> coordinates -> nearby TNRERA layouts -> the usual EC pipeline        (lead_ec.py; you type the CAPTCHAs)
   -> Good / Mid / Bad from the finished analysis                                (lead_class.py)
   -> Excel 1 (coloured rows) and Excel 2 (price and sales per quarter), both viewable on the site and downloadable
```
Nothing in this app sends a WhatsApp message.

## What Gemini does and does not do
It only reads chat and returns what the sender wrote (place, extent and unit, price and unit, JV ratio, links). All arithmetic (acres/grounds/cents to sqft, crore/lakh to rupees, per-sqft prices, JV share) is plain code. After the class is decided by rules, Gemini writes the one-line reason; it cannot change the class.

## The class rules (every number is in Settings, groups "Leads" and "Lead class")
- **Website price** = the middle asking price per sqft of plots advertised in the villages nearest the land (99acres, MagicBricks, NoBroker and others, each kept with its link), plus any price found for the nearby layouts themselves. Gemini copies each advert; code does the arithmetic and drops other places, whole acres, repeats and mixed-up numbers. At most 8 adverts per site.
- **Registered price** = per nearby layout, the average price per sqft in its sale deeds for the latest 2 quarters with sales (only layouts that sold within 24 months); then the middle value across layouts. Deeds usually show the government guideline value, so this is lower than the market.
- **Each layout's own price** (Current / Launch BSP, plot sizes) also comes from websites first: it is searched by the name buyers use ("METRO OMR CASTLE CITY", without "NEW EXTENSION, PHASE IX") plus the village, on all sites and on 99acres and MagicBricks. Phases share one lookup. The EC value is used only when no website has one; sold / unsold always comes from ECs. "Refresh website prices" on a lead or analysis reads the websites again without a CAPTCHA.
- Nearby plot price = the website price when at least 3 adverts are found, else the registered price (Settings: "Nearby plot price comes from"). Needs `JINA_API_KEY` in `.env`.
- Outright: asking land price per sqft / nearby plot price. Joint venture: landowner share x 60% saleable area (the same ratio).
- Good at 30% or below, Mid up to 45%, otherwise Bad.
- Fewer than 4 plots sold nearby in the last 4 quarters lowers the class one step (switch on/off), but not while EC searches are unfinished: missing data is not slow sales. A narrow-road check (below 30 ft) exists and ships off.
- Not enough comparable sales, no asking price, or an unclear JV side => stays grey, and the lead says exactly what is missing.
- A class you set by hand is kept until you press Auto.

## EC analysis for a lead
`Settings > Leads > EC analysis for a lead with a pin` (also a switch on the Leads page): **queue** (you press Run EC) or **auto** (starts by itself, at most N at a time). One analysis per lead: layouts registered near the pin, picked by the "Nearby layouts" rules, then prepare and run in one go. Moving the pin makes a new analysis; "Run again" reuses the finished searches.

**Which layouts are "nearby"**: every layout in the downloaded TNRERA list with coordinates within the radius (10 km) of the pin, then only those registered at least 20 months ago (newer ones have no sales yet) with at least 8 plots, one per location, nearest first, at most 10. All of it is in Settings > Nearby layouts.

**Wrong locations on TNRERA**: some layouts have a map location that cannot be right. They are skipped and the next nearest is used: outside Tamil Nadu, a rough number such as 11.0, 77.0, or more than 10 km from the other layouts of the same village (30 km from its taluk's middle, 80 km from its district's, when the closer place has too few layouts, or most of them do not agree). A layout with no village, taluk or district on TNRERA cannot be checked and is kept.

**More than 200 entries**: the portal does not show such an EC, it only offers to email it. The search is split into shorter periods instead (sales since about the launch first, old land history last), one CAPTCHA each. Settings > EC search can switch the old history off.

**Retry** repeats only the searches that failed; finished ones are kept for 30 days. **Start over** searches everything again.

**Deleting a lead** is permanent. The WhatsApp chat stays, and the lead returns only if the sender offers that land again in a new message. Its EC analysis is deleted only if you tick the box.

## Map and locations
The lead page, the analysis page (Plan and Final list) and New Analysis show a small map: the lead is the red pin, nearby layouts are A, B, C in list order (`components/NearbyMap.tsx`, Leaflet with OpenStreetMap tiles, no key needed). The same letter is in the table and in column A of the Excel. Every layout has a link that opens its spot in Google Maps. Letters that would cover each other move apart, with a thin line back to the exact spot.

## The two Excels and their public links
- **1, Leads** (`leads_excel.py`): every lead in the client's sheet.
- **2, Final analysis** (`final_excel.py`): every analysed lead in one file, best class first: one coloured band per lead, then its nearby layouts with prices and plots sold per quarter. Extra sheets: Locations (map links), Plots sold (EC) and Sources. One lead alone, with all its EC rows, is still on that lead's page.
- **Public links** are on the Leads page. They open without a login and show everything, phone numbers and buyer/seller names included, so send them only to people who may see that. The address is long and random. "New link" stops the old address at once; a link can also be turned off. The file is rebuilt at most once a minute.

## Rows you can change
Everything on a lead page is editable and saved when you leave the box. A field you changed is locked (a lock icon): later messages never overwrite it. VC remarks and meeting schedule are only ever typed by you.
