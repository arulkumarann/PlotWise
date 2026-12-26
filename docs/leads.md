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
- Nearby plot price = per nearby layout, the average price per sqft of its latest 2 quarters with sales (only layouts that sold within 24 months); then the middle value across layouts.
- Outright: asking land price per sqft / nearby plot price. Joint venture: landowner share x 60% saleable area (the same ratio).
- Good at 30% or below, Mid up to 45%, otherwise Bad.
- Fewer than 4 plots sold nearby in the last 4 quarters lowers the class one step (switch on/off). A narrow-road check (below 30 ft) exists and ships off.
- Not enough comparable sales, no asking price, or an unclear JV side => stays grey, and the lead says exactly what is missing.
- A class you set by hand is kept until you press Auto.

## EC analysis for a lead
`Settings > Leads > EC analysis for a lead with a pin` (also a switch on the Leads page): **queue** (you press Run EC) or **auto** (starts by itself, at most N at a time). One analysis per lead: layouts registered near the pin, picked by the "Nearby layouts" rules, then prepare and run in one go. Moving the pin makes a new analysis; "Run again" reuses the finished searches.

## Rows you can change
Everything on a lead page is editable and saved when you leave the box. A field you changed is locked (a lock icon): later messages never overwrite it. VC remarks and meeting schedule are only ever typed by you.
