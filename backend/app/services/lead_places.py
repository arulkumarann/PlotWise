"""Which location belongs to which land, when a sender forwards several lands in one go.

Gemini reads the chat and says what is offered; this module checks the locations it picked with fixed rules, because messages forwarded
together reach us in a mixed order (WhatsApp gives their time in whole seconds only). Two rules never bend: one land has one location,
and a location is never guessed. For the messages of one burst:

  as many lands as locations   the first land gets the first location, the second the second, and so on. That is right whether the
                               sender puts the location before or after the text. Only times are compared, not the order of arrival.
  order not clear              (two lands or two locations in the same second, or Gemini clearly says otherwise): the lead keeps no pin,
                               lists the locations that were sent and a person chooses.
  another number of locations  what Gemini picked stays where it is clear, else a person chooses.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from . import maplink

BURST_S = 90  # messages closer together than this belong to one burst
SAME_KM = 0.15


@dataclass
class Place:
    ts: Any
    lat: float | None
    lon: float | None
    url: str
    source: str

    def option(self) -> dict[str, Any]:
        return {"lat": self.lat, "lon": self.lon, "url": self.url}


def near(a: Any, b: Any, km: float = SAME_KM) -> bool:
    from .tnrera import haversine_km
    return None not in (a[0], a[1], b[0], b[1]) and haversine_km(a[0], a[1], b[0], b[1]) <= km


def is_location(m: Any) -> bool:
    """A map pin, or a message that is only a Maps link ('📍 location pin https://maps...')."""
    if m.type == "location":
        return True
    links = maplink.find_links(m.text or "")
    return bool(links) and len(re.sub(r"\W+", "", re.sub(r"https?://\S+", "", m.text))) < 30


def bursts(msgs: Iterable[Any]) -> list[list[Any]]:
    out: list[list[Any]] = []
    for m in sorted((m for m in msgs if m.direction == "in"), key=lambda m: m.ts):
        if out and (m.ts - out[-1][-1].ts).total_seconds() <= BURST_S:
            out[-1].append(m)
        else:
            out.append([m])
    return out


def _places(burst: list[Any], read: Callable[[str], tuple[Any, str, str]]) -> list[Place]:
    """The different locations of a burst, by time. A pin and a link to the same spot are one."""
    out: list[Place] = []
    for m in burst:
        if not is_location(m):
            continue
        if m.type == "location":
            if m.lat is None or m.lon is None:
                continue
            p = Place(m.ts, round(m.lat, 6), round(m.lon, 6), "", "whatsapp_pin")
        else:
            pin, used, _ = read(m.text)
            p = Place(m.ts, pin.lat if pin else None, pin.lon if pin else None, used or maplink.find_links(m.text)[0], "link")
        old = next((q for q in out if near((q.lat, q.lon), (p.lat, p.lon)) or (p.url and p.url == q.url)), None)
        if old is None:
            out.append(p)
        else:
            old.url = old.url or p.url
    return out


def _give(n: dict[str, Any], p: Place) -> None:
    n.update(lat=p.lat, lon=p.lon, pin_url=p.url, pin_source=p.source if p.lat is not None else "", pin_options=[])


def _ask(n: dict[str, Any], options: list[Place]) -> None:
    n.update(lat=None, lon=None, pin_url="", pin_source="", pin_options=[p.option() for p in options])


def settle(offers: list[dict[str, Any]], msgs: Iterable[Any], resolver: Callable[[str], tuple[Any, str, str]]) -> None:
    """Correct the locations of the offers read from one chat (changes lat, lon, pin_url, pin_source, pin_options)."""
    seen: dict[str, tuple[Any, str, str]] = {}

    def read(text: str) -> tuple[Any, str, str]:
        if text not in seen:
            seen[text] = resolver(text)
        return seen[text]

    for burst in bursts(msgs):
        places = _places(burst, read)
        if len(places) < 2:
            continue
        inside = {m.id for m in burst}
        lands: list[tuple[Any, dict[str, Any], list[Place]]] = []  # (its message, the offer, the locations Gemini gave it)
        for n in offers:
            own = [m for m in n.get("evidence_msgs") or [] if m.id in inside and m.text and not is_location(m)]
            if not own or any(maplink.find_links(m.text) or maplink.coords_typed(m.text) for m in own):
                continue  # not from this burst, or its location stands in its own message
            at = (n.get("lat"), n.get("lon"))
            got = [p for p in places if near((p.lat, p.lon), at) or (p.url and p.url in (n.get("pin_url"), n.get("map_link")))]
            if at[0] is not None and not got:
                continue  # it has a location from another time (say a correction sent later)
            lands.append((max(own, key=lambda m: len(m.text)), n, got))
        if not lands:
            continue
        lands.sort(key=lambda x: x[0].ts)
        free = [p for p in places if not any(p in got for _, _, got in lands)]
        clear = all(len(got) == 1 for _, _, got in lands) and len({id(got[0]) for _, _, got in lands}) == len(lands)
        if len(lands) == len(places):
            in_order = len({m.ts for m, _, _ in lands}) == len(lands) and len({p.ts for p in places}) == len(places)
            for (_, n, got), p in zip(lands, places):
                if in_order and (not clear or got[0] is p):
                    _give(n, p)
                else:
                    _ask(n, places)
        else:
            for _, n, got in lands:
                alone = len(got) == 1 and not any(got[0] in g for _, o, g in lands if o is not n)
                if alone:
                    _give(n, got[0])
                elif got and (len(got) > 1 or free):
                    _ask(n, got + [p for p in free if p not in got])
                elif not got and free:
                    _ask(n, free)

    for n in offers:  # a pin and a link to different spots: the link shown must open the pin's spot
        if n.get("pin_source") == "whatsapp_pin" and n.get("pin_url"):
            pin = read(n["pin_url"])[0]
            if pin is None or not near((pin.lat, pin.lon), (n["lat"], n["lon"])):
                n["pin_url"] = ""
        n.pop("map_link", None)
