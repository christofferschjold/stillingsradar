"""Felles hjelpefunksjoner for å tolke annonsetekst, brukt av flere kilder."""

import re

from scraper.datoer import MANEDER

_MANED = "|".join(sorted(MANEDER, key=len, reverse=True))

# «Oppstart er januar 2027», «Oppstart: 4. januar 2027», «oppstart 01.01.2027»
_OPPSTART = re.compile(
    rf"(?<!\w)oppstart\w*\s*(?:er|blir|i|:)?\s*:?\s*"
    rf"((?:\d{{1,2}}\.\s*)?(?:{_MANED})\w*\s+\d{{4}}|\d{{1,2}}\.\d{{1,2}}\.\d{{2,4}})",
    re.IGNORECASE,
)
# «Summer Internship 2027» / «Vinter 2027» i tittelen
_SESONG = re.compile(r"(?<!\w)(sommer|summer|vinter|winter)\D{0,30}?(20\d\d)", re.IGNORECASE)


def finn_oppstart(tittel: str, tekst: str) -> str | None:
    """«Oppstart er januar 2027» i teksten, ellers sesong og år fra tittelen."""
    if m := _OPPSTART.search(tekst or ""):
        verdi = m[1].strip()
        return verdi[0].upper() + verdi[1:]
    if m := _SESONG.search(tittel):
        sesong = "Sommeren" if m[1].lower() in ("sommer", "summer") else "Vinteren"
        return f"{sesong} {m[2]}"
    return None
