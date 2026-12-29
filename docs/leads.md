# Leads: WhatsApp messages to a lead sheet, an EC analysis and a class

```
Subham's phone -> Meta -> Dualhook -> /api/whatsapp/webhook/<key>   (stored raw, then parsed into messages)
   -> Gemini reads each sender's chat and lists the land offers in it            (services/lead_extract.py)
   -> code works out sqft, price per sqft, JV share, the map pin and matches repeats   (lead_fields.py, lead_places.py, maplink.py)
   -> a lead row in the client's sheet layout                                    (table `leads`)
   -> pin -> coordinates -> nearby TNRERA layouts -> the usual EC pipeline        (lead_ec.py; you type the CAPTCHAs)
   -> expected profit, and from it Best / Economical / Average / Not feasible    (lead_class.py)
   -> how fast the plots would sell, month by month                              (pace.py)
   -> Excel 1 (coloured rows) and Excel 2 (price and sales per quarter and month), both viewable on the site and downloadable
```
Nothing in this app sends a WhatsApp message.

## What Gemini does and does not do
It only reads chat and returns what the sender wrote (place, extent and unit, price and unit, JV ratio, links). All arithmetic (acres/grounds/cents to sqft, crore/lakh to rupees, per-sqft prices, JV share) is plain code. After the class is decided by rules, Gemini writes the one-line reason; it cannot change the class.

**Which location belongs to which land** is decided by fixed rules (`lead_places.py`), because messages forwarded together reach us in a mixed order. Messages at most 90 seconds apart are one burst. With as many lands as locations, the first land gets the first location, the second the second. A link inside a land's own message stays with it. When the order cannot be known, the lead gets no pin and shows the locations that were sent, for a person to choose. A sender who is still sending is read on the next pass.

**Map links** (`maplink.py`): the exact spot is read from the address the link opens. A link to a named place has no coordinates in its address, so it is opened in a browser, which shows them. A directions link counts as its destination. The map view inside a Google page is never used: it is only the middle of Chennai.

**Same land or another one**: sizes more than 10% apart are two lands, even when a broker describes them in the same words. A lead keeps its analysis when its chat is read again. Only the latest 80 messages of a chat are read (Settings), so when a land's first message is no longer among them, its remaining messages change nothing.

## The class rules (every number is in Settings, groups "Profit rule", "JV lands" and "Other checks")
**Outright lands: the client's profit rule** (December 2026), per sqft of plot:

| | Example |
|---|---|
| Land = asking price per acre / 26,000 saleable sqft | 2 Cr / 26,000 = 769 |
| + development, everything included | 500 |
| = total cost | 1,269 |
| Selling price = nearby plot price | 1,905 |
| Profit = (selling price - total cost) / total cost | 50% |

50% or more = **Best**, from 30% = **Economical**, from 20% = **Average**, below that = **Not feasible**. The lead page also shows the highest price per acre that still gives each level. "Our selling price, as % of the nearby plot price" (100) can be lowered to be careful, because websites show asking prices.

**Month by month** (`pace.py`; for information, it does not change the class): the average nearby layout's plots sold per month in its own first 12 months after registration, only as far as its EC goes. This land's plots divided by that = the months to sell them all, and the profit % divided by those months = profit per month. The lead says when everything sells before a year. Layouts without sales, or whose sales are not certain, are counted and shown but not used.

**Joint ventures** have no profit rule yet. They stay on the older rule: landowner share x saleable part of the land; up to 30% Best, up to 45% Economical, above that Not feasible.

Changing any of these numbers classes every analysed lead again at once, except the ones you set by hand. In the database the levels are stored as good / mid / avg / bad.

