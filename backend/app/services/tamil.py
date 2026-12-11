"""Repair Tamil text extracted from the portal's PDFs.

The portal prints Tamil with legacy glyph order: the vowel signs ெ ே ை are stored *before*
the consonant they belong to, and 'ர்ீ' is stored where 'ீர்' belongs. We reorder and NFC-normalise.
"""
from __future__ import annotations

import re
import unicodedata

_CONS = "\u0B95-\u0BB9"  # க .. ஹ
_PRE_SIGNS = "\u0BC6\u0BC7\u0BC8"  # ெ ே ை
_RE_PRE = re.compile(f"([{_PRE_SIGNS}])([{_CONS}])")
_RE_RA_II = re.compile(f"([{_CONS}])\u0BB0\u0BCD\u0BC0")  # C + ர் + ீ  ->  C + ீ + ர்
_RE_TAMIL = re.compile("[\u0B80-\u0BFF]")
_RE_MARKER = re.compile(r"\s+[\u0B80-\u0BFF]{1,2}$")


def fix_tamil(text: str | None) -> str:
    if not text:
        return ""
    t = _RE_PRE.sub(r"\2\1", text)
    t = _RE_RA_II.sub("\\1\u0BC0\u0BB0\u0BCD", t)
    return unicodedata.normalize("NFC", t)


def has_tamil(text: str) -> bool:
    return bool(_RE_TAMIL.search(text or ""))


def split_names(cell: str | None) -> list[str]:
    """'1. A B\\n2. C D' -> ['A B', 'C D'] (wrapped lines are re-joined, numbering removed)."""
    if not cell:
        return []
    text = cell.replace("\r", "")
    parts = re.split(r"(?m)^\s*\d+\s*\.\s*", text)
    names = []
    for p in parts:
        p = " ".join(p.split())
        if p and p != "-":
            names.append(p)
    return names


def clean_name(name: str) -> str:
    """Fix glyph order and drop the trailing 1–2 letter relation marker the portal truncates (… த, … க)."""
    n = fix_tamil(name).strip()
    if has_tamil(n):
        n = _RE_MARKER.sub("", n).strip()
    return n


def clean_names(cell: str | None) -> list[str]:
    return [clean_name(n) for n in split_names(cell)]


def name_key(name: str) -> str:
    """Comparison key for matching people across documents."""
    return re.sub(r"[\s.\-_,]+", "", unicodedata.normalize("NFC", name).lower())
