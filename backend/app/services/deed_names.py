"""Does a layout name written in a sale deed mean this layout? Deeds write it in English or Tamil, with many spellings.

Both are reduced to the consonants one hears, so 'KRISHNA NAGAR' and 'கிருஷ்ணா நகர்' give the same key.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .tamil import fix_tamil, has_tamil

_TAMIL = {"க": "k", "ங": "n", "ச": "s", "ஞ": "n", "ட": "t", "ண": "n", "த": "t", "ந": "n", "ப": "p", "ம": "m", "ய": "y", "ர": "r", "ல": "l", "வ": "v",
          "ழ": "l", "ள": "l", "ற": "r", "ன": "n", "ஜ": "j", "ஷ": "s", "ஸ": "s", "ஹ": "", "ஃ": ""}
_LATIN = {"c": "k", "g": "k", "q": "k", "d": "t", "b": "p", "f": "p", "w": "v", "z": "s", "h": ""}
_LETTERS = {"எஸ்": "s", "எம்": "m", "என்": "n", "எல்": "l", "ஜெ": "j", "ஜே": "j", "கே": "k", "பி": "p", "டி": "t", "வி": "v", "ஆர்": "r", "ஏ": "a", "ஐ": "i", "ஜி": "k", "எச்": "h"}
# words many layouts share: they do not say which layout it is
_COMMON = {_w for _w in ("nagar nakar garden gardens city town township avenue avenues enclave park layout extension extn villa villas village phase part "
                         "sector colony estate estates plots plot new sri shri shree the and of").split()}
_COMMON_TAMIL = ("நகர்", "கார்டன்", "கார்டன்ஸ்", "அவென்யூ", "அவென்யு", "சிட்டி", "டவுன்", "பார்க்", "பேஸ்", "பகுதி", "ஸ்ரீ", "எக்ஸ்டென்ஷன்", "என்கிளேவ்", "லேஅவுட்", "மனை", "தோட்டம்", "செக்டார்", "ஆப்", "ஆஃப்", "அண்ட்")


def _sound(word: str) -> str:
    out = []
    w = word.lower().replace("ph", "p").replace("ch", "s").replace("sh", "s").replace("x", "ks").replace("ck", "k")
    for ch in w:
        s = _TAMIL.get(ch, _LATIN.get(ch, ch if ch.isalnum() and ch not in "aeiou" and ord(ch) < 128 else ""))
        if s and (not out or out[-1] != s):
            out.append(s)
    return "".join(out)


def _words(name: str) -> list[str]:
    t = fix_tamil(name or "").lower().replace("&", " and ")
    t = re.sub(r"[’'‘`]s\b", "s", t)
    return [w for w in re.split(r"[^0-9a-z\u0B80-\u0BFF]+", t) if w]


def _key(words: list[str]) -> str:
    short = lambda w: "".join(_LATIN.get(c, c) or c for c in w)  # noqa: E731 - 'KG' keeps both letters
    return "".join(_LETTERS.get(w) or (short(w) if len(w) <= 3 and w.isascii() and not re.search("[aeiou]", w) else _sound(w)) for w in words)


def name_match(deed: str, project: str) -> bool | None:
    """True: the same layout. False: clearly another one. None: the deed names none, or it cannot be told."""
    names = re.split(r"\bchanged\s+to\b", project or "", flags=re.I)  # TNRERA: 'Kingdom of Joy changed to KG Kingdom of Joy'
    got = [_match(deed, n) for n in names]
    return True if True in got else None if None in got else False


def _match(deed: str, project: str) -> bool | None:
    a, b = _words(deed), _words(project)
    a, b = [w for w in a if not _ROMAN.fullmatch(w)], [w for w in b if not _ROMAN.fullmatch(w)]
    if not a or not b:
        return None
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        return None
    if ka == kb or (min(len(ka), len(kb)) >= 5 and (ka in kb or kb in ka)):
        return True
    ca, cb = _key([w for w in a if w not in _COMMON and w not in _COMMON_TAMIL]), _key([w for w in b if w not in _COMMON and w not in _COMMON_TAMIL])
    if not ca or not cb:  # nothing but common words: 'Park City'
        return True if SequenceMatcher(None, ka, kb).ratio() >= 0.85 else None
    r = SequenceMatcher(None, ca, cb).ratio()
    if r >= 0.75 or (min(len(ca), len(cb)) >= 5 and (ca in cb or cb in ca)):
        return True
    if has_tamil(deed) and min(len(ca), len(cb)) < 4:
        return None  # initials read out in Tamil are too short to be sure
    return False if r < 0.5 and SequenceMatcher(None, ka, kb).ratio() < 0.72 else None


_ROMAN = re.compile(r"i{1,3}|iv|v|vi{1,3}|ix|x|\d{1,2}")


_PERSON_WORDS = {"m", "s", "ms", "mr", "mrs", "tmt", "smt", "thiru", "tvl", "rep", "by", "its", "partner", "partners", "director", "pvt", "private", "ltd", "limited", "llp", "and", "the", "gpa", "poa", "of", "represented"}


def _person_keys(text: str) -> list[str]:
    """'M/s. RETREAT HOMES Rep by its Partner S.Senthilkumar, Flat F3, ...' -> the firm and the person, without the address."""
    name = re.split(r",|\bDoor\b|\bFlat\b|\bPlot\b|\bNo\.?\s*:?\s*\d", text or "", maxsplit=1, flags=re.I)[0]
    parts = re.split(r"\brep(?:resented)?\.?\s+by\b|\band\b|&|\d\)|\bGPA\b|\bPOA\b", name, flags=re.I)
    return [k for x in parts if (k := _key([w for w in _words(x) if w not in _PERSON_WORDS]))]


def same_person(seller: str, promoter: str) -> bool:
    """A seller in a deed and the promoter named on TNRERA, by sound: 'RISE REALITY' / 'ரைஸ் ரியாலிட்டி'."""
    ks = _person_keys(seller)
    return any(min(len(a), len(b)) >= 4 and (a == b or (min(len(a), len(b)) >= 5 and (a in b or b in a)) or SequenceMatcher(None, a, b).ratio() >= 0.8)
               for a in ks for b in _person_keys(promoter))