- **Nearby plot price** = the middle asking price per sqft of plots advertised in the villages nearest the land (99acres, MagicBricks, NoBroker and others, each kept with its link), plus any price found for the nearby layouts themselves. Gemini copies each advert; code does the arithmetic and drops other places, whole acres, repeats and mixed-up numbers. At most 8 adverts per site. At least 3 prices are needed (Settings). With fewer in the 3 nearest villages, the next 3 villages with registered layouts up to 10 km away are read too, and the lead names them. Needs `JINA_API_KEY` in `.env`.
- **EC prices are never used for the profit, the class or a layout's Launch / Current BSP**: deeds usually show the government guideline value. They appear only as the price per quarter of each layout in the Excel and in the average price graphs. ECs also give the plots sold.
- **Too few website prices, or a search that failed** => no class: the lead says "Not sure", why, and at what price its plots must sell for Average, Economical and Best. A failed search (for example no credit left on the Jina account) is shown in red on the lead; "Refresh website prices" tries again. JV lands keep their class, because the older share rule needs no price.
- **Each layout's own price** (Current / Launch BSP, plot sizes) also comes from websites: it is searched by the name buyers use ("METRO OMR CASTLE CITY", without "NEW EXTENSION, PHASE IX") plus the village, on all sites and on 99acres and MagicBricks. Phases share one lookup. When no website has a price it stays empty; plot sizes and sold / unsold can come from the EC. "Refresh website prices" on a lead or analysis reads the websites again without a CAPTCHA.
- Fewer than 4 plots sold nearby in the last 4 quarters lowers the class one step (switch on/off), but not while EC searches are unfinished: missing data is not slow sales. A narrow-road check (below 30 ft) exists and ships off.
- No asking price, or an unclear JV side => stays grey, and the lead says exactly what is missing.
- A class you set by hand is kept until you press Auto.

## EC analysis for a lead
`Settings > Leads > EC analysis for a lead with a pin` (also a switch on the Leads page): **queue** (you press Run EC) or **auto** (starts by itself, at most N at a time). One analysis per lead: layouts registered near the pin, picked by the "Nearby layouts" rules, then prepare and run in one go. Moving the pin makes a new analysis; "Run again" reuses the finished searches.

**Which layouts are "nearby"**: every layout in the downloaded TNRERA list with coordinates within the radius (10 km) of the pin, then only those registered since 2020, however new, with at least 8 plots, one per location, nearest first, up to the number in Settings > Nearby layouts. TNRERA's list is read again once a day. Many layouts from 2020 to 2022 have no map location on TNRERA and cannot be placed. The lead page lists the 60 nearest with the reason each one is in or left out.

**A new layout near an analysed lead** is marked on the lead page. "Add N new layouts" adds it to the analysis and searches only its EC; nothing already there is removed.

**Wrong locations on TNRERA**: some layouts have a map location that cannot be right. They are skipped and the next nearest is used: outside Tamil Nadu, a rough number such as 11.0, 77.0, or more than 10 km from the other layouts of the same village (30 km from its taluk's middle, 80 km from its district's, when the closer place has too few layouts, or most of them do not agree). A layout with no village, taluk or district on TNRERA cannot be checked and is kept.

**More than 200 entries**: the portal does not show such an EC, it only offers to email it. The search is split into shorter periods instead (sales since about the launch first, old land history last), one CAPTCHA each. Settings > EC search can switch the old history off.

**Retry** repeats only the searches that failed; finished ones are kept for 30 days. **Start over** searches everything again.

**Deleting a lead** is permanent. The WhatsApp chat stays, and the lead returns only if the sender offers that land again in a new message. Its EC analysis is deleted only if you tick the box.

## Map and locations
The lead page, the analysis page (Plan and Final list) and New Analysis show a small map: the lead is the red pin, nearby layouts are A, B, C in list order (`components/NearbyMap.tsx`, Leaflet with OpenStreetMap tiles, no key needed). The same letter is in the table and in column A of the Excel. Every layout has a link that opens its spot in Google Maps. Letters that would cover each other move apart, with a thin line back to the exact spot.

## The two Excels and their public links
- **1, Leads** (`leads_excel.py`): every lead in the client's sheet.
- **2, Final analysis** (`final_excel.py`): every analysed lead in one file, best class first: one coloured band per lead, then its nearby layouts with prices and plots sold per quarter. Extra sheets: Sold by month, Locations (map links), Plots sold (EC) and Sources. One lead alone, with all its EC rows, is still on that lead's page.
- **View** opens the Excel as a page in the browser: a tab per sheet, the same colours and frozen rows, links that work, and a Download button (`pages/ExcelPage.tsx`, `components/WorkbookView.tsx`). A sheet longer than 5,000 rows is cut there; the download has everything.
- **Public links** are on the Leads page, one for viewing (`/view/<key>` on the website) and one that downloads the file. They open without a login and show everything, phone numbers and buyer/seller names included, so send them only to people who may see that. The address is long and random. "New link" stops the old addresses at once, viewing and download; they can also be turned off. The file is rebuilt at most once a minute.

## Rows you can change
Everything on a lead page is editable and saved when you leave the box. A field you changed is locked (a lock icon): later messages never overwrite it. VC remarks and meeting schedule are only ever typed by you.
